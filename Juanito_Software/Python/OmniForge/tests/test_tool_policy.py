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


@pytest.mark.parametrize("solo", [True, False])
def test_grafo_usa_archivos_permitidos_y_ubica_la_carpeta_del_proyecto(tmp_path, monkeypatch, solo):
    from dataclasses import replace

    from core import llm
    from core.projects import resolve_project
    from main import _init_graph, run

    workspace = tmp_path / "Proyectos"
    workspace.mkdir()
    manifest = tmp_path / "projects.json"
    manifest.write_text(json.dumps({"projects": {"Proyectos": {}}}), encoding="utf-8")
    base = replace(CONFIG, memory=replace(CONFIG.memory, path=str(tmp_path / "estado" / "memory.json")))
    project = resolve_project(base, workspace, manifest)
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(CONFIG, "project", project.project)
    monkeypatch.setattr(CONFIG, "memory", project.memory)
    monkeypatch.setattr(CONFIG.tools, "policy_path", None)

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            self.names = {tool.name for tool in tools}
            return self

        def invoke(self, messages):
            prompt = messages[0].content
            assert str(workspace) in prompt
            if "You are the OmniForge Planner" in prompt:
                return AIMessage(content='[{"agent":"coder","subtask":"Escribir hola mundo en Proyectos"}]')
            assert "write_file" in self.names
            assert self.names.isdisjoint({"run_command", "run_code"})
            if messages[-1].type == "tool":
                return AIMessage(content="Archivo escrito.")
            return AIMessage(content="", tool_calls=[{
                "name": "write_file", "id": "escritura",
                "args": {"path": "hola.txt", "content": "hola mundo"},
            }])

    monkeypatch.setattr(llm, "build_llm", lambda cfg: Modelo())
    monkeypatch.setattr(llm, "build_llm_list", lambda cfg: [Modelo()])
    graph = _init_graph(solo, None, None, "coder" if solo else "general")
    response = run("crea dentro de la carpeta proyectos un txt que diga hola mundo",
                   solo=solo, graph=graph, memory=None, evaluator=None, logger=None, skill_policy="off")
    assert (workspace / "hola.txt").is_file(), response
    assert (workspace / "hola.txt").read_text(encoding="utf-8") == "hola mundo"
    assert not (workspace / "proyectos").exists()


@pytest.mark.parametrize("solo", [True, False])
def test_grafo_rectifica_ruta_fuera_de_alcance_antes_de_pedir_aprobacion(politica, monkeypatch, solo):
    from core import llm
    from core.projects import resolve_project
    from core.tool_policy import store_for
    from main import _init_graph, run

    manifest = politica.parent / "projects.json"
    manifest.write_text(json.dumps({"projects": {str(politica): {}}}), encoding="utf-8")
    project = resolve_project(CONFIG, politica, manifest)
    monkeypatch.setattr(CONFIG, "project", project.project)
    monkeypatch.setattr(CONFIG, "memory", project.memory)
    outside = politica.parent / "fuera.txt"

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            if "You are the OmniForge Planner" in messages[0].content:
                return AIMessage(content='[{"agent":"coder","subtask":"Escribir el TXT en el proyecto"}]')
            last = messages[-1]
            if last.type == "tool" and not last.content.startswith("ERROR:"):
                return AIMessage(content="Archivo escrito.")
            if last.type == "tool":
                assert "fuera de las raíces autorizadas" in last.content
                assert "ruta relativa" in last.content
            return AIMessage(content="", tool_calls=[{
                "name": "write_file",
                "id": "corregida" if last.type == "tool" else "exterior",
                "args": {"path": "hola_mundo2.txt" if last.type == "tool" else str(outside),
                         "content": "hola mundo2"},
            }])

    monkeypatch.setattr(llm, "build_llm", lambda cfg: Modelo())
    monkeypatch.setattr(llm, "build_llm_list", lambda cfg: [Modelo()])
    graph = _init_graph(solo, None, None, "coder" if solo else "general")

    def execute():
        return run("crea dentro de la carpeta proyectos un txt que diga hola mundo2",
                   solo=solo, graph=graph, memory=None, evaluator=None, logger=None, skill_policy="off")

    response = execute()
    assert "aprobación" in response, response
    assert not outside.exists() and not (politica / "hola_mundo2.txt").exists()
    ledger = store_for(CONFIG)
    pending, = ledger.recent()
    assert ledger.inspect(pending["id"])["args"] == {"path": "hola_mundo2.txt", "content": "hola mundo2"}
    ledger.decide(pending["id"], True)
    execute()
    assert ledger.inspect(pending["id"])["state"] == "consumed"
    assert (politica / "hola_mundo2.txt").read_text(encoding="utf-8") == "hola mundo2"
    assert not outside.exists()


