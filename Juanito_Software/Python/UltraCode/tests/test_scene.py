import json
import subprocess
import sys
from pathlib import Path

import pytest

from ultracode import scene
from ultracode.cli import main


@pytest.fixture
def unity_project(tmp_path):
    root = tmp_path / "Prueba con espacios y ñ"
    for folder in ("Assets", "ProjectSettings", "Packages", ".codex"):
        (root / folder).mkdir(parents=True)
    (root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 6000.6.3f1")
    (root / "Packages/manifest.json").write_text(
        '{"dependencies":{"com.ivanmurzak.unity.mcp":"2.3.0"}}'
    )
    (root / ".codex/config.toml").write_text(
        '[mcp_servers.ai-game-developer]\n'
        'url = "https://ai-game.dev/mcp/p/test"\n'
        'http_headers = { Authorization = "Bearer fixture-token" }\n'
    )
    return root


def _result_events():
    def call(tool, arguments, value):
        return {
            "type": "item.completed",
            "item": {
                "type": "mcp_tool_call", "server": scene.SERVER, "tool": tool,
                "status": "completed", "arguments": arguments,
                "result": {"content": [{"type": "text", "text": json.dumps(value)}]},
            },
        }

    return [
        call("rql-schema", {}, {"source": "scenes"}),
        call(
            "rql-query", {"query": scene.SCENE_QUERY},
            [{"name": "Escena de prueba", "path": "Assets/Demo.unity"}],
        ),
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": json.dumps({
                "scene_name": "Escena de prueba", "scene_path": "Assets/Demo.unity",
            })},
        },
        {"type": "turn.completed"},
    ]


def test_cli_runs_provider_in_isolation(unity_project, monkeypatch, tmp_path, capsys):
    source_files = {file: file.read_bytes() for file in unity_project.rglob("*") if file.is_file()}
    fake_codex = tmp_path / "fake_codex.py"
    payload = "\n".join(map(json.dumps, _result_events()))
    fake_codex.write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "assert 'fixture-token' not in ' '.join(sys.argv)\n"
        "assert os.environ['ULTRACODE_UNITY_MCP_TOKEN'] == 'fixture-token'\n"
        "assert 'read-only' in sys.argv and 'shell_tool' in sys.argv\n"
        "assert 'rql-mutate' not in ' '.join(sys.argv)\n"
        "assert Path.cwd() != Path(sys.argv[-1])\n"
        f"assert Path.cwd() != Path({str(unity_project)!r})\n"
        "assert 'scenes | select name path' in sys.stdin.buffer.read().decode('utf-8')\n"
        f"print({payload!r})\n",
        encoding="utf-8",
    )
    run = subprocess.run
    monkeypatch.setattr(scene, "_codex_executable", lambda _: Path(sys.executable))
    monkeypatch.setattr(
        scene.subprocess, "run",
        lambda command, **options: run(
            [command[0], str(fake_codex), *command[1:]], **options,
        ),
    )
    assert main([
        "run", "--task", "active-scene", "--provider", "codex",
        "--project", str(unity_project), "--allow-unknown-cost", "--json",
    ]) == 0
    assert json.loads(capsys.readouterr().out)["scene_name"] == "Escena de prueba"
    assert {file: file.read_bytes() for file in unity_project.rglob("*") if file.is_file()} == source_files


@pytest.mark.parametrize("problem", ["no_query", "different_name", "wrong_tool", "inactive"])
def test_rejects_unverified_scene(problem):
    events = _result_events()
    if problem == "no_query":
        del events[1]
    elif problem == "different_name":
        events[2]["item"]["text"] = '{"scene_name":"Otra", "scene_path":null}'
    elif problem == "wrong_tool":
        events[1]["item"]["tool"] = "rql-mutate"
    else:
        events[1]["item"]["arguments"]["query"] = "scenes | where isActive == false | select name path"
    with pytest.raises(scene.SceneReadError):
        scene._scene_result("\n".join(map(json.dumps, events)))


def test_rejects_unapproved_endpoint(unity_project):
    config = unity_project / ".codex/config.toml"
    config.write_text(config.read_text().replace("ai-game.dev", "example.org"))
    with pytest.raises(scene.SceneReadError, match="endpoint HTTPS"):
        scene.read_active_scene(unity_project)


@pytest.mark.parametrize("names", [["Escena de prueba"], ["Escena de prueba", "Otra"]])
def test_rql_compact_table(names):
    events = _result_events()
    events[1]["item"]["result"]["content"][0]["text"] = (
        "name|path\n" + "\n".join(f"{name}|Assets/Demo.unity" for name in names)
    )
    event_stream = "\n".join(map(json.dumps, events))
    if len(names) == 1:
        assert scene._scene_result(event_stream).scene_name == names[0]
    else:
        with pytest.raises(scene.SceneReadError, match="varias escenas"):
            scene._scene_result(event_stream)
