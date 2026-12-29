import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from config import CONFIG


def test_cola_conserva_orden_estados_y_resultados_al_reabrir(tmp_path):
    from core.task_queue import TaskQueue

    path = tmp_path / "jobs.db"
    first = TaskQueue(path)
    a = first.enqueue("Primera tarea", solo=True, skill_policy="off")
    b = first.enqueue("Segunda tarea")
    c = first.enqueue("Tercera tarea")
    assert first.cancel(b) == "cancelled"

    queue = TaskQueue(path)
    job = queue.claim()
    assert (job.id, job.task, job.solo, job.skill_policy) == (a, "Primera tarea", True, "off")
    assert queue.inspect(a)["state"] == "running"
    queue.finish(a, "completed", "Resultado", "unverified")
    assert queue.claim().id == c
    queue.finish(c, "failed", "Error de prueba", "error")
    assert queue.claim() is None

    reopened = TaskQueue(path)
    assert [row["state"] for row in reopened.recent()] == ["failed", "cancelled", "completed"]
    assert reopened.inspect(a)["result"] == "Resultado"
    assert reopened.inspect(a)["outcome"] == "unverified"
    with pytest.raises(ValueError):
        reopened.cancel(a)


def test_dos_conexiones_no_reclaman_la_misma_tarea(tmp_path):
    from core.task_queue import TaskQueue

    path = tmp_path / "jobs.db"
    job_id = TaskQueue(path).enqueue("Tarea única")
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = list(pool.map(lambda _: TaskQueue(path).claim(), range(2)))
    assert [job.id for job in jobs if job] == [job_id]


def test_trabajador_usa_el_id_de_la_cola_en_el_checkpoint(monkeypatch, tmp_path):
    from langchain_core.messages import AIMessage

    from core import llm
    from core.agent_checkpoints import checkpoint_path
    from core.task_queue import queue_for
    from main import work_queue

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            return AIMessage(content="Respuesta de la cola")

    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    monkeypatch.setattr(CONFIG.memory, "enabled", False)
    monkeypatch.setattr(CONFIG.logging, "enabled", False)
    monkeypatch.setattr(CONFIG.evaluator, "enabled", False)
    monkeypatch.setattr(llm, "build_llm_list", lambda config: [Modelo()])
    queue = queue_for(CONFIG)
    job_id = queue.enqueue("Prepara un informe", solo=True, skill_policy="off")
    assert work_queue(queue, supervised=False) == 1
    row = queue.inspect(job_id)
    assert row["state"] == "completed"
    assert row["outcome"] == "unverified"
    assert "Respuesta de la cola" in row["result"]
    with sqlite3.connect(checkpoint_path(CONFIG)) as db:
        assert db.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall() == [(job_id,)]
