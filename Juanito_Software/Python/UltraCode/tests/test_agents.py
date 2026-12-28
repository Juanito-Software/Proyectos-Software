import json
import os
import sys

import pytest

from ultracode import agents


@pytest.mark.parametrize(("provider", "events"), [
    ("codex", [
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Propuesta"}},
        {"type": "turn.completed", "usage": {"input_tokens": 15}},
    ]),
    ("opencode", [
        {"type": "text", "part": {"text": "Propuesta"}},
        {"type": "step_finish", "part": {"reason": "stop", "tokens": {"input": 15}}},
    ]),
    ("claude-code", [
        {"type": "result", "subtype": "success", "result": "Propuesta",
         "usage": {"input_tokens": 15}},
    ]),
])
def test_normalized_provider_events(provider, events):
    result = agents.decode(provider, "\n".join(map(json.dumps, events)))
    assert result.text == "Propuesta"
    assert list(result.usage.values()) == [15]


def test_invalid_event_and_tool_use_are_failures():
    with pytest.raises(agents.AgentError, match="JSON dañado"):
        agents.decode("opencode", '{"type":')
    with pytest.raises(agents.AgentError, match="ajena"):
        agents.decode("claude-code", '{"type":"assistant","message":{"content":[{"type":"tool_use"}]}}')


def test_text_process_timeout_and_output_limit(tmp_path):
    with pytest.raises(agents.AgentError, match="límite de tiempo"):
        agents._process(
            [sys.executable, "-c", "import time; time.sleep(20)"], tmp_path, dict(os.environ), 0.1, 1000,
        )
    with pytest.raises(agents.AgentError, match="límite de salida"):
        agents._process(
            [sys.executable, "-c", "print('x' * 100000)"], tmp_path, dict(os.environ), 5, 1000,
        )
