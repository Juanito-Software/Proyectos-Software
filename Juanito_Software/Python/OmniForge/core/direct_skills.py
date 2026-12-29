"""Bounded deterministic handlers for active, previously validated skills.

Never execute a stored command or a model-produced program. Parse the current
request again, bind fresh parameters, enforce the narrow filesystem contract,
and verify the actual result. Unsupported contracts remain agent-guided.
"""
import json
import os
from pathlib import Path
import re
import stat

from core.file_rollback import record_change
from core.skill_intents import _PATTERNS, _NAME, describe

SUPPORTED = {"directory.create", "directory.list", "file.create",
             "file.create.content", "file.read"}
MAX_READ = 64 * 1024
MAX_LIST = 200
_RELEVANT = {
    "directory.create": {"run_command","run_code","write_file","create_directory"},
    "directory.list": {"run_command","run_code","list_dir"},
    "file.create": {"run_command","run_code","write_file"},
    "file.create.content": {"run_command","run_code","write_file"},
    "file.read": {"run_command","run_code","read_file"},
}


def bind(task):
    """Preserve spelling and case of all slot values, unlike semantic folding."""
    intent = describe(task)
    if intent.family not in SUPPORTED:
        return None
    text = task.strip()
    if text.endswith((".", "!")):
        text = text[:-1]
    for pattern, family, _, _ in _PATTERNS:
        if family != intent.family:
            continue
        pattern = pattern.replace(_NAME, f"(?P<name>{_NAME})", 1)
        if family == "file.create.content":
            # Replace only the second occurrence of the original slot pattern.
            index = pattern.rfind(_NAME)
            pattern = pattern[:index] + f"(?P<content>{_NAME})" + pattern[index+len(_NAME):]
        match = re.fullmatch(pattern, text, re.I)
        if match:
            def unquote(value):
                return value[1:-1] if value.startswith(('"','«')) else value
            return family, {key:unquote(value) for key,value in match.groupdict().items()
                            if key in ("name","content") and value is not None}
    return None


def eligible(row, family, profile):
    if not row or row["state"] != "active" or not profile or profile.get("family") != family:
        return False
    try:
        recipe = json.loads(row["recipe"])
        return (recipe.get("schema")==2 and recipe.get("kind")=="observed_trace"
                and any(s.get("tool") in _RELEVANT[family] and s.get("dispatched")
                        and s.get("result")=="returned" for s in recipe.get("steps",[])))
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def _safe_target(config,name):
    # Flat, portable names only; no shell expansion, paths, hidden files,
    # Windows devices, alternate data streams, or trailing dot/space.
    if (not name or len(name)>120 or not name[0].isalnum()
            or any(not (c.isalnum() or c in " _-.") for c in name)
            or name.endswith((".", " "))
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]",name.split(".")[0].rstrip(),re.I)):
        raise ValueError("Nombre no permitido en la vía directa.")
    base = Path.cwd().resolve(strict=True)
    root = config.tools.filesystem_root
    if root is not None and not base.is_relative_to(Path(root).resolve(strict=True)):
        raise PermissionError("El directorio actual está fuera de filesystem_root.")
    target = base / name
    # Reject reparse points (Windows junctions), symbolic links and special files.
    try:
        info = target.lstat()
    except FileNotFoundError:
        return target
    if (stat.S_ISLNK(info.st_mode) or
        getattr(info,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)):
        raise PermissionError("Enlace o punto de reanálisis no permitido.")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise PermissionError("No es un archivo o directorio ordinario.")
    return target


def _read(target):
    flags = os.O_RDONLY | getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0)
    fd = os.open(target, flags)
    with os.fdopen(fd,"rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("El destino no es un archivo ordinario.")
        data = stream.read(MAX_READ+1)
    if len(data)>MAX_READ:
        raise ValueError("Archivo superior al límite de lectura directa (64 KiB).")
    return data


def read_text(config, name):
    """Return exact decoded data, separately from any human-facing report."""
    return _read(_safe_target(config,name)).decode("utf-8")


def list_names(config,name):
    """Bounded raw directory entries for typed dataflow."""
    target=_safe_target(config,name)
    if not target.is_dir():
        raise ValueError("El destino no es un directorio.")
    from itertools import islice
    entries=list(islice(target.iterdir(),MAX_LIST+1))
    if len(entries)>MAX_LIST:
        raise ValueError("Directorio superior al límite de 200 entradas.")
    return sorted(p.name for p in entries)


def execute(config, family, params):
    target = _safe_target(config,params["name"])
    if family == "directory.create":
        # A previous directory is not evidence that this invocation created it.
        target.mkdir()
        if not target.is_dir() or target.is_symlink():
            raise RuntimeError("No se pudo verificar el directorio creado.")
        return f"Directorio creado y verificado: {target}"
    if family in ("file.create","file.create.content"):
        content = params.get("content","").encode("utf-8")
        if len(content)>MAX_READ:
            raise ValueError("Contenido superior al límite de escritura directa (64 KiB).")
        # Exclusive create: never overwrite data, even if a target appears
        # between validation and creation. No implicit rollback on failure.
        with record_change(target, expected=content) as target:
            with target.open("xb") as stream:
                stream.write(content)
            if _read(target)!=content:
                raise RuntimeError("No se pudo verificar el contenido escrito.")
        return f"Archivo creado y contenido verificado: {target} ({len(content)} bytes)"
    if family == "file.read":
        data = _read(target).decode("utf-8")
        return f"Archivo leído ({len(data)} caracteres): {target}\n{data}"
    if family == "directory.list":
        entries=list_names(config,params["name"])
        return f"Directorio listado: {target}\n" + ("\n".join(entries) or "(vacío)")
    raise ValueError("Contrato no disponible para reproducción directa.")
