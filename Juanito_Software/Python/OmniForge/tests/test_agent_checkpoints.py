import re

from langchain_core.messages import AIMessage

from config import CONFIG
from core import llm
from main import _init_graph, run


class ModeloLocal:
    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages):
        return AIMessage(content="Respuesta de prueba")


def test_solo_conserva_el_estado_y_aisla_dos_tareas(monkeypatch, tmp_path, capsys):
    from core.agent_checkpoints import open_checkpoints

    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    monkeypatch.setattr(llm, "build_llm_list", lambda config: [ModeloLocal()])
    with open_checkpoints(CONFIG) as saver:
        graph = _init_graph(True, None, None, checkpointer=saver)
        for task in ("Primera tarea", "Segunda tarea"):
            assert "Respuesta de prueba" in run(
                task, solo=True, graph=graph, memory=None, evaluator=None,
                logger=None, skill_policy="off",
            )

    ids = re.findall(r"\[Checkpoint\] ([0-9a-f]{32})", capsys.readouterr().out)
    assert len(set(ids)) == 2
    with open_checkpoints(CONFIG) as saver:
        graph = _init_graph(True, None, None, checkpointer=saver)
        for thread_id, task in zip(ids, ("Primera tarea", "Segunda tarea")):
            config = {"configurable": {"thread_id": thread_id}}
            state = graph.get_state(config)
            assert state.next == ()
            assert state.values["task"] == task
            assert state.values["status"] == "unverified"
            assert state.values["messages"][0].content == task
            assert len(list(graph.get_state_history(config))) > 2


def test_planificador_conserva_su_plan_y_el_estado_del_agente(monkeypatch, tmp_path, capsys):
    from core.agent_checkpoints import open_checkpoints

    class ModeloPlanificador(ModeloLocal):
        def invoke(self, messages):
            return AIMessage(content='[{"agent":"coder","subtask":"Preparar informe"}]')

    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    monkeypatch.setattr(llm, "build_llm", lambda config: ModeloPlanificador())
    monkeypatch.setattr(llm, "build_llm_list", lambda config: [ModeloLocal()])
    with open_checkpoints(CONFIG) as saver:
        graph = _init_graph(False, None, None, checkpointer=saver)
        run("Prepara el informe", solo=False, graph=graph, memory=None,
            evaluator=None, logger=None, skill_policy="off")

    thread_id, = re.findall(r"\[Checkpoint\] ([0-9a-f]{32})", capsys.readouterr().out)
    with open_checkpoints(CONFIG) as saver:
        graph = _init_graph(False, None, None, checkpointer=saver)
        config = {"configurable": {"thread_id": thread_id}}
        state = graph.get_state(config)
        assert state.values["plan"] == [{"agent": "coder", "subtask": "Preparar informe"}]
        assert state.values["plan_step"] == 1
        checkpoints = list(saver.list(None))
        assert any(
            item.config["configurable"]["thread_id"] == thread_id
            and item.config["configurable"]["checkpoint_ns"]
            and item.checkpoint["channel_values"].get("task") == "Preparar informe"
            and item.checkpoint["channel_values"].get("status") == "unverified"
            for item in checkpoints
        )
