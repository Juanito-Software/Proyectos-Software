"""General trace learning exercises real graphs, fake LLM and local file tools."""
import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from config import CONFIG
from core.graph import build_graph
from core.planner import build_planner_graph
from core.learned_trace import capture_step, task_key, learn_trace, guidance
from core.procedures import store_for, inspect_skill
from main import run

TASK = 'Crea el documento de prueba con el texto secreto de ejemplo'


class Model:
    def __init__(self,path):
        self.path=path
        self.n=0
        self.hints=[]
    def bind_tools(self,tools,**kwargs):
        return self
    def invoke(self,messages):
        first=str(messages[0].content)
        if "Previously confirmed tool sequence" in first:
            self.hints.append(first)
        if "OmniForge Planner" in first:
            return AIMessage(content=json.dumps([{"agent":"coder","subtask":"Escribir el documento"},
                                                  {"agent":"coder","subtask":"Leer el documento"}]))
        if "Summarize the following" in first:
            return AIMessage(content="Historial resumido")
        task=" ".join(str(m.content) for m in messages if getattr(m,"type","")=="human")
        if getattr(messages[-1],"type","")=="tool":
            if messages[-1].name=="write_file" and "Escribir el documento" not in task:
                name,args="read_file",{"path":str(self.path)}
            else:
                return AIMessage(content="Terminado")
        elif "Leer el documento" in task:
            name,args="read_file",{"path":str(self.path)}
        else:
            name,args="write_file",{"path":str(self.path),"content":"super-secret-do-not-persist"}
        self.n+=1
        return AIMessage(content="",tool_calls=[{"name":name,"args":args,"id":str(self.n)}])


@pytest.fixture
def env(tmp_path,monkeypatch):
    import core.llm
    model=Model(tmp_path/"output.txt")
    monkeypatch.setattr(CONFIG.memory,"path",str(tmp_path/"memory.json"))
    monkeypatch.setattr(core.llm,"build_llm",lambda config:model)
    monkeypatch.setattr(core.llm,"build_llm_list",lambda config:[model])
    yield model


def execute(task=TASK,solo=True,policy="auto"):
    graph=build_graph(CONFIG,"coder") if solo else build_planner_graph(CONFIG)
    return run(task,solo=solo,graph=graph,memory=None,evaluator=None,logger=None,skill_policy=policy)


@pytest.mark.parametrize("solo",[True,False])
def test_general_task_records_real_order_and_reuses_confirmed_guidance(env,solo):
    execute(solo=solo)
    assert env.path.read_text()=="super-secret-do-not-persist"
    store=store_for(CONFIG)
    key=task_key(TASK)
    rows=store.inspect(key)
    assert len(rows)==1
    assert rows[0]["state"]=="candidate"
    assert rows[0]["attempts"][0]["outcome"]=="unverified"
    assert [s["tool"] for s in rows[0]["procedure"]["steps"]]==["write_file","read_file"]
    assert rows[0]["procedure"]["steps"][0]["arguments"]["content"]["parameter"]=="content"
    assert "super-secret-do-not-persist" not in json.dumps(rows)
    store.confirm_trace(key)
    assert store.get(key,"trace")["state"]=="candidate"
    execute(solo=not solo)
    assert len(store.inspect(key))==1
    store.confirm_trace(key)
    assert store.get(key,"trace")["state"]=="active"
    assert guidance(store,TASK)==["write_file","read_file"]
    execute(solo=solo)
    assert env.hints
    assert len(store.list_current())==1


def test_confirm_cannot_count_same_run_twice(env):
    execute()
    store=store_for(CONFIG)
    store.confirm_trace(task_key(TASK))
    with pytest.raises(ValueError):
        store.confirm_trace(task_key(TASK))
    assert store.get(task_key(TASK),"trace")["state"]=="candidate"


def test_disable_capture_persistence(env):
    execute(policy="off")
    assert env.path.exists()
    assert not store_for(CONFIG).list_current()


def test_no_success_from_all_errors_or_failed_run(env):
    store=store_for(CONFIG)
    msg=[AIMessage(content="resultado")]
    state={"status":"unverified","messages":msg,"action_trace":[capture_step("run_command",{},"ERROR: bad")]}
    assert learn_trace(store,TASK,state,"solo") is None
    state["action_trace"]=[capture_step("run_command",{},"OK")]
    state["status"]="error"
    assert learn_trace(store,TASK,state,"solo") is None
    assert not store.list_current()


def test_verified_non_search_is_automatically_saved(env,capsys):
    store=store_for(CONFIG)
    state={"status":"done","messages":[AIMessage(content="resultado")],
           "action_trace":[capture_step("list_dir",{"path":"private"},"result")]}
    learn_trace(store,TASK,state,"solo")
    learn_trace(store,TASK,state,"planner")
    assert store.get(task_key(TASK),"trace")["state"]=="active"
    inspect_skill(CONFIG,task_key(TASK))
    assert '"tool": "list_dir"' in capsys.readouterr().out


def test_changed_sequence_versions_same_skill(env):
    store=store_for(CONFIG)
    state={"status":"done","messages":[AIMessage(content="resultado")],
           "action_trace":[capture_step("list_dir",{},"result")]}
    learn_trace(store,TASK,state,"solo")
    state["action_trace"].append(capture_step("read_file",{},"result"))
    learn_trace(store,TASK,state,"planner")
    rows=store.inspect(task_key(TASK))
    assert [r["version"] for r in rows]==[2,1]
    assert len(store.list_current())==1


def test_trace_keeps_steps_even_if_context_compressed(env,monkeypatch):
    import core.graph
    monkeypatch.setattr(core.graph,"_COMPRESS_AFTER_MESSAGES",2)
    execute()
    steps=store_for(CONFIG).inspect(task_key(TASK))[0]["procedure"]["steps"]
    assert [s["tool"] for s in steps]==["write_file","read_file"]


def test_capture_sanitizes_errors_and_unexecuted_requests():
    assert capture_step("foo",{},"Returned",False)["result"]=="error"
    assert capture_step("foo",{},"{\"ok\": false}")["result"]=="error"
    step=capture_step("run_command",{"command":"echo secret","token":"hidden"},"private output")
    assert "secret" not in json.dumps(step) and "hidden" not in json.dumps(step)
    assert step["arguments"]["command"]["parameter"]=="command"
