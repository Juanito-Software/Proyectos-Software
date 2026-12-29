import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from config import CONFIG
from core.file_lock import LockBusy, lock_file
from core.task_queue import TaskQueue


_HIJO_BLOQUEADO = """
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from core.file_lock import lock_file

with lock_file(Path("hijo.lock")):
    Path("hijo-listo").touch()
    limite = time.monotonic() + 60
    while not Path("hijo-salir").exists() and time.monotonic() < limite:
        time.sleep(0.05)
"""


def _ejecutar_prueba(job, recover):
    from core.task_control import before_effect, check_cancelled

    base = Path(job.workspace)
    if job.task == "rápida":
        (base / "rapida.txt").write_text("una ejecución", encoding="utf-8")
        return "terminada", "done"
    if job.task == "bloqueada":
        before_effect()
        app = Path(__file__).resolve().parents[1]
        subprocess.Popen([sys.executable, "-c", _HIJO_BLOQUEADO, str(app)], cwd=base)
        time.sleep(60)
    else:
        (base / "lista.txt").touch()
        while True:
            check_cancelled()
            time.sleep(0.05)


def test_plazo_termina_el_arbol_y_la_cola_sigue(monkeypatch, tmp_path):
    from main import work_queue

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    queue = TaskQueue(tmp_path / "jobs.db")
    hung = queue.enqueue("bloqueada", priority=1, timeout_seconds=7)
    next_id = queue.enqueue("rápida", timeout_seconds=10)
    started = time.monotonic()
    try:
        assert work_queue(queue, execute=_ejecutar_prueba) == 2
        assert time.monotonic() - started < 20
        assert (tmp_path / "hijo-listo").is_file(), queue.inspect(hung)
        assert queue.inspect(hung)["state"] == "review"
        assert queue.inspect(hung)["outcome"] == "timeout"
        assert queue.inspect(next_id)["state"] == "completed"
        # El SO libera el bloqueo al terminar el descendiente.
        limite = time.monotonic() + 3
        while True:
            try:
                with lock_file(tmp_path / "hijo.lock"):
                    break
            except LockBusy as exc:
                if time.monotonic() >= limite:
                    raise AssertionError("El descendiente sigue activo después del plazo.") from exc
                time.sleep(0.05)
    finally:
        # Si hay una regresión, el descendiente puede salir sin quedar huérfano.
        (tmp_path / "hijo-salir").touch()


def test_cancelacion_activa_cooperativa_y_latido(monkeypatch, tmp_path):
    from main import work_queue

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    queue = TaskQueue(tmp_path / "jobs.db")
    job = queue.enqueue("esperando", timeout_seconds=20)
    observed = []

    def operator():
        deadline = time.monotonic() + 10
        while not (tmp_path / "lista.txt").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        observed.append(queue.worker_status())
        observed.append(queue.cancel(job))

    thread = threading.Thread(target=operator)
    thread.start()
    try:
        assert work_queue(queue, execute=_ejecutar_prueba) == 1
    finally:
        thread.join(timeout=12)
    assert observed[0]["job_id"] == job and observed[0]["child_pid"]
    assert observed[1] == "cancel_requested"
    row = queue.inspect(job)
    assert row["state"] == "cancelled"
    assert "cancel_requested" in {event["event"] for event in row["history"]}


def test_aviso_pendiente_se_recupera_sin_volver_a_ejecutar(tmp_path):
    from core.task_notices import _publish, deliver, list_notices
    from main import work_queue

    path = tmp_path / "jobs.db"
    queue = TaskQueue(path)
    job = queue.enqueue("trabajo ya ejecutado")
    assert queue.claim().id == job
    queue.finish(job, "completed", "único resultado", "done")
    assert list_notices(queue)[0]["state"] == "pending"
    location = tmp_path / "avisos"
    location.touch()
    assert deliver(queue) == 0
    assert queue.inspect(job)["state"] == "completed"
    assert list_notices(queue)[0]["error"]
    location.unlink()
    location.mkdir()
    with queue._connect() as db:
        payload = db.execute("SELECT payload FROM task_notices WHERE job_id=?", (job,)).fetchone()[0]
    saved = location / f"{job}.json"
    _publish(saved, (payload + "\n").encode())
    written_at = saved.stat().st_mtime_ns

    reopened = TaskQueue(path)
    assert work_queue(reopened, execute=lambda *args: (_ for _ in ()).throw(AssertionError())) == 0
    notice = list_notices(reopened)[0]
    assert notice["state"] == "delivered", notice
    assert saved.stat().st_mtime_ns == written_at
    persisted = json.loads(saved.read_text(encoding="utf-8"))
    assert persisted["job_id"] == job and persisted["result"] == "único resultado"
    assert deliver(reopened) == 0
    assert len(list(location.glob("*.json"))) == 1


def test_calendario_conserva_hora_local_tras_cambio_horario(tmp_path):
    from core.scheduler import Scheduler

    def utc(day, hour):
        return datetime(2026, 3, day, hour, tzinfo=timezone.utc)

    queue = TaskQueue(tmp_path / "jobs.db")
    scheduler = Scheduler(queue)
    schedule = scheduler.create("informe", None, local_time="09:00", zone="Europe/Madrid",
                                now=utc(28, 0), timeout_seconds=4)
    first, = scheduler.tick(utc(28, 8))
    assert queue.claim().id == first
    queue.finish(first, "completed", "correcto", "done")
    assert scheduler.tick(utc(29, 6)) == []
    second, = scheduler.tick(utc(29, 7))
    assert queue.inspect(second)["timeout_seconds"] == 4
    assert scheduler.inspect(schedule)["zone"] == "Europe/Madrid"
