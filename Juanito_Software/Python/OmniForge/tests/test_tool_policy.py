import json

import pytest
from langchain_core.messages import AIMessage

from config import CONFIG
from core.procedures import run_with_skills


@pytest.fixture
def politica(tmp_path, monkeypatch):
    root = tmp_path / "proyecto"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "estado" / "memory.json"))
    path = tmp_path / "politica.json"
    path.write_text(json.dumps({
        "default": "local",
        "profiles": {"local": {"roots": [str(root)], "rules": {"file.write": "approval"}}},
    }), encoding="utf-8")
    monkeypatch.setattr(CONFIG.tools, "policy_path", str(path), raising=False)
    return root


def test_aprobacion_vence_es_de_un_uso_y_liga_argumentos(politica):
    from core.tool_policy import ApprovalRequired, authorize, store_for

    args = {"path": "salida.txt", "content": "original"}
    with pytest.raises(ApprovalRequired) as pending:
        authorize(CONFIG, "write_file", args, "grafo", now=1000)
    store = store_for(CONFIG)
    store.decide(pending.value.id, True, now=1001)
    with pytest.raises(ApprovalRequired) as changed:
        authorize(CONFIG, "write_file", {**args, "content": "distinto"}, "grafo", now=1002)
    assert changed.value.id != pending.value.id
    authorize(CONFIG, "write_file", args, "grafo", now=1003)
    with pytest.raises(ApprovalRequired) as repeated:
        authorize(CONFIG, "write_file", args, "grafo", now=1004)
    assert repeated.value.id != pending.value.id
    with pytest.raises(ValueError):
        store.decide(repeated.value.id, True, now=1500)


@pytest.mark.parametrize("solo", [True, False])
def test_grafo_solo_y_planificador_bloquean_la_misma_escritura(politica, monkeypatch, solo):
    from core import llm, procedures
    from main import _init_graph, run

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            if "You are the OmniForge Planner" in messages[0].content:
                return AIMessage(content='[{"agent":"coder","subtask":"Escribir el archivo"}]')
            return AIMessage(content="", tool_calls=[{
                "name": "write_file", "id": "escritura",
                "args": {"path": "salida.txt", "content": "hola"},
            }])

    monkeypatch.setattr(llm, "build_llm", lambda cfg: Modelo())
    monkeypatch.setattr(llm, "build_llm_list", lambda cfg: [Modelo()])
    monkeypatch.setattr(procedures, "_embedding", lambda *args: None)
    graph = _init_graph(solo, None, None, "coder" if solo else "general")
    response = run("Escribe el archivo", solo=solo, graph=graph, memory=None,
                   evaluator=None, logger=None, skill_policy="off")
    assert "aprobación" in response.lower()
    assert not (politica / "salida.txt").exists()


@pytest.mark.parametrize("structured", [True, False])
def test_flujos_consultan_politica_antes_de_escribir(politica, structured):
    from core.tool_policy import store_for

    task = ("Flujo: Crea un archivo llamado datos.txt; Lee el archivo datos.txt"
            if not structured else 'flujo json: {"pasos":[{"tool":"file.create","args":{"name":"datos.txt"}}]}')

    def forbidden():
        pytest.fail("No debe usarse el modelo")

    state = run_with_skills(task, "solo", forbidden, CONFIG, [])
    assert state["status"] == "error" and "aprobación" in state["messages"][-1].content
    assert not (politica / "datos.txt").exists()
    request, = store_for(CONFIG).recent()
    store_for(CONFIG).decide(request["id"], True)
    state = run_with_skills(task, "planner", forbidden, CONFIG, [])
    assert state["status"] == "done"
    assert (politica / "datos.txt").read_bytes() == b""


def test_politica_deniega_salida_de_raiz_red_y_plugin_opaco(politica, monkeypatch):
    from core import procedures, search_skills
    from core.tool_policy import PolicyBlocked, authorize

    for action, args in (
        ("read_file", {"path": "../fuera.txt"}),
        ("browser.search.google", {"term": "consulta"}),
        ("fetch_url", {"url": "https://example.test/"}),
        ("run_command", {"command": "echo prueba"}),
        ("click", {"x": 1, "y": 2}),
        ("plugin_desconocido", {}),
    ):
        with pytest.raises(PolicyBlocked):
            authorize(CONFIG, action, args, "prueba")
    task = "Busca en Google documentación local"
    intent = search_skills.parse_search(task)
    store = procedures.store_for(CONFIG)
    store.observe(intent.key, "Búsqueda", {intent.goal: search_skills.recipe("browser_press_key", False)}, "solo")
    store.complete([store.get(intent.key, intent.goal)], "solo", True)
    monkeypatch.setattr(procedures, "replay", lambda *args: pytest.fail("No debe despacharse la búsqueda"))
    with pytest.raises(PolicyBlocked):
        run_with_skills(task, "planner", lambda: pytest.fail("No debe usarse Qwen"), CONFIG, [])
    assert store.get(intent.key, intent.goal)["state"] == "active"


def test_flujo_lineal_solicita_permisos_estaticos_antes_del_primer_efecto(politica):
    from core.tool_policy import store_for

    task = "Flujo: Crea un archivo llamado a.txt; Crea un archivo llamado b.txt"
    store = store_for(CONFIG)
    for name in ("a.txt", "b.txt"):
        state = run_with_skills(task, "solo", lambda: pytest.fail("No debe usarse Qwen"), CONFIG, [])
        assert state["status"] == "error"
        request = store.recent()[0]
        assert store.inspect(request["id"])["args"] == {"name": name}
        assert not list(politica.iterdir())
        store.decide(request["id"], True)
    state = run_with_skills(task, "planner", lambda: pytest.fail("No debe usarse Qwen"), CONFIG, [])
    assert state["status"] == "done"
    assert {path.name for path in politica.iterdir()} == {"a.txt", "b.txt"}


def test_proyecto_mas_especifico_y_herramientas_de_red_sin_alias_opacos(politica, monkeypatch):
    from core.tool_policy import PolicyBlocked, authorize

    nested = politica / "subproyecto"
    nested.mkdir()
    path = politica.parent / "politica.json"
    path.write_text(json.dumps({
        "default": "local",
        "projects": {str(politica): "local", str(nested): "lectura"},
        "profiles": {
            "local": {"network": "deny"},
            "lectura": {"network": "allow", "terminal": "approval", "rules": {"file.write": "deny"}},
        },
    }), encoding="utf-8")
    monkeypatch.chdir(nested)
    authorize(CONFIG, "fetch_url", {"url":"https://example.test/"}, "grafo")
    for name, args in (
        ("fetch_url", {"url":"file:///privado.txt"}),
        ("browser_plugin_opaco", {}),
        ("run_command", {"command":"echo prueba"}),
        ("write_file", {"path":"local.txt", "content":"dato"}),
        ("file.create", {"name":"local.txt"}),
        ("read_file", {"path":"../fuera.txt"}),
    ):
        with pytest.raises(PolicyBlocked):
            authorize(CONFIG, name, args, "grafo")
    path.write_text(json.dumps({
        "default": "host",
        "profiles": {"host": {"roots": [], "network": "allow", "terminal": "approval",
                              "rules": {"file.write": "deny"}}},
    }), encoding="utf-8")
    with pytest.raises(PolicyBlocked, match="aislamiento"):
        authorize(CONFIG, "run_command", {"command": "echo prueba"}, "grafo")
