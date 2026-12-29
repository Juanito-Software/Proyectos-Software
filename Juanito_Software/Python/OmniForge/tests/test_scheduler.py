from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from core.task_queue import TaskQueue


def _at(second):
    return datetime.fromtimestamp(second, timezone.utc)


def test_programacion_unica_persiste_y_respeta_prioridad(tmp_path):
    from core.scheduler import Scheduler

    path = tmp_path / "jobs.db"
    queue = TaskQueue(path)
    normal = queue.enqueue("Tarea normal")
    schedule = Scheduler(queue).create("Tarea programada", _at(100), priority=5, solo=True)

    scheduler = Scheduler(TaskQueue(path))
    assert scheduler.tick(_at(99)) == []
    job_id, = scheduler.tick(_at(100))
    assert scheduler.tick(_at(101)) == []
    assert scheduler.inspect(schedule)["state"] == "completed"
    assert scheduler.inspect(schedule)["occurrences"] == [{"due_at": 100, "job_id": job_id}]
    job = queue.claim()
    assert job.id == job_id and job.solo
    assert queue.claim().id == normal


def test_recurrencia_coalesce_retrasos_y_evitar_solapamientos(tmp_path):
    from core.scheduler import Scheduler

    queue = TaskQueue(tmp_path / "jobs.db")
    scheduler = Scheduler(queue)
    schedule = scheduler.create("Recurrente", _at(100), interval=10)
    first, = scheduler.tick(_at(128))
    assert scheduler.inspect(schedule)["occurrences"][0]["due_at"] == 120
    assert scheduler.tick(_at(130)) == []
    assert scheduler.inspect(schedule)["next_due"] == 140
    assert queue.claim().id == first
    queue.finish(first, "completed", "Resultado", "done")
    second, = scheduler.tick(_at(141))
    assert second != first
    assert scheduler.inspect(schedule)["next_due"] == 150


def test_programaciones_se_pausan_reanudan_y_cancelan(tmp_path):
    from core.scheduler import Scheduler

    scheduler = Scheduler(TaskQueue(tmp_path / "jobs.db"))
    schedule = scheduler.create("Recurrente", _at(100), interval=30)
    scheduler.change(schedule, "paused")
    assert scheduler.tick(_at(150)) == []
    scheduler.change(schedule, "active")
    assert len(scheduler.tick(_at(150))) == 1
    scheduler.change(schedule, "cancelled")
    assert scheduler.tick(_at(200)) == []
    assert scheduler.inspect(schedule)["state"] == "cancelled"


def test_dos_tics_concurrentes_no_duplican_la_ocurrencia(tmp_path):
    from core.scheduler import Scheduler

    path = tmp_path / "jobs.db"
    scheduler = Scheduler(TaskQueue(path))
    schedule = scheduler.create("Una vez", _at(100))

    def tick(_):
        return Scheduler(TaskQueue(path)).tick(_at(100))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(tick, range(2)))
    assert sum(map(len, results)) == 1
    assert len(scheduler.inspect(schedule)["occurrences"]) == 1


def test_programacion_cli_ejecuta_el_flujo_desde_el_directorio_original(tmp_path, monkeypatch, capsys):
    from config import CONFIG
    from core import llm
    from core.scheduler import Scheduler
    from core.task_queue import queue_for
    from main import _scheduler_command, work_queue

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

    origin = tmp_path / "origen"
    worker = tmp_path / "trabajador"
    origin.mkdir()
    worker.mkdir()
    monkeypatch.chdir(origin)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "datos" / "memory.json"))
    monkeypatch.setattr(CONFIG.memory, "enabled", False)
    monkeypatch.setattr(CONFIG.evaluator, "enabled", False)
    monkeypatch.setattr(CONFIG.logging, "enabled", False)
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(tmp_path))
    monkeypatch.setattr(llm, "build_llm_list", lambda config: [Modelo()])
    _scheduler_command(["--programar", "Flujo: Crea un archivo llamado datos.txt; Lee el archivo datos.txt",
                        "--en", "1970-01-01T00:01:40Z", "--solo"])
    schedule_id = capsys.readouterr().out.strip()

    monkeypatch.chdir(worker)
    _scheduler_command(["--tick-scheduler"])
    queue = queue_for(CONFIG)
    job_id = Scheduler(queue).inspect(schedule_id)["occurrences"][0]["job_id"]
    assert work_queue(queue, supervised=False) == 1
    assert queue.inspect(job_id)["state"] == "completed"
    assert (origin / "datos.txt").is_file()
    assert not (worker / "datos.txt").exists()
