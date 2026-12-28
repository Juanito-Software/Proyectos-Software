"""Persistencia JSON, bloqueo de proyecto y checkpoints de solo lectura."""

import errno
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from .domain import Checkpoint, Preferences, State, UltraCodeError

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def inside(root: Path, relative: str) -> Path:
    target = root / relative
    resolved = target.resolve()
    if not resolved.is_relative_to(root) or resolved != target:
        raise UltraCodeError(f"Ruta externa o redirigida: {relative}.")
    return target


def unity_root(path: Path) -> Path:
    root = path.expanduser().resolve()
    if not inside(root, "Assets").is_dir():
        raise UltraCodeError("Selecciona la raíz de un proyecto existente de Unity con Assets.")
    for relative in ("Packages/manifest.json", "ProjectSettings/ProjectVersion.txt"):
        if not inside(root, relative).is_file():
            raise UltraCodeError(f"Falta {relative} en el proyecto Unity.")
    return root


@contextmanager
def locked(lock: Path) -> Iterator[None]:
    # Nunca se elimina el archivo: todos los escritores bloquean el mismo inode.
    with lock.open("a+b") as handle:
        if not handle.tell():
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if sys.platform == "win32":
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                raise UltraCodeError("Otra operación ya usa este proyecto o configuración.") from error
            raise
        try:
            yield
        finally:
            if sys.platform == "win32":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_write(path: Path, payload: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class Store:
    def __init__(self, path: Path):
        self.project = unity_root(path)
        self.directory = inside(self.project, ".ultracode")
        self.path = inside(self.directory, "state.json")
        self.backup = inside(self.directory, "state.json.bak")

    @contextmanager
    def lock(self, initialize: bool = False) -> Iterator[None]:
        if initialize:
            self.directory.mkdir(exist_ok=True)
        if not self.directory.is_dir():
            raise UltraCodeError("Registra el proyecto primero con ultracode init.")
        with locked(inside(self.directory, "operation.lock")):
            yield

    def _read(self, path: Path) -> tuple[State, bytes]:
        # Se revalida el destino cuando se abre, también para copias de recuperación.
        data = inside(self.directory, path.name).read_bytes()
        try:
            state = State.model_validate_json(data)
        except ValidationError:
            raise UltraCodeError(f"{path.name} está dañado o tiene un esquema incompatible.") from None
        if Path(state.project.path) != self.project:
            raise UltraCodeError("El estado pertenece a otra ruta de proyecto.")
        return state, data

    def read(self) -> State:
        if not self.path.is_file():
            raise UltraCodeError("No hay estado registrado. Usa ultracode init o recupera la copia existente.")
        return self._read(self.path)[0]

    def write(self, state: State, *, initialize: bool = False) -> None:
        payload = state.model_copy(update={"generation": state.generation + 1}).model_dump_json(indent=2)
        try:
            State.model_validate_json(payload)
        except ValidationError as error:
            message = error.errors(include_input=False, include_context=False)[0]["msg"]
            raise UltraCodeError(f"El plan o estado resulta inválido: {message}.") from None
        if initialize:
            if self.path.exists() or self.backup.exists():
                raise UltraCodeError("Ya existe un estado o su copia. No se reinicializará.")
        else:
            current, previous = self._read(self.path)
            if current.generation != state.generation:
                raise UltraCodeError("El estado cambió durante la operación.")
            atomic_write(inside(self.directory, self.backup.name), previous)
        atomic_write(inside(self.directory, self.path.name), (payload + "\n").encode())
        state.generation += 1

    def restore(self) -> str:
        if self.path.exists():
            try:
                self.read()
            except UltraCodeError:
                pass
            else:
                raise UltraCodeError("El estado actual es válido. No necesita restauración.")
        restored, _ = self._read(self.backup)
        preserved = ""
        if self.path.exists():
            preserved = f"state.damaged-{uuid4().hex}.json"
            atomic_write(inside(self.directory, preserved), inside(self.directory, self.path.name).read_bytes())
        atomic_write(self.path, (restored.model_dump_json(indent=2) + "\n").encode())
        return preserved


class GlobalPreferences:
    def __init__(self):
        configured = os.environ.get("ULTRACODE_CONFIG_DIR")
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config")
        self.directory = Path(configured).expanduser().resolve() if configured else (base / "UltraCode").resolve()
        self.path = inside(self.directory, "preferences.json")

    def read(self) -> Preferences:
        if not self.path.is_file():
            return Preferences()
        try:
            return Preferences.model_validate_json(self.path.read_bytes())
        except ValidationError:
            raise UltraCodeError("Las preferencias globales están dañadas.") from None

    def change(self, *, provider=None, model=None) -> Preferences:
        self.directory.mkdir(parents=True, exist_ok=True)
        with locked(inside(self.directory, "preferences.lock")):
            config = self.read()
            if model is not None:
                config.models[provider or config.provider] = model
            else:
                config.provider = provider
            payload = Preferences.model_validate(config.model_dump()).model_dump_json(indent=2)
            atomic_write(self.path, (payload + "\n").encode())
            return config


def git_checkpoint(root: Path) -> Checkpoint:
    binary = shutil.which("git.exe" if os.name == "nt" else "git")
    if not binary:
        return Checkpoint()

    def git(*args: str) -> str | None:
        try:
            result = subprocess.run(
                [binary, "--no-optional-locks", "-C", str(root), *args],
                capture_output=True, encoding="utf-8", errors="replace", timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    if git("rev-parse", "--show-toplevel") is None:
        return Checkpoint()
    status = git("status", "--porcelain=v1", "--untracked-files=normal", "--", ".", ":(exclude).ultracode")
    if status is None:
        return Checkpoint()
    lines = status.splitlines()
    return Checkpoint(
        source="git", head=git("rev-parse", "HEAD"), branch=git("symbolic-ref", "--short", "HEAD"),
        tracked_dirty=any(not line.startswith("??") for line in lines),
        untracked=any(line.startswith("??") for line in lines),
    )