def test_cli_limita_las_rutas_a_la_carpeta_actual_fuera_de_la_instalacion(politica, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from core.projects import resolve_project
    from core.tool_policy import PathOutsideScope, _decision, _profile

    subfolder = politica / "subcarpeta"
    subfolder.mkdir()
    install = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(CONFIG.tools, "restrict_outside_installation", True, raising=False)
    monkeypatch.setattr(CONFIG.tools, "policy_path", None)
    assert _profile(CONFIG, install) is None

    manifest = politica.parent / "projects.json"
    manifest.write_text(json.dumps({"projects": {str(politica): {}}}), encoding="utf-8")
    registered = resolve_project(CONFIG, subfolder, manifest)
    explicit = politica.parent / "politica-explicita.json"
    explicit.write_text(json.dumps({
        "default": "local", "profiles": {"local": {"roots": ["."]}}, "projects": {str(politica): "local"},
    }), encoding="utf-8")
    registered_explicit = replace(registered, tools=replace(registered.tools, policy_path=str(explicit)))
    for config in (replace(CONFIG, project=None), registered, registered_explicit):
        profile = _profile(config, subfolder)
        assert _decision(profile, "read_file", {"path": "local.txt"}, subfolder)[0] == "allow"
        with pytest.raises(PathOutsideScope):
            _decision(profile, "read_file", {"path": "../fuera.txt"}, subfolder)


@pytest.mark.parametrize("solo", [True, False])
def test_sesion_aprueba_y_continua_la_llamada_sin_repetir_la_tarea(politica, monkeypatch, capsys, solo):
    from core import llm
    from core.tool_policy import store_for
    import main

    requests = []

    class Modelo:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            if "You are the OmniForge Planner" in messages[0].content:
                return AIMessage(content='[{"agent":"coder","subtask":"Escribir el archivo"}]')
            if messages[-1].type == "tool":
                return AIMessage(content="Archivo escrito.")
            requests.append(1)
            return AIMessage(content="", tool_calls=[{
                "name": "write_file", "id": "escritura",
                "args": {"path": "prueba.txt", "content": "hola mundo3"},
            }])

    monkeypatch.setattr(llm, "build_llm", lambda cfg: Modelo())
    monkeypatch.setattr(llm, "build_llm_list", lambda cfg: [Modelo()])
    for initializer in ("_init_memory", "_init_logger", "_init_evaluator"):
        monkeypatch.setattr(main, initializer, lambda: None)
    tasks = iter(("Crea prueba.txt con hola mundo3", "exit"))
    target = politica / "prueba.txt"

    def input_for_session(prompt):
        if prompt == "Tarea > ":
            return next(tasks)
        assert "[s/N]" in prompt
        assert not target.exists()
        return "s"

    monkeypatch.setattr("builtins.input", input_for_session)
    main.interactive(solo=solo, skill_policy="off")
    assert target.read_text(encoding="utf-8") == "hola mundo3"
    assert len(requests) == 1
    row, = store_for(CONFIG).recent()
    assert row["state"] == "consumed"
    output = capsys.readouterr().out
    assert "write_file" in output and "prueba.txt" in output and "hola mundo3" in output


@pytest.mark.parametrize(("answer", "state"), [("sí", "consumed"), ("n", "denied")])
def test_sesion_aprueba_o_rechaza_un_flujo_sin_duplicar_efectos(politica, monkeypatch, answer, state):
    from core.tool_policy import store_for
    import main

    for initializer in ("_init_memory", "_init_logger", "_init_evaluator", "_init_graph"):
        monkeypatch.setattr(main, initializer, lambda *args, **kwargs: None)
    tasks = iter(("Flujo: Crea un archivo llamado datos.txt; Lee el archivo datos.txt", "exit"))
    target = politica / "datos.txt"
    prompts = []

    def input_for_session(prompt):
        if prompt == "Tarea > ":
            return next(tasks)
        prompts.append(prompt)
        assert not target.exists()
        return answer

    monkeypatch.setattr("builtins.input", input_for_session)
    main.interactive(solo=True)
    assert len(prompts) == 1
    row, = store_for(CONFIG).recent()
    assert row["state"] == state
    assert target.exists() == (state == "consumed")


def test_aprobacion_interactiva_revalida_la_politica_tras_esperar(politica):
    from pathlib import Path

    from core.tool_policy import PolicyBlocked, authorize, interactive_approvals, store_for

    def approve_after_change(request):
        path = Path(CONFIG.tools.policy_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["profiles"]["local"]["rules"]["file.write"] = "deny"
        path.write_text(json.dumps(data), encoding="utf-8")
        return True

    with interactive_approvals(approve_after_change), pytest.raises(PolicyBlocked, match="cambió"):
        authorize(CONFIG, "write_file", {"path": "prueba.txt", "content": "hola mundo3"}, "grafo")
    row, = store_for(CONFIG).recent()
    assert row["state"] == "pending"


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
