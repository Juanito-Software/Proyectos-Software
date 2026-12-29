"""Control cooperativo compartido por los nodos de un proceso de tarea."""

_stop = None
_mark = None


class TaskStopped(RuntimeError):
    """El supervisor detuvo la tarea."""


def configure(stop, mark):
    global _stop, _mark
    _stop, _mark = stop, mark


def check_cancelled():
    if _stop is not None and _stop.is_set():
        raise TaskStopped("La tarea recibió una solicitud de parada.")


def before_effect():
    check_cancelled()
    if _mark is not None and not _mark():
        raise TaskStopped("La tarea ya no autoriza nuevas operaciones.")
