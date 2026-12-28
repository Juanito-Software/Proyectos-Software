"""Adaptadores no interactivos para encargos textuales sin acceso al Editor."""

import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .domain import Provider, UltraCodeError

PROVIDERS: tuple[Provider, ...] = ("opencode", "codex", "claude-code")
_SECRET = re.compile(
    r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/-]+=*|"
    r"\b(?:agd_pk_|sk-|ghp_|github_pat_|AIza)[A-Za-z0-9_-]{12,}"
)


def redact(text: str) -> str:
    return _SECRET.sub("[credencial omitida]", text)


class AgentError(UltraCodeError):
    def __init__(self, message: str, *, exit_code: int | None = None, uncertain: bool = False):
        super().__init__(message)
        self.exit_code = exit_code
        self.uncertain = uncertain


@dataclass(frozen=True)
class AgentResult:
    text: str
    usage: dict[str, int] = field(default_factory=dict)
    version: str | None = None


def executable(provider: Provider, override: Path | None = None) -> Path:
    candidate: Path | None
    name = "claude" if provider == "claude-code" else provider
    if override is not None:
        candidate = override
    elif os.name == "nt":
        npm = Path(os.environ.get("APPDATA", "")) / "npm/node_modules"
        architecture = {"amd64": "x64", "arm64": "arm64"}.get(platform.machine().lower())
        path_fallbacks = {
            "codex": sorted((npm / "@openai/codex/node_modules").glob(
                f"@openai/codex-win32-{architecture}/vendor/*/bin/codex.exe"
            )),
            "opencode": [npm / f"opencode-ai/node_modules/opencode-windows-{architecture}/bin/opencode.exe"],
            "claude-code": [Path.home() / ".local/bin/claude.exe"],
        }
        installed = shutil.which(f"{name}.exe")
        candidate = next((path for path in path_fallbacks[provider] if path.is_file()), None)
        candidate = candidate or (Path(installed) if installed else None)
    else:
        installed = shutil.which(name)
        candidate = Path(installed) if installed else None
    if candidate is None or not candidate.is_file() or (os.name == "nt" and candidate.suffix.lower() != ".exe"):
        raise AgentError(f"No se localizó el ejecutable nativo de {provider}. Usa --agent-bin.")
    return candidate.resolve()


