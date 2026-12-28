"""Lectura acotada de la escena activa mediante Codex y Unity MCP 2.3.0."""

import json
import os
import re
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

SERVER = "ai-game-developer"
TOKEN_ENV = "ULTRACODE_UNITY_MCP_TOKEN"
READ_TOOLS = ("rql-schema", "rql-query")
SCENE_QUERY = "scenes | select name path"
SCHEMA = {
    "type": "object",
    "properties": {
        "scene_name": {"type": ["string", "null"]},
        "scene_path": {"type": ["string", "null"]},
    },
    "required": ["scene_name", "scene_path"],
    "additionalProperties": False,
}
PROMPT = f"""Consulta únicamente la escena del Editor de Unity asociado a este
servidor de proyecto. Usa rql-schema para verificar la fuente scenes. Después usa
rql-query con esta consulta exacta: {SCENE_QUERY}
Si la herramienta confirma exactamente una escena cargada, devuelve su nombre
y su ruta exacta si existe. Devuelve null en ambos campos si hay cero o varias
escenas, si el Editor está desconectado o si falla la comprobación. No ejecutes
otras consultas ni uses otros tipos de herramientas."""


class SceneReadError(Exception):
    """Un bloqueo que puede mostrarse sin revelar datos de configuración."""


@dataclass(frozen=True)
class SceneResult:
    scene_name: str
    scene_path: str | None
    provider: str = "codex"
    server: str = SERVER
    tool: str = "rql-query"


def _project_file(project: Path, relative: str) -> Path:
    path = (project / relative).resolve()
    if not path.is_relative_to(project) or not path.is_file():
        raise SceneReadError(f"Falta un archivo interno del proyecto: {relative}.")
    return path


