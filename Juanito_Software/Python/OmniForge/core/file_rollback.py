"""Versiones locales acotadas para las mutaciones explícitas de archivos."""

import difflib
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from core.task_control import check_cancelled


DATABASE = "file_rollback.db"
MAX_BYTES = 1024 * 1024
MAX_VERSIONS = 128
_task = ContextVar("file_rollback_task", default=None)


@contextmanager
def track_task(config, task_id):
    token = _task.set((config, task_id, Path.cwd().resolve()))
    try:
        yield
    finally:
        _task.reset(token)


@contextmanager
def _db(config):
    directory = Path(config.memory.path).resolve().parent
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / DATABASE, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""
            CREATE TABLE IF NOT EXISTS file_changes (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL, workspace TEXT NOT NULL,
                path TEXT NOT NULL, state TEXT NOT NULL, before_stamp TEXT NOT NULL,
                before_data BLOB, after_stamp TEXT
            )
        """)
        with db:
            yield db


def _safe_path(config, path):
    path = Path(path)
    absolute = Path(os.path.abspath(path))
    if path.resolve() != absolute:
        raise PermissionError("La reversión solo admite rutas sin enlaces ni redirecciones.")
    if any(part.casefold() == ".git" for part in absolute.parts):
        raise PermissionError("La ruta pertenece al historial Git.")
    directory = Path(config.memory.path).resolve().parent
    if absolute.parent == directory and absolute.name.casefold() in {
        DATABASE, DATABASE + "-journal", DATABASE + "-wal", DATABASE + "-shm"
    }:
        raise PermissionError("La ruta pertenece al diario de reversión.")
    return absolute


def _identity(info):
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


def _snapshot(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "null", None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
        raise PermissionError("El destino debe ser un archivo ordinario sin enlaces.")
    identity = _identity(info)
    data = None
    if info.st_size <= MAX_BYTES:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if _identity(os.fstat(stream.fileno())) != identity:
                raise ValueError("Conflicto: el archivo cambió al abrirlo.")
            data = stream.read(MAX_BYTES + 1)
            if len(data) != info.st_size or _identity(os.fstat(stream.fileno())) != identity:
                raise ValueError("Conflicto: el archivo cambió durante la lectura.")
    if _identity(path.lstat()) != identity:
        raise ValueError("Conflicto: el archivo cambió durante la comprobación.")
    stamp = {"identity": identity, "sha256": hashlib.sha256(data).hexdigest() if data is not None else None}
    return json.dumps(stamp), data


@contextmanager
def record_change(path, *, expected):
    """Persiste la versión anterior antes de permitir que la herramienta actúe."""
    task = _task.get()
    if task is None:
        yield path
        return
    config, task_id, workspace = task
    path = _safe_path(config, path)
    change_id = uuid4().hex
    with _db(config) as db:
        db.execute("BEGIN IMMEDIATE")
        before, data = _snapshot(path)
        db.execute("""
            INSERT INTO file_changes VALUES (?, ?, ?, ?, 'uncertain', ?, ?, NULL)
        """, (change_id, task_id, str(workspace), str(path), before, data))
        db.execute("""
            DELETE FROM file_changes WHERE rowid IN (
                SELECT rowid FROM file_changes ORDER BY rowid DESC LIMIT -1 OFFSET ?
            )
        """, (MAX_VERSIONS,))
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        check_cancelled()
        if (not db.execute("SELECT 1 FROM file_changes WHERE id=?", (change_id,)).fetchone()
                or _snapshot(_safe_path(config, path))[0] != before):
            raise ValueError("Conflicto: el destino cambió antes de escribir.")
        yield path
        after, new_data = _snapshot(_safe_path(config, path))
        observed = json.loads(after)
        if expected is None:
            verified = observed is None
        elif len(expected) <= MAX_BYTES:
            verified = new_data == expected
        else:
            verified = observed is not None and observed["identity"][3] == len(expected)
        if not verified:
            raise ValueError("Conflicto: el resultado del cambio no coincide con lo solicitado.")
        if before == after:
            db.execute("DELETE FROM file_changes WHERE id=?", (change_id,))
        else:
            bounded = (before == "null" or data is not None) and (after == "null" or new_data is not None)
            db.execute("UPDATE file_changes SET state=?, after_stamp=? WHERE id=?",
                       ("ready" if bounded else "oversized", after, change_id))


def list_changes(config, task_id):
    with _db(config) as db:
        return [dict(row) for row in db.execute("""
            SELECT id,task_id,workspace,path,state FROM file_changes
            WHERE task_id=? ORDER BY rowid DESC
        """, (task_id,))]


def _change(db, change_id):
    row = db.execute("SELECT * FROM file_changes WHERE id=?", (change_id,)).fetchone()
    if row is None:
        raise ValueError("Cambio de archivo no encontrado.")
    return row


def _current(config, row):
    try:
        path = _safe_path(config, row["path"])
        stamp, data = _snapshot(path)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValueError(f"Conflicto: no se pudo comprobar el destino: {exc}") from exc
    return path, stamp, data


def _diff(current, previous):
    if any(data and (b"\x00" in data or len(data) > 8192) for data in (current, previous)):
        return None
    try:
        left, right = [(data or b"").decode("utf-8").splitlines() for data in (current, previous)]
    except UnicodeDecodeError:
        return None
    lines = difflib.unified_diff(left, right, "actual", "versión anterior", lineterm="")
    return "\n".join(lines)


def preview(config, change_id):
    with _db(config) as db:
        row = _change(db, change_id)
    result = {key: row[key] for key in ("id", "task_id", "path", "state")}
    if row["state"] != "ready":
        return result
    action = ("delete" if row["before_stamp"] == "null" else
              "recreate" if row["after_stamp"] == "null" else "replace")
    result.update(action=action, before=json.loads(row["before_stamp"]), after=json.loads(row["after_stamp"]))
    try:
        _, stamp, data = _current(config, row)
    except ValueError:
        return {**result, "conflict": True}
    return {**result, "conflict": stamp != row["after_stamp"], "diff": _diff(data, row["before_data"])}


def _assert_current(config, row):
    path, stamp, _ = _current(config, row)
    if stamp != row["after_stamp"]:
        raise ValueError("Conflicto: el archivo cambió después de la tarea.")
    return path


def restore(config, change_id):
    from core.tool_policy import authorize

    with _db(config) as db:
        db.execute("BEGIN IMMEDIATE")
        row = _change(db, change_id)
        if row["state"] != "ready":
            raise ValueError(f"El cambio no se puede restaurar en estado {row['state']}.")
        if Path(row["workspace"]) != Path.cwd().resolve():
            raise ValueError(f"Ejecuta la restauración desde {row['workspace']}.")
        path = _assert_current(config, row)
        previous = json.loads(row["before_stamp"])
        tool = "delete_file" if previous is None else "write_file"
        authorize(config, tool, {"path": str(path), "change_id": change_id, "expected": row["after_stamp"]},
                  "reversion", require_approval=True)
        if previous is None:
            _assert_current(config, row).unlink()
        else:
            with NamedTemporaryFile(dir=path.parent, delete=False) as buffer:
                temporary = Path(buffer.name)
                try:
                    buffer.write(row["before_data"])
                    buffer.flush()
                    os.fsync(buffer.fileno())
                    buffer.close()
                    temporary.chmod(stat.S_IMODE(previous["identity"][2]))
                    _assert_current(config, row)
                    if row["after_stamp"] != "null":
                        temporary.replace(path)
                    elif os.name == "nt":
                        temporary.rename(path)
                    else:
                        os.link(temporary, path)
                finally:
                    buffer.close()
                    if os.name == "nt" and temporary.exists():
                        temporary.chmod(stat.S_IREAD | stat.S_IWRITE)
                    temporary.unlink(missing_ok=True)
        db.execute("UPDATE file_changes SET state='restored' WHERE id=?", (change_id,))
    return {"id": change_id, "path": str(path), "state": "restored"}
