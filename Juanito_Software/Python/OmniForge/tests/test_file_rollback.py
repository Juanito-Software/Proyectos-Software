import json

import pytest
from langchain_core.messages import AIMessage

from config import CONFIG


@pytest.fixture
def proyecto(tmp_path, monkeypatch):
    root = tmp_path / "proyecto"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "estado" / "memory.json"))
    monkeypatch.setattr(CONFIG.tools, "policy_path", None)
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(root))
    return root


def ejecutar_archivo(monkeypatch, tool, args, *, solo=True):
    from core import llm
    from main import _init_graph, run

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            if "You are the OmniForge Planner" in messages[0].content:
                return AIMessage(content='[{"agent":"coder","subtask":"Cambiar archivo"}]')
            if any(message.type == "tool" for message in messages):
                return AIMessage(content="Archivo cambiado.")
            return AIMessage(content="", tool_calls=[{"name": tool, "id": "cambio", "args": args}])

    monkeypatch.setattr(llm, "build_llm", lambda cfg: Modelo())
    monkeypatch.setattr(llm, "build_llm_list", lambda cfg: [Modelo()])
    graph = _init_graph(solo, None, None, "coder" if solo else "general")
    run("Cambia un archivo", solo=solo, graph=graph, memory=None, evaluator=None,
        logger=None, skill_policy="off", execution_id="prueba")


def aprobar(change_id):
    from core.file_rollback import restore
    from core.tool_policy import ApprovalRequired, store_for

    with pytest.raises(ApprovalRequired) as approval:
        restore(CONFIG, change_id)
    store_for(CONFIG).decide(approval.value.id, True)


def test_restaura_archivo_sobrescrito_por_solo_tras_aprobacion(proyecto, monkeypatch):
    from core.file_rollback import list_changes, preview, restore

    file = proyecto / "datos.txt"
    file.write_bytes(b"antes\r\n")
    ejecutar_archivo(monkeypatch, "write_file", {"path": file.name, "content": "después\n"})
    change, = list_changes(CONFIG, "prueba")
    assert change["path"] == str(file)
    assert change["state"] == "ready"
    details = preview(CONFIG, change["id"])
    assert details["action"] == "replace"
    assert "-después" in details["diff"] and "+antes" in details["diff"]
    aprobar(change["id"])
    assert file.read_text(encoding="utf-8") == "después\n"
    restore(CONFIG, change["id"])
    assert file.read_bytes() == b"antes\r\n"
    assert list_changes(CONFIG, "prueba")[0]["state"] == "restored"


def test_detecta_edicion_posterior_a_la_aprobacion_del_planificador(proyecto, monkeypatch):
    from core.file_rollback import list_changes, preview, restore

    file = proyecto / "datos.txt"
    file.write_text("original", encoding="utf-8")
    ejecutar_archivo(monkeypatch, "write_file", {"path": file.name, "content": "tarea"}, solo=False)
    change, = list_changes(CONFIG, "prueba")
    aprobar(change["id"])
    file.write_text("edición del usuario", encoding="utf-8")
    assert preview(CONFIG, change["id"])["conflict"]
    with pytest.raises(ValueError, match="Conflicto"):
        restore(CONFIG, change["id"])
    assert file.read_text(encoding="utf-8") == "edición del usuario"


def test_restaura_archivo_binario_eliminado(proyecto, monkeypatch):
    from core.file_rollback import list_changes, preview, restore

    file = proyecto / "datos.bin"
    file.write_bytes(b"\xff\x00")
    ejecutar_archivo(monkeypatch, "delete_file", {"path": file.name})
    assert not file.exists()
    change, = list_changes(CONFIG, "prueba")
    assert preview(CONFIG, change["id"])["action"] == "recreate"
    aprobar(change["id"])
    restore(CONFIG, change["id"])
    assert file.read_bytes() == b"\xff\x00"


def test_flujo_registra_creacion_y_respeta_politica_al_revertir(proyecto, monkeypatch):
    from core.file_rollback import list_changes, restore
    from core.tool_policy import PolicyBlocked
    from main import run

    run('flujo json: {"pasos":[{"tool":"file.create.content","args":{"name":"flujo.txt","content":"nuevo"}}]}',
        solo=False, graph=None, memory=None, evaluator=None, logger=None, execution_id="flujo")
    file = proyecto / "flujo.txt"
    assert file.read_text(encoding="utf-8") == "nuevo"
    change, = list_changes(CONFIG, "flujo")
    policy = proyecto.parent / "politica.json"
    policy.write_text(json.dumps({
        "default": "local",
        "profiles": {"local": {"roots": [str(proyecto)], "rules": {"file.delete": "deny"}}},
    }), encoding="utf-8")
    monkeypatch.setattr(CONFIG.tools, "policy_path", str(policy))
    with pytest.raises(PolicyBlocked):
        restore(CONFIG, change["id"])
    assert file.exists()
    monkeypatch.setattr(CONFIG.tools, "policy_path", None)
    aprobar(change["id"])
    restore(CONFIG, change["id"])
    assert not file.exists()