def _connection(project: Path, *, verify_version: bool = True) -> tuple[str, str]:
    project = project.resolve()
    assets = (project / "Assets").resolve()
    if not assets.is_dir() or not assets.is_relative_to(project):
        raise SceneReadError("La carpeta no contiene Assets dentro del proyecto Unity.")
    _project_file(project, "ProjectSettings/ProjectVersion.txt")
    manifest_path = _project_file(project, "Packages/manifest.json")
    config_path = _project_file(project, ".codex/config.toml")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        version = manifest["dependencies"]["com.ivanmurzak.unity.mcp"]
        connection = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
        server = connection["mcp_servers"][SERVER]
        url = urlsplit(server["url"])
        authorization = next(
            value for key, value in server["http_headers"].items()
            if key.lower() == "authorization"
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        raise SceneReadError("No se pudo leer la configuración Unity MCP del proyecto.") from None
    if verify_version and version != "2.3.0":
        raise SceneReadError("La lista de herramientas de solo lectura se verificó para Unity MCP 2.3.0.")
    if (
        server.get("enabled", True) is not True
        or url.scheme != "https"
        or url.netloc != "ai-game.dev"
        or not re.fullmatch(r"/mcp/p/[a-zA-Z0-9_-]+", url.path)
        or url.query or url.fragment
    ):
        raise SceneReadError("Se requiere un endpoint HTTPS de proyecto de AI Game Dev habilitado.")
    if not isinstance(authorization, str) or not re.fullmatch(r"Bearer [!-~]+", authorization):
        raise SceneReadError("Falta la credencial Bearer en la configuración existente de Codex.")
    return url.geturl(), authorization.removeprefix("Bearer ")


def _codex_executable(override: Path | None) -> Path:
    if override is None:
        from .agents import AgentError, executable

        try:
            return executable("codex")
        except AgentError as error:
            raise SceneReadError(str(error)) from None
    binary = override.resolve()
    if not binary.is_file() or (os.name == "nt" and binary.suffix.lower() != ".exe"):
        raise SceneReadError("Se necesita el ejecutable nativo de Codex, no un lanzador de shell.")
    return binary


def _json_value(text: str) -> object:
    try:
        return json.loads(text)
    except ValueError:
        return None


def _scene_rows(result: dict) -> list:
    """Convierte una tabla compacta de RQL o una lista estructurada de MCP."""
    content = result.get("content")
    if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
        return []
    text = content[0].get("text")
    if not isinstance(text, str):
        return []
    data = _json_value(text)
    if isinstance(data, list):
        return data
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if [column.strip() for column in line.strip("|").split("|")] != ["name", "path"]:
            continue
        rows = []
        for row in lines[index + 1:]:
            if re.fullmatch(r"[|+: -]+", row):
                continue
            columns = row[1:-1].split("|") if row.startswith("|") and row.endswith("|") else row.split("|")
            if len(columns) != 2:
                return []
            name, path = (column.strip() for column in columns)
            rows.append({"name": name, "path": path})
        return rows
    return []


def _scene_result(output: str) -> SceneResult:
    completed_turn = False
    schema_seen = False
    query_seen = False
    row_count = 0
    candidate_scenes = set()
    final = None
    for line in output.splitlines():
        event = _json_value(line)
        if not isinstance(event, dict):
            continue
        if event.get("type") == "turn.completed":
            completed_turn = True
        if event.get("type") not in {"item.started", "item.updated", "item.completed"}:
            continue
        item = event.get("item")
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind in {"file_change", "command_execution", "collab_tool_call", "web_search"}:
            raise SceneReadError("Codex intentó una operación ajena a la consulta autorizada.")
        if kind == "mcp_tool_call":
            if item.get("server") != SERVER or item.get("tool") not in READ_TOOLS:
                raise SceneReadError("Se observó una herramienta ajena a la lista de solo lectura.")
            if item["tool"] == "rql-query":
                arguments = item.get("arguments")
                if isinstance(arguments, dict) and arguments.get("query") != SCENE_QUERY:
                    raise SceneReadError("Codex emitió una consulta fuera del alcance autorizado.")
            if event["type"] != "item.completed" or item.get("status") != "completed" or item.get("error"):
                continue
            result = item.get("result")
            if not isinstance(result, dict):
                continue
            if item["tool"] == "rql-schema":
                schema_seen = True
                continue
            if not schema_seen:
                continue
            if item.get("arguments") != {"query": SCENE_QUERY} or query_seen:
                raise SceneReadError("Se esperaba una única consulta exacta de escenas de Unity MCP.")
            query_seen = True
            rows = _scene_rows(result)
            row_count = len(rows)
            if row_count != 1 or not isinstance(rows[0], dict):
                continue
            name, path = rows[0].get("name"), rows[0].get("path") or None
            if isinstance(name, str) and (path is None or isinstance(path, str)):
                candidate_scenes.add((name, path))
        if kind == "agent_message" and event["type"] == "item.completed":
            message = item.get("text")
            final = _json_value(message) if isinstance(message, str) else None
    if completed_turn and isinstance(final, dict) and {"scene_name", "scene_path"} == final.keys():
        name, path = final["scene_name"], final["scene_path"]
        if (
            isinstance(name, str) and name.strip() and (path is None or isinstance(path, str))
            and candidate_scenes == {(name, path)}
        ):
            return SceneResult(name, path)
    if row_count > 1:
        raise SceneReadError("Hay varias escenas cargadas. Unity MCP 2.3.0 no indica cuál está activa en esta consulta.")
    raise SceneReadError(
        "Codex no acreditó una única escena activa en Unity MCP "
        f"(esquema: {'sí' if schema_seen else 'no'}, consulta completada: "
        f"{'sí' if query_seen else 'no'}, filas verificables: {row_count})."
    )


def _process_error(details: str) -> SceneReadError:
    if "failed to initialize state" in details or "failed to open state" in details:
        return SceneReadError("Codex no pudo abrir su estado local. Comprueba los permisos del host de Codex.")
    if "401" in details or "403" in details or "unauthorized" in details:
        return SceneReadError("Codex o Unity MCP rechazó la credencial. Comprueba ambas sesiones.")
    if any(signal in details for signal in ("handshak", "mcp startup", "transport", "connection")):
        return SceneReadError("Codex no pudo establecer la conexión necesaria. Comprueba Unity y su servidor MCP.")
    return SceneReadError("Codex terminó con error antes de acreditar la escena activa.")


def read_active_scene(
    project: Path, codex_bin: Path | None = None, *, timeout: float = 90, model: str | None = None,
) -> SceneResult:
    url, token = _connection(project)
    executable = _codex_executable(codex_bin)
    # La sesión no carga archivos del proyecto ni del perfil global de Codex.
    server_config = (
        f"mcp_servers.{SERVER}={{url={json.dumps(url)}, "
        f"bearer_token_env_var={json.dumps(TOKEN_ENV)}, "
        f"enabled_tools={json.dumps(READ_TOOLS)}, required=true, "
        "startup_timeout_sec=15, tool_timeout_sec=25}"
    )
    env = {**os.environ, TOKEN_ENV: token}
    try:
        with tempfile.TemporaryDirectory(prefix="ultracode-scene-") as temporary:
            schema = Path(temporary) / "scene.schema.json"
            schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
            command = [
                str(executable), "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--skip-git-repo-check", "--sandbox", "read-only", "--json", "--color", "never",
                "--disable", "shell_tool", "--disable", "apps", "--disable", "multi_agent_v2",
                "--config", "web_search=\"disabled\"", "--config", server_config,
                "--output-schema", str(schema),
            ]
            if model:
                command.extend(["--model", model])
            command.append("-")
            result = subprocess.run(
                command, cwd=temporary, env=env, input=PROMPT, encoding="utf-8",
                errors="replace", capture_output=True, timeout=timeout, check=False,
            )
    except subprocess.TimeoutExpired:
        raise SceneReadError("Codex excedió el límite de tiempo. Sin resultado verificado.") from None
    except OSError:
        raise SceneReadError("No se pudo iniciar Codex o preparar el directorio temporal.") from None
    if result.returncode:
        raise _process_error((result.stderr + result.stdout).lower())
    return _scene_result(result.stdout)
