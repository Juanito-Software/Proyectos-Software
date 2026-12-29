"""Supervisa un proceso por tarea sin bloquear indefinidamente la cola."""

import multiprocessing
import os
import signal
import threading
import time

from core.task_control import configure
from core.task_process_tree import ProcessTree
from core.task_queue import TaskQueue

_POLL = 0.15
_GRACE = 1.0


def _child(connection, config, queue_path, job, recover, execute):
    if os.name != "nt":
        os.setsid()
    with connection:
        try:
            if connection.recv() != "start":
                return
        except EOFError:
            return

        from config import CONFIG
        vars(CONFIG).update(vars(config))
        queue = TaskQueue(queue_path)
        stop = threading.Event()
        configure(stop, lambda: queue.mark_effect(job.id))

        def watch():
            try:
                if connection.recv() == "stop":
                    stop.set()
                # Mantener vigilada la conexión durante el plazo de gracia.
                connection.recv()
            except (OSError, EOFError):
                if os.name != "nt":
                    os.killpg(os.getpid(), signal.SIGKILL)

        threading.Thread(target=watch, daemon=True).start()
        try:
            result = execute(job, recover)
        except Exception as exc:
            result = (f"Error: {type(exc).__name__}: {exc}", "review")
        connection.send(result)


def _stopped(queue, job, reason):
    uncertain = bool(queue.control(job.id)["effects_started"])
    if reason == "timeout":
        text, state = "La tarea superó el plazo total.", "failed"
    else:
        text, state = "La tarea se canceló.", "cancelled"
    if uncertain:
        text += " Comprueba los efectos antes de repetirla."
        state = "review"
    return state, text, reason


def _reason(control, deadline):
    if control["cancel_requested_at"] is not None:
        return "cancelled"
    return "timeout" if time.monotonic() >= deadline else None


def supervise(queue, job, config, execute, *, recover=False):
    control = queue.ensure_deadline(job.id)
    deadline = time.monotonic() + (control["deadline_at"] - time.time())
    reason = _reason(control, deadline)
    if reason:
        return _stopped(queue, job, reason)

    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    with parent, child:
        process = ctx.Process(target=_child, args=(child, config, queue.path, job, recover, execute))
        try:
            process.start()
        except Exception as exc:
            process.close()
            return "failed", f"No se pudo iniciar el proceso de la tarea: {exc}", "error"
        child.close()
        tree = None
        try:
            # El hijo espera autorización de arranque hasta quedar dentro del árbol.
            tree = ProcessTree(process)
            queue.heartbeat("running", job.id, process.pid)
            reason = _reason(queue.control(job.id), deadline)
            if reason:
                return _stopped(queue, job, reason)
            parent.send("start")
            next_beat = time.monotonic() + 1
            while True:
                reason = _reason(queue.control(job.id), deadline)
                if reason:
                    queue.heartbeat("stopping", job.id, process.pid)
                    if process.is_alive():
                        try:
                            parent.send("stop")
                        except OSError:
                            pass
                        process.join(_GRACE)
                    break
                if parent.poll(_POLL):
                    try:
                        response, outcome = parent.recv()
                    except EOFError:
                        return "review", "El proceso terminó sin comunicar el resultado.", "review"
                    state = {"error": "failed", "review": "review"}.get(outcome, "completed")
                    return state, response, outcome
                if time.monotonic() >= next_beat:
                    queue.heartbeat("running", job.id, process.pid)
                    next_beat = time.monotonic() + 1
        except OSError as exc:
            return "review", f"Error supervisando el proceso de la tarea: {exc}", "review"
        finally:
            if tree is not None:
                tree.close()
            elif process.is_alive():
                process.kill()
            process.join(5)
            if process.is_alive():
                raise RuntimeError("No se pudo detener el proceso de la tarea.")
            process.close()
    return _stopped(queue, job, reason)
