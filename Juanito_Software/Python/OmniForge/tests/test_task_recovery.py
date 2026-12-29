import pytest
from langchain_core.messages import AIMessage

from config import CONFIG
from core import llm
from core.agent_checkpoints import open_checkpoints
from core.task_queue import queue_for
from main import _build_agent_initial_state, _init_graph, work_queue


@pytest.fixture
def cola_local(monkeypatch, tmp_path):
    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            if messages[-1].content == "Acción externa":
                return AIMessage(content="", tool_calls=[
                    {"name": "write_file", "args": {"path": "efecto.txt", "content": "dato"}, "id": "efecto"}
                ])
            return AIMessage(content="Respuesta persistente")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    monkeypatch.setattr(CONFIG.memory, "enabled", False)
    monkeypatch.setattr(CONFIG.logging, "enabled", False)
    monkeypatch.setattr(CONFIG.evaluator, "enabled", False)
    monkeypatch.setattr(llm, "build_llm_list", lambda config: [Modelo()])
    return queue_for(CONFIG)


def _interrumpir(cola, task, *, before=None):
    job_id = cola.enqueue(task, solo=True, skill_policy="off")
    assert cola.claim().id == job_id
    with open_checkpoints(CONFIG) as saver:
        graph = _init_graph(True, None, None, checkpointer=saver)
        graph.invoke(_build_agent_initial_state(task),
                     config={"configurable": {"thread_id": job_id}},
                     interrupt_before=before, durability="sync")
    return job_id


def test_recupera_una_inferencia_pendiente_desde_el_checkpoint(cola_local):
    job_id = _interrumpir(cola_local, "Preparar resumen", before=["reason"])
    assert work_queue(cola_local, supervised=False) == 1
    assert cola_local.inspect(job_id)["state"] == "completed"
    assert "Respuesta persistente" in cola_local.inspect(job_id)["result"]


def test_reconcilia_resultado_final_sin_invocar_el_modelo(cola_local, monkeypatch):
    job_id = _interrumpir(cola_local, "Preparar resumen")

    def modelo_prohibido(config):
        raise AssertionError("El resultado final ya estaba persistido.")

    monkeypatch.setattr(llm, "build_llm_list", modelo_prohibido)
    assert work_queue(cola_local, supervised=False) == 1
    assert cola_local.inspect(job_id)["outcome"] == "unverified"
    assert "Respuesta persistente" in cola_local.inspect(job_id)["result"]


def test_reinicio_no_repite_una_accion_con_efecto_incierto(cola_local, tmp_path):
    job_id = _interrumpir(cola_local, "Acción externa", before=["tools"])
    (tmp_path / "efecto.txt").write_text("efecto anterior", encoding="utf-8")
    assert work_queue(cola_local, supervised=False) == 1
    assert cola_local.inspect(job_id)["state"] == "review"
    assert (tmp_path / "efecto.txt").read_text(encoding="utf-8") == "efecto anterior"


def test_reinicio_marca_para_revision_una_tarea_sin_checkpoint(cola_local):
    job_id = cola_local.enqueue("Flujo directo", solo=True)
    assert cola_local.claim().id == job_id
    assert work_queue(cola_local, supervised=False) == 1
    assert cola_local.inspect(job_id)["state"] == "review"


def test_el_segundo_trabajador_no_reconcilia_una_tarea_activa(cola_local):
    job_id = cola_local.enqueue("Tarea activa")
    with cola_local.worker():
        assert cola_local.claim().id == job_id
        with pytest.raises(ValueError, match="trabajador"):
            work_queue(cola_local)
        assert cola_local.inspect(job_id)["state"] == "running"


def test_reinicio_reconcilia_el_diario_del_flujo_con_el_id_de_la_cola(cola_local):
    from core.run_journal import journal_for
    from core.skill_engine import compile_request

    task = "Flujo: Crea un archivo llamado datos.txt; Lee el archivo datos.txt"
    job_id = cola_local.enqueue(task, solo=True)
    assert cola_local.claim().id == job_id
    journal = journal_for(CONFIG)
    assert journal.start(compile_request(task), "solo", run_id=job_id) == job_id
    journal.begin_step(job_id, 1)

    assert work_queue(cola_local, supervised=False) == 1
    assert cola_local.inspect(job_id)["state"] == "review"
    run = journal.inspect(job_id)
    assert run["state"] == "interrupted"
    assert [step["state"] for step in run["steps"]] == ["uncertain", "pending"]
