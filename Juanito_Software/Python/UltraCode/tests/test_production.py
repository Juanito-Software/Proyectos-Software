import json
from pathlib import Path

import pytest

from ultracode import agents, scene
from ultracode.cli import main
from ultracode.planning import BRIEF_QUESTIONS
from ultracode.storage import Store


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "Fixture de minería ñ"
    for folder in ("Assets", "Packages", "ProjectSettings"):
        (root / folder).mkdir(parents=True)
    (root / "Packages/manifest.json").write_text("{}", encoding="utf-8")
    (root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.6.3f1")
    monkeypatch.setenv("ULTRACODE_CONFIG_DIR", str(tmp_path / "config"))
    return root


@pytest.fixture
def invoke(workspace, capsys):
    def call(*args, expected=0):
        assert main([*args, "--project", str(workspace), "--json"]) == expected
        out = capsys.readouterr()
        return json.loads(out.out) if out.out else out.err
    return call


def _init_plan(invoke):
    invoke("init", "--idea", "Exploración 3D con HUD 2D")
    args = [item for key in BRIEF_QUESTIONS for item in ("--set", f"{key}=Definición de {key}")]
    assert not invoke("brief", *args)["missing"]
    assert len(invoke("plan", "--from-brief")["delegated_tasks"]) == 7


def _run(invoke, target, provider="codex"):
    return invoke(
        "run", "--task", target, "--provider", provider, "--confirm", "--allow-unknown-cost",
    )[0]


def _accept(invoke, store, task, run):
    criteria = [
        item for criterion in store.read().tasks[task].criteria
        for item in ("--pass-criterion", criterion.id)
    ]
    invoke("review", "--task", task, "--sha", run["sha256"], "--note", "Evidencia contrastada.", *criteria)


def test_from_brief_through_proposal_and_approval(workspace, invoke, monkeypatch):
    _init_plan(invoke)
    store = Store(workspace)
    dispatched = []

    def fake_agent(provider, prompt, *args):
        dispatched.append((provider, prompt))
        if '"mode": "proposal"' in prompt:
            return agents.AgentResult(json.dumps({
                "title": "Bucle de minería",
                "filename": "MiningLoop.cs",
                "content": "public class MiningLoop : UnityEngine.MonoBehaviour {}",
            }), {"input_tokens": 25}, "1.2.3")
        return agents.AgentResult("Documento del especialista para revisión.", {"input_tokens": 10}, "1.2.3")

    monkeypatch.setattr(agents, "execute", fake_agent)
    monkeypatch.setattr(agents, "version", lambda *_: "0.177.4")
    monkeypatch.setattr(agents, "executable", lambda *_: Path("fake.exe"))
    monkeypatch.setattr(scene, "read_active_scene", lambda *_, **__: scene.SceneResult("Fixture", None))
    preview = invoke("run", "--milestone", "preproduccion")
    assert preview["preview"] and not dispatched
    invoke("milestone", "start", "--id", "preproduccion", "--note", "Solo diseño")
    vision = _run(invoke, "vision")
    assert vision["status"] == "success_process"
    assert store.read().tasks["vision"].status == "awaiting_review"
    assert "No hay tareas listas" in invoke(
        "run", "--task", "jugabilidad", "--confirm", "--allow-unknown-cost", expected=1,
    )
    assert "criterio obligatorio" in invoke(
        "review", "--task", "vision", "--sha", vision["sha256"], "--note", "sin criterios",
        expected=1,
    )
    _accept(invoke, store, "vision", vision)
    for task, provider in (("arte", "opencode"), ("jugabilidad", "codex"),
                           ("tecnica", "claude-code"), ("audio", "codex")):
        _accept(invoke, store, task, _run(invoke, task, provider))
    assert len({name for name, _ in dispatched}) == 3
    assert any("Extracto del entregable revisado vision" in prompt for _, prompt in dispatched)
    invoke("issue", "add", "--id", "bloqueo", "--task", "vision", "--priority", "0",
           "--observed", "El alcance es ambiguo.", "--expected", "Un corte jugable acotado.",
           "--steps", "Releer visión.")
    assert "defectos P0" in invoke("approve", "--milestone", "preproduccion",
                                  "--note", "Intento con defecto abierto.", expected=1)
    invoke("issue", "resolve", "--id", "bloqueo", "--note", "El fixture deja claro el corte jugable.")
    invoke("approve", "--milestone", "preproduccion", "--note", "Plan aprobado.")
    invoke("milestone", "start", "--id", "prototipo", "--note", "Lectura y propuesta.")
    _accept(invoke, store, "escena", _run(invoke, "escena"))
    proposal = _run(invoke, "mecanica")
    assert not list((workspace / "Assets").rglob("*.cs"))
    invoke("apply", "--task", "mecanica", "--sha", proposal["sha256"],
           "--note", "Revisé el código y aprobé el destino.", "--confirm-write")
    installed = workspace / "Assets/UltraCode/MiningLoop.cs"
    assert installed.read_text() == "public class MiningLoop : UnityEngine.MonoBehaviour {}"
    assert "sobrescribirá" in invoke("apply", "--task", "mecanica", "--sha", proposal["sha256"],
                                   "--note", "Intento duplicado", "--confirm-write", expected=1)
    _accept(invoke, store, "mecanica", proposal)
    invoke("approve", "--milestone", "prototipo", "--note", "Evidencias del fixture comprobadas.")
    assert invoke("status")["progress"] == {"completed": 7, "total": 7}


def test_recovers_interrupted_run_and_blocks_dependants(workspace, invoke, monkeypatch):
    _init_plan(invoke)
    invoke("milestone", "start", "--id", "preproduccion", "--note", "Solo diseño")

    def interrupted(*args):
        raise agents.AgentError("Tiempo agotado", uncertain=True)

    monkeypatch.setattr(agents, "execute", interrupted)
    result = invoke("run", "--task", "vision", "--confirm", "--allow-unknown-cost", expected=1)
    assert result[0]["status"] == "unknown_outcome"
    status = invoke("status")
    assert next(task for task in status["tasks"] if task["id"] == "jugabilidad")["status"] == "blocked"
    assert "conciliación" in invoke(
        "run", "--task", "vision", "--confirm", "--allow-unknown-cost", expected=1,
    )
    invoke("resume", "--task", "vision", "--action", "retry", "--note", "Proceso anterior detenido.")
    monkeypatch.setattr(agents, "execute", lambda *_: agents.AgentResult("Segundo intento"))
    assert _run(invoke, "vision")["status"] == "success_process"


def test_invalid_graph_and_corrupt_state_are_not_overwritten(workspace, invoke):
    assert "2D o 2.5D" in invoke("init", "--idea", "Un juego 2.5D", expected=1)
    invoke("init")
    invoke("milestone", "add", "--id", "demo", "--title", "Demo")
    store = Store(workspace)
    before = store.path.read_bytes()
    assert "ciclo" in invoke("task", "add", "--id", "loop", "--milestone", "demo", "--title", "Ciclo",
                             "--scope", "Bucle ficticio", "--criterion", "uno=Se prueba",
                             "--depends", "loop", expected=1)
    assert store.path.read_bytes() == before
    store.path.write_bytes(b'{"truncado":')
    assert "dañado" in invoke("status", expected=1)
    assert store.path.read_bytes() == b'{"truncado":'
    recovered = invoke("recover-state", "--confirm", "--processes-stopped")
    assert (store.directory / recovered["preserved_corrupt_copy"]).read_bytes() == b'{"truncado":'
    assert store.read().project.dimension == "3D"


def test_project_lock_blocks_second_writer(workspace, invoke):
    invoke("init")
    with Store(workspace).lock():
        assert "Otra operación" in invoke("brief", "--set", "idea=Propósito", expected=1)
