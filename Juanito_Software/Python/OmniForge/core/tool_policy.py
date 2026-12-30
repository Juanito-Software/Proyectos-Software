"""Política de despacho y aprobaciones locales de un solo uso."""

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit
from uuid import uuid4

from core.file_rollback import DATABASE as ROLLBACK_DATABASE
from core.projects import restricted_workspace
from core.sessions import DATABASE as SESSION_DATABASE
from core.shared_skills import DATABASE as SKILLS_DATABASE
from core.task_control import before_effect, check_cancelled


class PolicyBlocked(PermissionError):
    """La llamada se detuvo antes de despachar la herramienta."""


class PathOutsideScope(PolicyBlocked):
    """La ruta resuelta queda fuera del ámbito autorizado."""


class ApprovalRequired(PolicyBlocked):
    def __init__(self, request_id):
        self.id = request_id
        super().__init__(f"Se requiere aprobación {request_id}. Usa --ver-aprobacion y --aprobar-herramienta.")


_approval_prompt = ContextVar("approval_prompt", default=None)


@contextmanager
def interactive_approvals(prompt):
    """Instala la confirmación del operador para el turno de esta sesión."""
    token = _approval_prompt.set(prompt)
    try:
        yield
    finally:
        _approval_prompt.reset(token)


DECISIONS = {"allow", "deny", "approval"}
_FILES = {
    "read_file": ("file.read", "path"), "list_dir": ("directory.list", "path"),
    "write_file": ("file.write", "path"), "delete_file": ("file.delete", "path"),
    "file.read": ("file.read", "name"), "directory.list": ("directory.list", "name"),
    "file.create": ("file.write", "name"), "file.create.content": ("file.write", "name"),
    "directory.create": ("directory.create", "name"), "directory.entries": ("directory.list", "name"),
    "path.exists": ("file.read", "name"),
}
_DESKTOP = frozenset({
    "take_screenshot", "get_screen_size", "get_mouse_position", "click", "double_click", "right_click",
    "move_mouse", "drag", "scroll", "type_text", "press_key", "copy_to_clipboard", "get_clipboard",
    "get_current_url", "list_open_windows", "sleep_seconds", "read_screen_text", "find_text_on_screen",
    "describe_screen", "find_element", "notify", "speak_text",
})
_SYSTEM = frozenset({"get_system_info", "get_running_processes", "plugin.list_processes"})
_TEXT = frozenset({"text.upper", "text.lower", "text.trim", "text.replace", "text.equal"})
_NETWORK = frozenset({
    "browser_open", "browser_navigate", "browser_snapshot", "browser_click", "browser_type",
    "browser_press_key", "browser_wait", "browser_media_status", "browser_close",
    "fetch_url", "browse_url", "web_search", "extract_page_content",
    "browser.search.google", "browser.search.youtube", "browser.play_first.youtube",
})
_APP_DIR = Path(__file__).resolve().parents[1]
_APP_CODE = tuple(_APP_DIR / name for name in ("core", "tools", "skills", ".venv", "main.py", "config.py"))
_RULES = {action for action, _ in _FILES.values()} | {"system", "text"}


def _encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class Profile:
    name: str
    revision: str
    roots: tuple[Path, ...]
    legacy_root: Path | None
    protected: tuple[Path, ...]
    controls: dict
    rules: dict
    ttl: int
    project_root: Path | None = None
    working_root: Path | None = None


def _policy_path(config):
    path = getattr(config.tools, "policy_path", None)
    if not path:
        return None
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        raise PolicyBlocked("La ruta de OMNIFORGE_TOOL_POLICY debe ser absoluta.")
    return candidate.resolve()


def _path_list(values, base):
    if not isinstance(values, list) or not all(isinstance(value, str) and value for value in values):
        raise ValueError("Se esperaba una lista de rutas.")
    return tuple((base / value).resolve() for value in values)


