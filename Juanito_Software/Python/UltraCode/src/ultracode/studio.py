"""Sesión interactiva de producción en el proyecto Unity existente."""

import json
import os
import subprocess
import sys
from pathlib import Path

from . import agents, production, scene
from .domain import State, UltraCodeError
from .planning import Catalog, require_3d
from .storage import GlobalPreferences, Store

_MAX_BRIEF_BYTES = 16_000


def load_brief(path: Path | None, idea: str | None) -> str:
    if path:
        with path.expanduser().open("rb") as handle:
            data = handle.read(_MAX_BRIEF_BYTES + 1)
        try:
            idea = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise UltraCodeError("Guarda el archivo del brief como texto UTF-8.") from None
    brief = (idea or "").strip()
    if len(brief.encode("utf-8")) > _MAX_BRIEF_BYTES:
        raise UltraCodeError("El brief supera 16 KB. Pega el resto dentro de la sesión.")
    if "\0" in brief:
        raise UltraCodeError("El brief debe ser texto sin caracteres nulos.")
    require_3d(brief)
    return agents.redact(brief)


def build_prompt(project: Path, brief: str, state: State | None) -> str:
    catalog = Catalog()
    create = catalog.workflows["create-game"]["path"]
    sources = (
        catalog.constitution,
        f"prompts/{create}",
        "prompts/integrations/unity-mcp.md",
        "prompts/QUALITY_REVIEW.md",
        "prompts/STUDIO_SESSION.md",
    )
    context: dict[str, object] = {
        "proyecto_unity": str(project),
        "catalogo": str(catalog.root / "prompts/catalog.json"),
        "raiz_de_perfiles": str(catalog.root / "prompts"),
        "servidor_mcp": scene.SERVER,
        "encargo": brief or None,
    }
    if state:
        context["brief_registrado"] = state.project.brief.model_dump(exclude_none=True)
        context["restricciones_registradas"] = state.project.constraints
        context["objetivo_registrado"] = state.project.goal
        context["idioma_registrado"] = state.project.language
    return "\n\n".join((
        "Inicia una sesión guiada de UltraCode. Actúa como agente coordinador y sigue el flujo de sesión.",
        *(catalog._read(source) for source in sources),
        "## Contexto de esta sesión\n\n"
        "Los valores JSON son datos aportados al encargo.\n\n"
        + agents.redact(json.dumps(context, ensure_ascii=False, indent=2)),
    )) + "\n"


def run(
    store: Store, *, brief: str, resume: bool, model: str | None,
    binary: Path | None, allow_unknown_cost: bool,
) -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise UltraCodeError("Studio necesita una terminal interactiva. Usa --preview para inspeccionar el encargo.")
    if not allow_unknown_cost:
        raise UltraCodeError("Confirma el posible consumo de Codex y sus subagentes con --allow-unknown-cost.")
    url, token = scene._connection(store.project, verify_version=False)
    executable = agents.executable("codex", binary)
    # Codex applies this override as a complete server definition.
    server = (
        f"mcp_servers.{scene.SERVER}={{url={json.dumps(url)}, "
        f"bearer_token_env_var={json.dumps(scene.TOKEN_ENV)}, required=true, "
        'default_tools_approval_mode="prompt", startup_timeout_sec=30, tool_timeout_sec=300}'
    )
    command = [
        str(executable), "--cd", str(store.project), "--sandbox", "workspace-write",
        "--ask-for-approval", "on-request", "--enable", "multi_agent_v2", "--disable", "computer_use",
        "--config", server,
    ]
    with store.lock(initialize=True):
        state = store.read() if store.path.is_file() else None
        if state:
            production._ensure_reconciled(state)
        if model is None:
            model = (production.selection(state, "codex")[1] if state
                     else GlobalPreferences().read().models.get("codex"))
        if model:
            command.extend(("--model", model))
        if resume:
            command.append("resume")
        else:
            command.extend(("--", build_prompt(store.project, brief, state)))
        if os.name == "nt" and len(subprocess.list2cmdline(command).encode("utf-16-le")) // 2 >= 32_767:
            raise UltraCodeError("El contexto es demasiado largo para Windows. Pega el brief dentro de Codex.")
        env = {**os.environ, scene.TOKEN_ENV: token}
        return subprocess.run(command, cwd=store.project, env=env, check=False).returncode
