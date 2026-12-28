import json

import pytest

from ultracode import studio
from ultracode.cli import main
from ultracode.domain import UltraCodeError
from ultracode.storage import Store


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "Juego con espacios y acentos á"
    for folder in ("Assets", "Packages", "ProjectSettings", ".codex"):
        (root / folder).mkdir(parents=True)
    (root / "Packages/manifest.json").write_text(
        '{"dependencies":{"com.ivanmurzak.unity.mcp":"2.4.0"}}', encoding="utf-8",
    )
    (root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.6.3f1", encoding="utf-8")
    (root / ".codex/config.toml").write_text(
        '[mcp_servers.ai-game-developer]\nurl = "https://ai-game.dev/mcp/p/test"\n'
        'http_headers = {"Authorization" = "Bearer fixture-secret"}\n', encoding="utf-8",
    )
    monkeypatch.setenv("ULTRACODE_CONFIG_DIR", str(tmp_path / "preferences"))
    return root


def test_preview_is_offline_and_includes_canonical_workflow(project, tmp_path, capsys, monkeypatch):
    def unexpected_execution(*args, **kwargs):
        pytest.fail("La previsualización intentó ejecutar Codex.")

    monkeypatch.setattr(studio.subprocess, "run", unexpected_execution)
    brief = tmp_path / "encargo.md"
    brief.write_text("Mundo 3D ortográfico con sprites de HUD. Bearer fixture-secret", encoding="utf-8-sig")
    assert main(["studio", "--project", str(project), "--brief", str(brief), "--preview", "--json"]) == 0
    prompt = json.loads(capsys.readouterr().out)["prompt"]
    assert "Mundo 3D ortográfico" in prompt
    assert "fixture-secret" not in prompt
    assert "subagentes nativos" in prompt
    assert "pregunta solo" in prompt
    assert "tests-run" in prompt and "dispositivo virtual" in prompt
    assert "quedan fuera del QA automatizado de Unity" in prompt
    assert "ai-game-developer" in prompt
    assert not (project / ".ultracode").exists()


@pytest.mark.parametrize("resume", [False, True])
def test_studio_preserves_terminal_project_and_mcp_settings(project, monkeypatch, resume):
    monkeypatch.setattr(studio.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(studio.sys.stdout, "isatty", lambda: True)
    binary = project / "codex.exe"
    monkeypatch.setattr(studio.agents, "executable", lambda provider, override: binary)

    def fake_codex(command, *, cwd, env, check):
        assert cwd == project
        assert command[:3] == [str(binary), "--cd", str(project)]
        assert "multi_agent_v2" in command
        assert command[command.index("--disable") + 1] == "computer_use"
        assert "workspace-write" in command
        assert "on-request" in command
        server = command[command.index("--config") + 1]
        assert server.startswith('mcp_servers.ai-game-developer={url="https://ai-game.dev/mcp/p/test"')
        assert 'default_tools_approval_mode="prompt"' in server
        assert 'bearer_token_env_var="ULTRACODE_UNITY_MCP_TOKEN"' in server
        assert "required=true" in server
        assert env["ULTRACODE_UNITY_MCP_TOKEN"] == "fixture-secret"
        assert command[command.index("--model") + 1] == "modelo-prueba"
        assert not any("fixture-secret" in argument for argument in command)
        assert not check
        if resume:
            assert command[-1] == "resume"
        else:
            assert command[-2] == "--"
            assert "Aventura en un escenario 3D." in command[-1]
        with pytest.raises(UltraCodeError, match="Otra operación"), Store(project).lock():
            pytest.fail("Otro escritor pudo abrir el proyecto.")
        return studio.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(studio.subprocess, "run", fake_codex)
    start = ["--resume"] if resume else ["--idea", "Aventura en un escenario 3D."]
    assert main(["studio", "--project", str(project), "--model", "modelo-prueba",
                 "--allow-unknown-cost", *start]) == 0
    with Store(project).lock():
        assert not (project / ".ultracode/state.json").exists()


def test_studio_requires_authorization_before_creating_lock(project, monkeypatch, capsys):
    monkeypatch.setattr(studio.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(studio.sys.stdout, "isatty", lambda: True)
    assert main(["studio", "--project", str(project)]) == 1
    assert "--allow-unknown-cost" in capsys.readouterr().err
    assert not (project / ".ultracode").exists()


@pytest.mark.parametrize(
    ("idea", "message"), [("Un juego 2.5D", "producción 3D"), ("idea\0", "caracteres nulos")],
)
def test_invalid_briefs(idea, message):
    with pytest.raises(UltraCodeError, match=message):
        studio.load_brief(None, idea)
