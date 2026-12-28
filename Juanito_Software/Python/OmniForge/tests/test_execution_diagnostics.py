import json
from uuid import uuid4
from langchain_core.messages import AIMessage
from core.logger import OmniForgeLogger
from main import run

def test_log_records_all_tool_calls_and_results(tmp_path,capsys):
    logger=OmniForgeLogger(str(tmp_path))
    uid=uuid4()
    logger.on_tool_start({"name":"browser_click"},"{'ref':'s1e1'}",run_id=uid)
    logger.on_tool_end("ERROR stale reference",run_id=uid)
    logger.session_end("Error: blocked",100,status="error")
    events=[json.loads(line) for line in next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert events[0]["tool"]==events[1]["tool"]=="browser_click"
    assert events[0]["run_id"]==events[1]["run_id"]
    assert events[1]["ok"] is False
    assert events[-1]["status"]=="error"
    assert "[Tool] browser_click" in capsys.readouterr().out

def test_empty_result_never_enters_memory():
    class Graph:
        def invoke(self,*args,**kwargs): return {"status":"done","messages":[AIMessage(content="")]}
    class Memory:
        def get_context(self,task): return None
        def add(self,*args): raise AssertionError("Invalid run stored as success")
    result=run("task",solo=True,graph=Graph(),memory=Memory(),evaluator=None,logger=None)
    assert result.startswith("Error:")
