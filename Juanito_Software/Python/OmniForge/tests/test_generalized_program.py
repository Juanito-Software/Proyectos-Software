import json

from langchain_core.messages import AIMessage

from config import CONFIG
from core import llm
from core.graph import build_graph
from core.procedures import run_with_skills, store_for
from main import run


class Modelo:
    def __init__(self, path, text):
        self.path = path
        self.text = text

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, messages):
        if messages[-1].type != "tool":
            name, args = "write_file", {"path": self.path, "content": self.text}
        elif messages[-1].name == "write_file":
            name, args = "read_file", {"path": self.path}
        else:
            return AIMessage(content="Archivo escrito y leído.")
        return AIMessage(content="", tool_calls=[{"id": name, "name": name, "args": args}])


def observar(monkeypatch, path, text, modelo=Modelo):
    from core import procedures

    monkeypatch.setattr(procedures, "_embedding", lambda *args: None)
    monkeypatch.setattr(llm, "build_llm_list", lambda config: [modelo(path, text)])
    return run("Genera y verifica el entregable local.", solo=True, graph=build_graph(CONFIG, "coder"),
               memory=None, evaluator=None, logger=None)


def test_dos_trazas_verificables_crean_un_programa_sin_literal_y_permiten_reuso(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory" / "memory.json"))
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(tmp_path))

    observar(monkeypatch, "ejemplo.txt", "texto original")
    store = store_for(CONFIG)
    program, = [row for row in store.list_current() if json.loads(row["recipe"]).get("schema") == 3]
    key = program["skill"]
    assert program["state"] == "candidate"
    assert "ejemplo.txt" not in program["recipe"] and "texto original" not in program["recipe"]
    store.confirm_trace(key)
    observar(monkeypatch, "otro.txt", "otro valor")
    store.confirm_trace(key)
    assert store.get(key, "trace")["state"] == "active"

    def modelo_prohibido():
        raise AssertionError("El programa verificado es determinista.")

    request = "flujo aprendido: " + json.dumps(
        {"id": key, "parametros": {"p1": "salida.txt", "p2": "contenido nuevo"}},
    )
    state = run_with_skills(request, "solo", modelo_prohibido, CONFIG, [])
    assert state["status"] == "done"
    assert (tmp_path / "salida.txt").read_text(encoding="utf-8") == "contenido nuevo"


def test_sobrescritura_observada_no_se_generaliza_como_creacion(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory" / "memory.json"))
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(tmp_path))
    (tmp_path / "existente.txt").write_text("anterior", encoding="utf-8")
    observar(monkeypatch, "existente.txt", "nuevo")
    assert all(json.loads(row["recipe"]).get("schema") == 2 for row in store_for(CONFIG).list_current())


def test_programa_observado_generaliza_el_contenido_leido_como_resultado(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory" / "memory.json"))
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(tmp_path))

    class ModeloCopia(Modelo):
        def invoke(self, messages):
            last = messages[-1]
            if last.type != "tool":
                name, args = "read_file", {"path": self.path}
            elif last.name == "read_file":
                name, args = "write_file", {"path": self.text, "content": last.content}
            else:
                return AIMessage(content="Copia realizada.")
            return AIMessage(content="", tool_calls=[{"id": name, "name": name, "args": args}])

    (tmp_path / "entrada.txt").write_text("contenido de origen", encoding="utf-8")
    observar(monkeypatch, "entrada.txt", "copia.txt", ModeloCopia)
    store = store_for(CONFIG)
    program, = [json.loads(row["recipe"]) for row in store.list_current()
                if json.loads(row["recipe"]).get("schema") == 4]
    assert program["steps"][1]["arguments"]["content"] == {"result": {"step": 1, "field": "content"}}
    assert "contenido de origen" not in json.dumps(program)
    assert len(program["parameters"]) == 2
