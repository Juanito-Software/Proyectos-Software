"""Bloqueo de proceso que el sistema operativo libera al cerrar el archivo."""

import os
from contextlib import contextmanager


class LockBusy(OSError):
    """Otro proceso mantiene el bloqueo."""


@contextmanager
def lock_file(path):
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LockBusy(str(path)) from exc
        yield