def _profile(config, cwd):
    path = _policy_path(config)
    project = config.project
    workspace = restricted_workspace(config, cwd)
    protected_workspace = (Path(config.memory.path).resolve().parent,) if workspace else ()
    if project:
        protected_workspace = (project.state_root, project.manifest)
    if path is None:
        if workspace is None:
            return None
        root = config.tools.filesystem_root
        project_root = project.root if project else None
        return Profile("proyecto" if project else "carpeta-local", "politica-local",
                       (project_root or workspace,), Path(root).resolve() if root else None,
                       protected_workspace, dict.fromkeys(("network", "terminal", "desktop", "plugins"), "deny"),
                       {}, 300, project_root, workspace)
    try:
        source = path.read_bytes()
        data = json.loads(source)
        if not isinstance(data, dict) or set(data) - {"default", "profiles", "projects"}:
            raise ValueError("Campos de política inválidos.")
        name, profiles = data["default"], data["profiles"]
        if not isinstance(profiles, dict) or name not in profiles:
            raise ValueError("El perfil predeterminado debe existir.")
        projects = data.get("projects", {})
        if not isinstance(projects, dict) or any(value not in profiles for value in projects.values()):
            raise ValueError("Las asignaciones de proyecto deben indicar perfiles declarados.")
        matching = [(policy_root, projects[entry]) for entry in projects
                    if cwd.is_relative_to(policy_root := (path.parent / entry).resolve())]
        base, name = max(matching, key=lambda match: len(match[0].parts)) if matching else (path.parent, name)
        settings = profiles[name]
        domains = {"network", "terminal", "desktop", "plugins"}
        if not isinstance(settings, dict) or set(settings) - (domains | {"roots", "rules", "approval_ttl_seconds"}):
            raise ValueError("Campos de perfil inválidos.")
        controls = {key: settings.get(key, "deny") for key in domains}
        rules = settings.get("rules", {})
        ttl = settings.get("approval_ttl_seconds", 300)
        if (not isinstance(rules, dict) or set(rules) - _RULES or
                any(value not in DECISIONS for value in (*controls.values(), *rules.values()))):
            raise ValueError("Solo se admiten las operaciones declaradas y allow, deny o approval.")
        if type(ttl) is not int or not 1 <= ttl <= 3600:
            raise ValueError("approval_ttl_seconds debe estar entre 1 y 3600.")
        db_path = _db_path(config)
        memory = Path(config.memory.path).resolve()
        state = (db_path, memory, memory.with_suffix(".db"), memory.with_suffix(".embeddings.json"),
                 *(db_path.parent / name for name in (
                     "agent_checkpoints.db", "task_queue.db", "task_queue.worker.db",
                     "workflow_runs.sqlite3", "procedures.sqlite3", SKILLS_DATABASE, ROLLBACK_DATABASE,
                     SESSION_DATABASE, "sessions.worker.db",
                 )))
        protected = (path, _APP_DIR / ".env", db_path.parent / "avisos", *state,
                     *(item.with_name(item.name + suffix) for item in state
                       for suffix in ("-wal", "-shm", "-journal")))
        return Profile(name, _digest(source), _path_list(settings.get("roots", ["."]), base),
                       Path(config.tools.filesystem_root).resolve() if config.tools.filesystem_root else None,
                       protected + protected_workspace, controls, rules, ttl, project.root if project else None,
                       workspace)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise PolicyBlocked(f"No se pudo cargar la política de herramientas: {exc}") from exc


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _db_path(config):
    return Path(config.memory.path).resolve().parent / "tool_policy.db"


class ApprovalStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payload TEXT NOT NULL,
                    state TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS approvals_by_fingerprint ON approvals(fingerprint,expires);
                CREATE TABLE IF NOT EXISTS tool_audit (
                    at INTEGER NOT NULL, profile TEXT NOT NULL, tool TEXT NOT NULL,
                    origin TEXT NOT NULL, decision TEXT NOT NULL, approval_id TEXT
                );
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db

    @staticmethod
    def _audit(db, payload, decision, now, request_id=None):
        db.execute("INSERT INTO tool_audit VALUES(?,?,?,?,?,?)",
                   (now,payload["profile"],payload["tool"],payload["origin"],decision,request_id))

    def audit(self, payload, decision, now, request_id=None):
        with self.db() as db:
            self._audit(db, payload, decision, now, request_id)

    def request(self, payload, ttl, now, *, consume):
        encoded = _encoded(payload)
        fingerprint = _digest(encoded.encode("utf-8"))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                SELECT id,state FROM approvals WHERE fingerprint=? AND expires>?
                AND state IN ('pending','approved','denied') ORDER BY rowid DESC LIMIT 1
            """, (fingerprint, now)).fetchone()
            if row is None:
                request_id, state = uuid4().hex, "pending"
                db.execute("INSERT INTO approvals VALUES(?,?,?,?,?)",
                           (request_id,fingerprint,encoded,state,now+ttl))
            else:
                request_id, state = row["id"], row["state"]
                if state == "approved" and consume:
                    db.execute("UPDATE approvals SET state='consumed' WHERE id=?", (request_id,))
            self._audit(db, payload, "consumed" if state == "approved" and consume else state, now, request_id)
        return request_id, state

    def decide(self, request_id, approve, *, now=None, consume=False):
        now = int(time.time()) if now is None else now
        state = "approved" if approve else "denied"
        stored_state = "consumed" if approve and consume else state
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM approvals WHERE id=? AND state='pending' AND expires>?",
                             (request_id,now)).fetchone()
            if row is None:
                raise ValueError("No hay una aprobación pendiente y vigente con ese identificador.")
            db.execute("UPDATE approvals SET state=? WHERE id=?", (stored_state,request_id))
            payload = json.loads(row["payload"])
            self._audit(db, payload, "operator_" + state, now, request_id)
            if stored_state == "consumed":
                self._audit(db, payload, stored_state, now, request_id)
        return state

    def recent(self):
        with self.db() as db:
            return [dict(row) for row in db.execute("""
                SELECT id,state,expires,json_extract(payload,'$.tool') tool,
                json_extract(payload,'$.profile') profile FROM approvals ORDER BY rowid DESC LIMIT 50
            """)]

    def inspect(self, request_id):
        if not re.fullmatch(r"[a-f0-9]{32}", request_id):
            raise ValueError("Identificador de aprobación inválido.")
        with self.db() as db:
            row = db.execute("SELECT * FROM approvals WHERE id=?", (request_id,)).fetchone()
        if row is None:
            raise ValueError("Aprobación no encontrada.")
        return {"id": row["id"], "state": row["state"], "expires": row["expires"], **json.loads(row["payload"])}

    def audit_history(self):
        with self.db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM tool_audit ORDER BY rowid DESC LIMIT 100")]


def store_for(config):
    return ApprovalStore(_db_path(config))


def _file_path(profile, path, cwd, kind):
    if not isinstance(path, str) or not path:
        raise PolicyBlocked("La herramienta necesita una ruta explícita.")
    windows = PureWindowsPath(path)
    if windows.drive.startswith("\\") or any(
        ":" in part or PureWindowsPath(part).is_reserved()
        or (part not in (".", "..") and part.endswith((" ", ".")))
        for part in windows.parts if part != windows.anchor
    ):
        raise PolicyBlocked("La ruta de dispositivo, de red o de flujo alternativo está denegada.")
    target = (cwd / path).resolve()
    if target.drive.startswith("\\"):
        raise PolicyBlocked("La ruta resuelta es una ruta de red denegada.")
    if profile.roots and not any(target.is_relative_to(root) for root in profile.roots):
        raise PathOutsideScope("La ruta queda fuera de las raíces autorizadas.")
    if profile.project_root and not target.is_relative_to(profile.project_root):
        raise PathOutsideScope("La ruta queda fuera del proyecto activo.")
    if profile.working_root and not target.is_relative_to(profile.working_root):
        raise PathOutsideScope("La ruta queda fuera de la carpeta de trabajo.")
    if profile.legacy_root and not target.is_relative_to(profile.legacy_root):
        raise PathOutsideScope("La ruta queda fuera de filesystem_root.")
    if any(target.is_relative_to(protected) for protected in profile.protected):
        raise PolicyBlocked("El archivo pertenece al estado reservado de OmniForge.")
    if kind in ("file.write", "file.delete") and any(protected.is_relative_to(target)
                                                      for protected in profile.protected):
        raise PolicyBlocked("La ruta contiene estado reservado de OmniForge.")
    if kind in ("file.write", "file.delete", "directory.create") and any(
        target.is_relative_to(code) for code in _APP_CODE
    ):
        raise PolicyBlocked("El código y los plugins instalados pertenecen al entorno de confianza.")
    return str(target)


def _permission(profile, tool):
    if tool in _FILES:
        kind, _ = _FILES[tool]
        return profile.rules.get(kind, "approval" if kind == "file.delete" else "allow")
    if tool in _NETWORK:
        return profile.controls["network"]
    if tool in _SYSTEM or tool in _TEXT:
        return profile.rules.get("system" if tool in _SYSTEM else "text", "allow")
    domain = ("terminal" if tool in {"run_command","run_code"} else
              "desktop" if tool in _DESKTOP else "plugins")
    if (profile.roots or profile.project_root or profile.working_root or profile.legacy_root
            or profile.controls["network"] != "allow"
            or any(value != "allow" for value in profile.rules.values())):
        raise PolicyBlocked(f"{domain} requiere un perfil de host sin restricciones o aislamiento del sistema.")
    return profile.controls[domain]


def _decision(profile, tool, args, cwd):
    target = None
    if tool in _FILES:
        kind, field = _FILES[tool]
        target = _file_path(profile, args.get(field, "." if tool == "list_dir" else None), cwd, kind)
    elif tool in _NETWORK and "url" in args:
        url = urlsplit(args["url"])
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            raise PolicyBlocked("Las herramientas de red requieren una URL HTTP(S) sin credenciales.")
    return _permission(profile, tool), target


def tools_for_policy(config, tools):
    """Filtra por permiso general. El despacho comprueba cada argumento."""
    profile = _profile(config, Path.cwd().resolve())
    if profile is None:
        return tools
    available = []
    for tool in tools:
        try:
            if _permission(profile, tool.name) != "deny":
                available.append(tool)
        except PolicyBlocked:
            continue
    return available


def _call_profile(config, cwd, require_approval):
    profile = _profile(config, cwd)
    if profile is None and require_approval:
        root = config.tools.filesystem_root
        profile = Profile("local", "sin-politica", (), Path(root).resolve() if root else None,
                          (), {}, {}, 300)
    return profile


def authorize(config, tool, args, origin, *, now=None, preflight=False, consume=True, require_approval=False):
    """Decide antes del efecto y consume una aprobación solo en el despacho real."""
    check_cancelled()
    has_effect = tool not in _TEXT and _FILES.get(tool, (None,))[0] not in ("file.read", "directory.list")
    cwd = Path.cwd().resolve()
    profile = _call_profile(config, cwd, require_approval)
    if profile is None:
        if has_effect and not preflight and consume:
            before_effect()
        return
    requested_at = int(time.time()) if now is None else now
    payload = {"profile": profile.name, "revision": profile.revision, "tool": tool,
               "origin": origin, "cwd": str(cwd), "args": args}
    try:
        if not isinstance(args, dict):
            raise PolicyBlocked("Los argumentos de la herramienta deben ser un objeto.")
        decision, target = _decision(profile, tool, args, cwd)
        if decision == "deny":
            raise PolicyBlocked(f"La política del proyecto deniega {tool}.")
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        store_for(config).audit(payload, "blocked", requested_at)
        if isinstance(exc, PolicyBlocked):
            raise
        raise PolicyBlocked(f"No se pudo comprobar el alcance de {tool}: {exc}") from exc
    if preflight:
        return
    store = store_for(config)
    if decision == "allow" and not require_approval:
        if consume:
            store.audit(payload, "allow", requested_at)
            if has_effect:
                before_effect()
        return
    if target is not None:
        payload["resolved_path"] = target
    request_id, state = store.request(payload, profile.ttl, requested_at, consume=consume)
    prompt = _approval_prompt.get()
    if state == "pending" and prompt is not None:
        original = _encoded(payload)
        choice = prompt(store.inspect(request_id))
        if choice is not None:
            check_cancelled()
            answered_at = int(time.time()) if now is None else now
            if choice and (
                cwd != Path.cwd().resolve() or _call_profile(config, cwd, require_approval) != profile
                or _encoded(payload) != original or _decision(profile, tool, args, cwd) != (decision, target)
            ):
                store.audit(payload, "blocked", answered_at, request_id)
                raise PolicyBlocked("La acción o la política cambió mientras se esperaba la aprobación.")
            try:
                state = store.decide(request_id, choice, now=answered_at, consume=consume)
            except ValueError as exc:
                raise PolicyBlocked(str(exc)) from exc
    if state == "denied":
        raise PolicyBlocked(f"La aprobación {request_id} fue rechazada.")
    if state != "approved":
        raise ApprovalRequired(request_id)
    if has_effect and consume:
        before_effect()
