import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from config import OmniForgeConfig


@pytest.fixture
def proyectos(tmp_path):
    a, b = tmp_path / "alfa", tmp_path / "beta"
    a.mkdir()
    b.mkdir()
    manifest = tmp_path / "proyectos.json"
    manifest.write_text(json.dumps({
        "projects": {
            "alfa": {"model": "qwen-alfa", "skills": "off", "retention_days": 7},
            "beta": {"model": "qwen-beta", "export_sessions": False},
        },
    }), encoding="utf-8")
    config = OmniForgeConfig()
    config.memory.path = str(tmp_path / "estado" / "memory.json")
    return config, manifest, a, b


@pytest.mark.parametrize("solo", [True, False])
def test_busca_y_reanuda_desde_otro_proceso(proyectos, solo):
    config, manifest, a, b = proyectos
    app = Path(__file__).resolve().parents[1]
    script = """
import runpy
import sys
from langchain_core.messages import AIMessage
from config import CONFIG
from core import llm

class Modelo:
    def __init__(self, config):
        assert config.llm.model == "qwen-alfa"

    def bind_tools(self, *args, **kwargs):
        return self

    def invoke(self, messages):
        if "You are the OmniForge Planner" in messages[0].content:
            return AIMessage(content='[{"agent":"coder","subtask":"Responde al usuario"}]')
        if any("Recuerda el código nácar" in message.content for message in messages[1:-1]):
            return AIMessage(content="El código de la conversación es nácar.")
        return AIMessage(content="Código registrado.")

llm.build_llm = Modelo
llm.build_llm_list = lambda config: [Modelo(config)]
CONFIG.memory.path = sys.argv[1]
CONFIG.memory.enabled = False
CONFIG.evaluator.enabled = False
CONFIG.logging.enabled = False
CONFIG.agent.verbose = False
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    env = {**os.environ, "PYTHONPATH": str(app), "OMNIFORGE_PROJECTS": str(manifest)}

    def cli(*args, cwd=a, ok=True):
        result = subprocess.run(
            [sys.executable, "-c", script, config.memory.path, str(app / "main.py"), *args],
            cwd=cwd, env=env, encoding="utf-8", capture_output=True, timeout=30,
        )
        assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
        return result.stdout.strip()

    session = json.loads(cli("--nueva-sesion", "--titulo", "Prueba", *(["--solo"] if solo else [])))
    session_id = session["id"]
    cli("--reanudar-sesion", session_id, "Recuerda el código nácar")
    hits = json.loads(cli("--buscar-sesiones", "nacar"))
    assert [row["session_id"] for row in hits] == [session_id]
    assert json.loads(cli("--buscar-sesiones", "nacar", cwd=b)) == []
    assert not cli("--reanudar-sesion", session_id, "Repite el código", cwd=b, ok=False)
    assert "El código de la conversación es nácar." in cli("--reanudar-sesion", session_id, "Repite el código")
    exported = json.loads(cli("--exportar-sesion", session_id))
    assert exported["session"]["model"] == "qwen-alfa"
    assert exported["session"]["skill_policy"] == "off"
    assert len(exported["turns"]) == 2


def test_aisla_memoria_y_comparte_skills_nuevas(proyectos, monkeypatch):
    from core.memory import MemoryStore
    from core.procedures import run_with_skills, store_for
    from core.projects import resolve_project
    from core.tool_policy import PolicyBlocked, authorize

    config, manifest, a, b = proyectos
    alfa = resolve_project(config, a, manifest)
    beta = resolve_project(config, b, manifest)
    MemoryStore(alfa.memory.path).add_fact("Preferencia privada de Alfa")
    MemoryStore(beta.memory.path).add_fact("Preferencia privada de Beta")
    assert MemoryStore(alfa.memory.path).facts == ["Preferencia privada de Alfa"]
    assert MemoryStore(beta.memory.path).facts == ["Preferencia privada de Beta"]
    assert (alfa.llm.model, beta.llm.model) == ("qwen-alfa", "qwen-beta")

    def forbidden():
        pytest.fail("No debe usarse el modelo")

    for config, root, tool in ((alfa, a, "file.create"), (beta, b, "file.create.content")):
        monkeypatch.chdir(root)
        store = store_for(config)
        previous = {row["skill"] for row in store.list_current()}
        for name in ("uno.txt", "dos.txt"):
            args = {"name": name, **({"content": "beta"} if root == b else {})}
            task = "flujo json: " + json.dumps({"pasos": [{"tool": tool, "args": args}]})
            state = run_with_skills(task, "solo", forbidden, config, [])
            assert state["status"] == "done"
        row, = (row for row in store.list_current() if row["skill"] not in previous)
        assert row["state"] == "active"
        other = beta if root == a else alfa
        assert store_for(other).get(row["skill"], "trace")["state"] == "active"

    monkeypatch.chdir(b)
    with pytest.raises(PolicyBlocked):
        authorize(beta, "read_file", {"path": str(Path(alfa.memory.path).with_suffix(".db"))}, "grafo")


def test_migra_la_copia_existente_y_la_reutiliza_en_otro_perfil(proyectos, monkeypatch):
    from core.procedures import run_with_skills, store_for
    from core.projects import resolve_project
    from core.skill_routing import COPY_KEY, _copy_recipe
    from core.skill_store import SkillStore

    config, manifest, a, b = proyectos
    alfa = resolve_project(config, a, manifest)
    beta = resolve_project(config, b, manifest)
    legacy = SkillStore(Path(alfa.memory.path).parent / "procedures.sqlite3")
    original = SkillStore(Path(config.memory.path).parent / "procedures.sqlite3")
    for store in (legacy, original):
        for mode in ("solo", "planner"):
            store.observe_trace(COPY_KEY, "Copia de archivos", _copy_recipe(), mode, "verified")
    previous_contents = {store.path: store.path.read_bytes() for store in (legacy, original)}

    def forbidden():
        pytest.fail("La skill de copia compartida debe ejecutarse directamente.")

    monkeypatch.chdir(b)
    (b / "entrada.txt").write_text("contenido de Beta: ñ", encoding="utf-8")
    for mode, task, output in (
        ("solo", "Copia entrada.txt a nueva.txt", "nueva.txt"),
        ("planner", "/CopiarArchivo entrada.txt otra.txt", "otra.txt"),
    ):
        state = run_with_skills(task, mode, forbidden, beta, [])
        assert state["status"] == "done"
        assert (b / output).read_bytes() == (b / "entrada.txt").read_bytes()
    shared = store_for(beta)
    assert shared.path == original.path.with_name("skills.db")
    row, = shared.inspect(COPY_KEY)
    assert row["visibility"] == "compartida"
    assert len([item for item in row["attempts"] if item["action"] == "source"]) == 4
    assert len([item for item in row["attempts"] if item["action"] == "direct_reuse"]) == 2
    assert store_for(config).get(COPY_KEY, "trace")["state"] == "active"
    assert all(path.read_bytes() == contents for path, contents in previous_contents.items())


def test_skill_privada_solo_se_ve_y_ejecuta_en_su_perfil(proyectos, monkeypatch):
    from core.procedures import run_with_skills, store_for
    from core.projects import resolve_project
    from core.skill_routing import COPY_KEY, _copy_recipe

    config, manifest, a, b = proyectos
    alfa = resolve_project(config, a, manifest)
    beta = resolve_project(config, b, manifest)
    store = store_for(alfa)
    for mode in ("solo", "planner"):
        store.observe_trace(COPY_KEY, "Copia de archivos", _copy_recipe(), mode, "verified")
    store.set_private(COPY_KEY, True)

    def forbidden():
        pytest.fail("Un comando explícito no debe delegarse al modelo.")

    for context in (beta, config):
        outsider = store_for(context)
        assert outsider.list_current() == []
        assert outsider.inspect(COPY_KEY) == []
        with pytest.raises(ValueError):
            outsider.rename(COPY_KEY, "Copia ajena")
        with pytest.raises(ValueError):
            outsider.delete(COPY_KEY)
    monkeypatch.chdir(b)
    state = run_with_skills("/CopiarArchivo entrada.txt salida.txt", "solo", forbidden, beta, [])
    assert state["status"] == "error"
    assert not (b / "salida.txt").exists()
    monkeypatch.chdir(a)
    (a / "entrada.txt").write_text("secreto", encoding="utf-8")
    assert run_with_skills("/CopiarArchivo entrada.txt salida.txt", "solo", forbidden, alfa, [])["status"] == "done"
    assert (a / "salida.txt").read_text(encoding="utf-8") == "secreto"
    assert store.inspect(COPY_KEY)[0]["visibility"] == "privada"
    store.set_private(COPY_KEY, False)
    assert store_for(beta).inspect(COPY_KEY)[0]["visibility"] == "compartida"


def test_aplica_retencion_y_permiso_de_exportacion(proyectos, monkeypatch):
    from core.projects import resolve_project
    from core.sessions import SessionStore

    config, manifest, a, b = proyectos
    alfa, beta = (SessionStore(resolve_project(config, root, manifest)) for root in (a, b))
    monkeypatch.setattr("core.sessions.time.time", lambda: 100.0)
    session_id = alfa.create("Antigua", str(a), solo=True, skill_policy="off")["id"]
    alfa.run_turn(session_id, "caducable", lambda history, turn_id: ("respuesta", "done"))
    assert alfa.search("caducable")
    monkeypatch.setattr("core.sessions.time.time", lambda: 100.0 + 8 * 86400)
    assert alfa.search("caducable") == []
    assert alfa.list() == []
    session_id = beta.create("Local", str(b), solo=True, skill_policy="auto")["id"]
    with pytest.raises(ValueError, match="exportación"):
        beta.export(session_id)
