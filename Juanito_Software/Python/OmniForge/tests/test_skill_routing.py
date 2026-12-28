import pytest
from langchain_core.messages import AIMessage

from config import CONFIG
from core.generalized_program import from_trace
from core.procedures import run_with_skills, store_for
from core.skill_intents import Intent


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CONFIG.memory, "path", str(tmp_path / "memory.json"))
    monkeypatch.setattr(CONFIG.tools, "filesystem_root", str(tmp_path))
    return store_for(CONFIG)


def _activate(store, key, title, recipe, intent=None):
    for mode in ("solo", "planner"):
        store.observe_trace(key, title, recipe, mode, "verified", intent)


def _copy(store):
    program = from_trace([
        {"dispatched": True, "result": "returned", "program_evidence": {
            "tool": "file.read", "tokens": {"name": "origen"}, "content": "contenido"}},
        {"dispatched": True, "result": "returned", "program_evidence": {
            "tool": "file.create.content", "tokens": {"name": "destino", "content": "contenido"}}},
    ])
    assert program.key == "learned.232ae5da38f1037dd0adaf17fcbde268"
    _activate(store, program.key, program.title, program.recipe)
    return program.key


def _forbidden():
    pytest.fail("La petición debe resolverse por la skill seleccionada.")


def test_copia_natural_y_por_nombre_reutilizan_la_receta_existente(store, tmp_path):
    key = _copy(store)
    (tmp_path / "Informe Uno.txt").write_text("contenido ñ", encoding="utf-8")
    for mode, task, dest in (
        ("solo", 'Haz una copia de "Informe Uno.txt" como copia.txt', "copia.txt"),
        ("planner", '/CopiarArchivo "Informe Uno.txt" segunda.txt', "segunda.txt"),
    ):
        state = run_with_skills(task, mode, _forbidden, CONFIG, [])
        assert state["status"] == "done"
        assert (tmp_path / dest).read_bytes() == "contenido ñ".encode()
    assert [a["mode"] for a in store.inspect(key)[0]["attempts"] if a["action"] == "direct_reuse"] == [
        "solo", "planner",
    ]


def test_copia_no_ignora_condiciones_y_el_comando_inexistente_no_delega(store, tmp_path):
    _copy(store)
    (tmp_path / "entrada.txt").write_text("datos", encoding="utf-8")
    original = {"status": "unverified", "messages": [AIMessage(content="Modelo")]}
    state = run_with_skills("Copia entrada.txt a copia.txt y elimina el original",
                            "solo", lambda: original, CONFIG, [])
    assert state is original and not (tmp_path / "copia.txt").exists()
    assert run_with_skills("/SkillInexistente entrada.txt", "solo",
                           _forbidden, CONFIG, [])["status"] == "error"
    store.observe_trace("learned." + "a" * 32, "Candidata",
                        {"kind": "observed_trace", "schema": 2, "steps": []}, "solo", "verified")
    assert run_with_skills("/Candidata entrada.txt", "solo",
                           _forbidden, CONFIG, [])["status"] == "error"


def _guided(store, key, title, tool):
    recipe = {"kind": "observed_trace", "schema": 2, "execution": "guided_only",
              "steps": [{"tool": tool, "dispatched": True, "result": "returned"}]}
    _activate(store, key, title, recipe, Intent(title, title))


def test_semantica_aplica_una_guia_clara_y_se_abstiene_ante_empate(store, monkeypatch):
    from core import skill_routing

    _guided(store, "learned." + "a" * 32, "Comprimir ZIP", "compress_to_zip")
    _guided(store, "learned." + "b" * 32, "Extraer ZIP", "extract_archive")
    observed = []
    model_result = {"status": "unverified", "messages": [AIMessage(content="Correcto")]}
    monkeypatch.setattr(skill_routing, "embed_descriptors",
                        lambda cfg, values: [[1, 0] if "extraer" not in v.lower() else [0, 1]
                                             for v in values])
    task = "Empaqueta la carpeta muestras en datos.zip"
    run_with_skills(task, "solo", lambda: model_result, CONFIG, [], guide=observed.append)
    assert observed == [["compress_to_zip"]]

    observed.clear()
    monkeypatch.setattr(skill_routing, "embed_descriptors", lambda cfg, values: [[1, 0]] * len(values))
    run_with_skills(task, "solo", lambda: model_result, CONFIG, [], guide=observed.append)
    assert observed == []


def test_comando_guiado_comprueba_la_traza_de_la_skill_elegida(store):
    key = "learned." + "a" * 32
    _guided(store, key, "Comprimir ZIP", "compress_to_zip")
    selected = []
    state = run_with_skills("/ComprimirZip empaqueta el directorio datos",
                            "planner", lambda: {"status": "done",
                                                 "messages": [AIMessage(content="Hecho")]},
                            CONFIG, [], force_guide=lambda steps, body: selected.append((steps, body)))
    assert selected == [(["compress_to_zip"], "empaqueta el directorio datos")]
    assert state["status"] == "error"


def test_comando_guiado_bloquea_herramientas_ajenas_y_repeticiones(store, monkeypatch):
    from langchain_core.tools import tool

    from core import llm
    from core.graph import _build_agent_graph
    from main import run

    _guided(store, "learned." + "a" * 32, "Comprimir ZIP", "compress_to_zip")
    effects = []

    @tool
    def compress_to_zip() -> str:
        """Comprime la entrada de prueba."""
        effects.append("zip")
        return "OK"

    @tool
    def extra() -> str:
        """Realiza una acción que no pertenece a la skill."""
        effects.append("extra")
        return "OK"

    class Model:
        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            if messages[-1].type == "tool":
                return AIMessage(content="Completado.")
            return AIMessage(content="", tool_calls=[
                {"name": name, "args": {}, "id": str(index)}
                for index, name in enumerate(("extra", "compress_to_zip", "compress_to_zip"))
            ])

    monkeypatch.setattr(llm, "build_llm_list", lambda config: [Model()])
    graph = _build_agent_graph(CONFIG, [compress_to_zip, extra], "modelo de prueba")
    response = run("/ComprimirZip empaqueta el directorio datos", solo=True, graph=graph,
                   memory=None, evaluator=None, logger=None)
    assert effects == ["zip"]
    assert "Completado." in response