def _process(
    args: list[str], cwd: Path, env: dict[str, str], timeout: float, limit: int, prompt: str = "",
) -> tuple[int, str, str]:
    overflow = threading.Event()
    buffers = [bytearray(), bytearray()]
    try:
        process = subprocess.Popen(
            args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, shell=False,
        )
    except OSError:
        raise AgentError("No se pudo iniciar el ejecutable del proveedor.") from None

    def consume(stream, buffer: bytearray) -> None:
        with stream:
            while chunk := stream.read1(8192):
                if len(buffer) + len(chunk) > limit:
                    overflow.set()
                    break
                buffer.extend(chunk)

    def send() -> None:
        assert process.stdin is not None
        try:
            with process.stdin:
                process.stdin.write(prompt.encode("utf-8"))
        except (BrokenPipeError, OSError):
            pass

    assert process.stdout is not None and process.stderr is not None
    threads = [
        threading.Thread(target=consume, args=(process.stdout, buffers[0]), daemon=True),
        threading.Thread(target=consume, args=(process.stderr, buffers[1]), daemon=True),
        threading.Thread(target=send, daemon=True),
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None or any(thread.is_alive() for thread in threads):
            if overflow.is_set() or time.monotonic() >= deadline:
                reason = "límite de salida" if overflow.is_set() else "límite de tiempo"
                raise AgentError(f"Se alcanzó el {reason}; confirma que la sesión anterior terminó.",
                                 uncertain=True)
            time.sleep(0.03)
        if overflow.is_set():
            raise AgentError("Se alcanzó el límite de salida del proveedor.", uncertain=True)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
    returncode = process.returncode
    assert returncode is not None
    stdout, stderr = (buffer.decode("utf-8", errors="replace") for buffer in buffers)
    return returncode, stdout, stderr


def version(provider: Provider, binary: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="ultracode-version-") as directory:
        code, stdout, _ = _process([str(binary), "--version"], Path(directory), dict(os.environ), 8, 8192)
    match = re.search(r"\b(\d+\.\d+\.\d+(?:-[a-zA-Z0-9.]+)?)\b", stdout)
    if code or not match:
        raise AgentError(f"No se pudo verificar la versión de {provider}.")
    return match.group(1)


def _events(output: str):
    for line in output.splitlines():
        if not line.lstrip().startswith("{"):
            continue
        try:
            item = json.loads(line)
        except ValueError:
            raise AgentError("El proveedor emitió un evento JSON dañado.") from None
        if isinstance(item, dict):
            yield item


def _tokens(value: object) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {
        key: amount for key, amount in value.items()
        if key in {"input", "output", "input_tokens", "output_tokens", "cached_input_tokens",
                   "reasoning_output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"}
        and type(amount) is int and amount >= 0
    }


def decode(provider: Provider, stdout: str) -> AgentResult:
    messages = []
    usage: dict[str, int] = {}
    completed = False
    for event in _events(stdout):
        kind = event.get("type")
        if kind in {"error", "turn.failed"} or event.get("is_error") is True:
            raise AgentError(f"{provider} informó un fallo durante la sesión.")
        if provider == "codex" and kind == "item.completed":
            item = event.get("item")
            if not isinstance(item, dict):
                continue
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                messages.append(item["text"])
            elif item.get("type") in {"command_execution", "file_change", "mcp_tool_call", "web_search"}:
                raise AgentError("Codex usó una herramienta ajena al encargo textual.", uncertain=True)
        if provider == "codex" and kind == "turn.completed":
            usage = _tokens(event.get("usage"))
            completed = True
        if provider == "opencode" and kind in {"text", "step_finish", "tool_use"}:
            part = event.get("part")
            if not isinstance(part, dict):
                continue
            if kind == "tool_use":
                raise AgentError("OpenCode usó una herramienta ajena al encargo textual.", uncertain=True)
            if kind == "text" and isinstance(part.get("text"), str):
                messages.append(part["text"])
            if kind == "step_finish":
                for key, count in _tokens(part.get("tokens")).items():
                    usage[key] = usage.get(key, 0) + count
                completed = part.get("reason") in {"stop", "end_turn"}
        if provider == "claude-code" and kind == "assistant":
            message = event.get("message", {})
            if isinstance(message, dict) and any(
                isinstance(block, dict) and block.get("type") == "tool_use"
                for block in message.get("content", [])
            ):
                raise AgentError("Claude Code usó una herramienta ajena al encargo textual.", uncertain=True)
        if provider == "claude-code" and kind == "result":
            completed = event.get("subtype") == "success"
            answer = event.get("result")
            if isinstance(answer, str):
                messages.append(answer)
            usage = _tokens(event.get("usage"))
    text = "\n\n".join(messages).strip() if provider == "opencode" else (messages[-1].strip() if messages else "")
    if not completed or not text:
        raise AgentError(f"{provider} no produjo un resultado textual completo.")
    return AgentResult(redact(text), usage)


def _prepare(provider: Provider, folder: Path, prompt: str, env: dict[str, str]) -> tuple[list[str], str]:
    if provider == "codex":
        args = [
            "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
            "--sandbox", "read-only", "--json", "--color", "never", "--disable", "shell_tool",
            "--disable", "apps", "--disable", "multi_agent_v2", "--config", 'web_search="disabled"',
        ]
        return args, prompt
    if provider == "claude-code":
        config = folder / "empty-mcp.json"
        config.write_text('{"mcpServers":{}}', encoding="utf-8")
        args = [
            "--bare", "--print", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--strict-mcp-config", "--mcp-config", str(config), "--tools", "",
            "--disallowedTools", "mcp__*",
        ]
        return args, prompt
    config = folder / "opencode.json"
    config.write_text(json.dumps({
        "permission": {"*": "deny"}, "mcp": {}, "plugin": [],
        "autoupdate": False, "instructions": [],
    }), encoding="utf-8")
    payload = folder / "encargo.md"
    payload.write_text(prompt, encoding="utf-8")
    # OpenCode 1.x conserva su contexto de autenticación en XDG_DATA_HOME.
    for key in ("OPENCODE_CONFIG_CONTENT", "OPENCODE_PERMISSION"):
        env.pop(key, None)
    env.update({
        "OPENCODE_CONFIG": str(config),
        "OPENCODE_CONFIG_DIR": str(folder),
        "XDG_CONFIG_HOME": str(folder / "config"),
        "XDG_STATE_HOME": str(folder / "state"),
        "XDG_CACHE_HOME": str(folder / "cache"),
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    })
    return ["run", "--pure", "--format", "json", "Sigue el encargo de texto adjunto.", "--file", str(payload)], ""


def execute(
    provider: Provider, prompt: str, model: str | None, seconds: float, output_limit: int,
    override: Path | None = None,
) -> AgentResult:
    deadline = time.monotonic() + seconds
    binary = executable(provider, override)
    installed = version(provider, binary)
    if provider == "opencode" and installed.split(".", 1)[0] != "1":
        raise AgentError("El adaptador de OpenCode verifica la configuración de permisos de la CLI 1.x.")
    with tempfile.TemporaryDirectory(prefix=f"ultracode-{provider}-") as directory:
        folder = Path(directory)
        env = dict(os.environ)
        args, stdin = _prepare(provider, folder, prompt, env)
        if provider == "opencode":
            code, config, _ = _process(
                [str(binary), "debug", "config", "--pure"], folder, env,
                min(12, deadline - time.monotonic()), output_limit,
            )
            try:
                effective = json.loads(config)
            except ValueError:
                effective = {}
            if (
                code or not isinstance(effective, dict) or effective.get("permission") != {"*": "deny"}
                or effective.get("mcp") or effective.get("plugin") or effective.get("agent")
            ):
                raise AgentError("No se pudo verificar que OpenCode aplicara la política sin herramientas.")
        if model:
            args.extend(["--model", model])
        if provider == "codex":
            args.append("-")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AgentError("El límite de tiempo terminó antes de iniciar la inferencia.")
        code, stdout, stderr = _process([str(binary), *args], folder, env, remaining, output_limit, stdin)
    if code:
        output = (stdout + stderr).lower()
        hint = ""
        if any(word in output for word in ("not logged", "unauthorized", "401", "authentication")):
            hint = " Comprueba la autenticación del cliente."
        if "failed to initialize state" in output:
            hint = " El cliente no pudo abrir su estado local."
        raise AgentError(f"{provider} terminó con código {code}.{hint}", exit_code=code)
    result = decode(provider, stdout)
    return AgentResult(result.text, result.usage, installed)
