"""Both CLI paths, with the real graphs and isolated fake I/O."""
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from config import CONFIG
from core.graph import build_graph
from core.planner import build_planner_graph
from core.procedures import store_for, list_skills
from core.search_skills import parse_search, recipe
from core.skill_store import SkillStore
from main import run

HOME = "https://www.youtube.com/"
TASK = ("Abre Google Chrome, entra en YouTube, escribe jujalag en el buscador, "
        "reproduce el primer vídeo y comprueba que se está reproduciendo.")


class Browser:
    active = False
    def __init__(self, **kw):
        self.queries = []
        self.visits = 0
        self.clicks = []
        self.ad = False

    def open(self, url):
        self.active = True
        self.visits += 1
        self.url = url
        self.search = f"s{self.visits}"
        self.video = f"v{self.visits}"
        self.href = HOME + "watch?v=" + self.video
        return {"url": url}

    def snapshot(self):
        field = {"ref":self.search,"search_field":True,"editable":True}
        result = {"url":self.url,"elements":[field]}
        if "/results?" in self.url:
            result["first_video"] = {"ref":self.video,"href":self.href,"name":"First"}
        return result

    def type_text(self,ref,text):
        assert self.url == HOME and ref == self.search
        self.queries.append(text)
        return {"ref":ref,"value":text,"url":self.url,"target":{"search_field":True}}

    def press_key(self,ref,key):
        assert ref == self.search and key == "Enter"
        self.url = HOME + "results?search_query=" + quote_plus(self.queries[-1])
        return {"ref":ref,"key":key,"url":self.url}

    def click(self,ref):
        assert ref == self.video
        self.clicks.append(ref)
        self.url = self.href
        return {"url":self.url,"target":{"href":self.href,"media_result":True}}

    def wait(self,milliseconds):
        return {"url":self.url}

    def media_status(self):
        return {"url":self.url,"title":"First","playing":True,
                "start_time":1,"end_time":2.5,"ad_detected":self.ad}

    def close(self):
        self.active = False
        return {"closed": True}


class Model:
    def __init__(self):
        self.calls = 0

    def bind_tools(self,tools,**kwargs):
        return self

    def invoke(self,messages):
        self.calls += 1
        last = messages[-1]
        if not isinstance(last,ToolMessage):
            name,args = "browser_open",{"url":HOME}
        else:
            body = json.loads(last.content)
            if last.name in ("browser_open","browser_press_key"):
                name,args = "browser_snapshot",{}
            elif last.name == "browser_type":
                name,args = "browser_press_key",{"ref":body["ref"],"key":"Enter"}
            elif last.name == "browser_snapshot" and not body.get("first_video"):
                name,args = "browser_type",{"ref":body["elements"][0]["ref"],"text":"jujalag"}
            elif last.name == "browser_snapshot" and "reproduce" in messages[1].content:
                name,args = "browser_click",{"ref":body["first_video"]["ref"]}
            elif last.name == "browser_click":
                name,args = "browser_media_status",{}
            else:
                return AIMessage(content="Listo")
        return AIMessage(content="",tool_calls=[{"name":name,"args":args,"id":str(self.calls)}])


@pytest.fixture
def env(tmp_path,monkeypatch):
    import core.llm
    import tools.browser as tools
    model, browser = Model(), Browser()
    monkeypatch.setattr(CONFIG.memory,"path",str(tmp_path/"memory.json"))
    monkeypatch.setattr(core.llm,"build_llm",lambda cfg:model)
    monkeypatch.setattr(core.llm,"build_llm_list",lambda cfg:[model])
    tools.close_browser_session()
    monkeypatch.setattr(tools,"BrowserSession",lambda **kw:browser)
    try:
        yield model,browser
    finally:
        tools.close_browser_session()


def execute(task,solo=True,policy="auto"):
    graph = build_graph(CONFIG,"browser") if solo else build_planner_graph(CONFIG)
    return run(task,solo=solo,graph=graph,memory=None,evaluator=None,logger=None,skill_policy=policy)


@pytest.mark.parametrize("solo",[False,True])
def test_one_skill_across_modes_and_new_terms(env,solo,capsys):
    model, browser = env
    assert "Reproducción verificada" in execute(TASK,solo)
    assert browser.queries == ["jujalag"]
    calls = model.calls
    assert calls > 0
    assert {r["state"] for r in store_for(CONFIG).list_current()} == {"candidate"}
    assert "verificada" in execute(TASK,not solo)
    assert {r["state"] for r in store_for(CONFIG).list_current()} == {"active"}
    assert "Reproducción verificada" in execute("Busca en YouTube astronomía y reproduce el primer vídeo",solo)
    assert "Búsqueda" in execute("Busca coches en YouTube",not solo)
    assert browser.queries == ["jujalag","jujalag","astronomía","coches"]
    assert browser.clicks == ["v1","v2","v3"]
    assert model.calls == calls
    store = store_for(CONFIG)
    with store.db() as db:
        assert db.execute("select count(*) from skills").fetchone()[0] == 1
        assert db.execute("select count(*) from variants").fetchone()[0] == 2
        assert "jujalag" not in " ".join(db.iterdump())
    list_skills(CONFIG)
    assert "Búsqueda en YouTube" in capsys.readouterr().out


def test_explicit_validation_runs_twice_only_once(env):
    model, browser = env
    assert "Segunda ejecución verificada" in execute(TASK,True,"validate")
    assert len(browser.queries) == 2
    execute(TASK,False,"validate")
    assert len(browser.queries) == 3
    calls = model.calls
    execute(TASK,True,"off")
    assert model.calls > calls
    assert len(browser.queries) == 4


def test_replay_failure_suspends_without_false_success(env):
    model, browser = env
    execute(TASK)
    browser.ad = True
    assert execute(TASK).startswith("Error:")
    assert browser.visits == 2
    assert store_for(CONFIG).get("search.youtube","first_video")["state"] == "suspended"
    browser.ad = False
    execute(TASK)
    row = store_for(CONFIG).get("search.youtube","first_video")
    assert row["version"] == 2 and row["state"]=="candidate"


def test_search_only_does_not_authorize_playback(env):
    model, browser = env
    execute("Busca en YouTube jujalag",False,"validate")
    assert browser.clicks == []
    assert store_for(CONFIG).get("search.youtube","first_video") is None
    calls = model.calls
    execute(TASK,True)
    assert model.calls > calls and len(browser.clicks)==1


@pytest.mark.parametrize("status",["done","unverified","error"])
def test_claim_without_evidence_never_learns(env,status):
    class Claim:
        def invoke(self,*args,**kwargs):
            return {"status":status,"messages":[AIMessage(content="Hecho")]}
    run(TASK,solo=True,graph=Claim(),memory=None,evaluator=None,logger=None)
    assert not store_for(CONFIG).list_current()


def test_unknown_stored_tool_cannot_run(env):
    _, browser = env
    execute(TASK)
    with store_for(CONFIG).db() as db:
        db.execute("""UPDATE variants SET recipe='{"steps":["run_command"]}'""")
    assert execute(TASK).startswith("Error:")
    assert browser.visits == 1


@pytest.mark.parametrize("task",[
    "No busques jujalag en YouTube", "Busca en YouTube perros y descarga el vídeo",
    "Busca perros en YouTube y reproduce el segundo vídeo",
    "Busca en YouTube perros y envía el enlace", "Abre Chrome y borra el historial",
    "Busca jujalag en YouTube, no reproduzcas nada", "Busca en YouTube gatos y abre un archivo",
])
def test_unrecognized_task_goes_to_agent(task):
    assert parse_search(task) is None


def test_concurrent_sources_do_not_duplicate(tmp_path):
    path = tmp_path/"db.sqlite3"
    def source(i):
        SkillStore(path).observe("search.youtube","Búsqueda en YouTube",
            {"search":recipe("browser_press_key",False)},"solo")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(source,range(12)))
    rows = SkillStore(path).list_current()
    assert len(rows)==1 and rows[0]["attempts"]==12 and rows[0]["state"]=="candidate"


def test_google_and_youtube_are_distinct(tmp_path):
    intent = parse_search("Busca en Google estrellas")
    assert intent.results("https://www.google.es/search?q=estrellas")
    assert not intent.results("https://www.google.com.ejemplo.com/search?q=estrellas")
    assert not intent.results("https://www.google.com/search?q=otra")
    assert intent.key != parse_search("Busca estrellas en YouTube").key


def test_replay_never_accepts_redirect_to_unrelated_host(env,monkeypatch):
    _, browser = env
    execute(TASK)
    monkeypatch.setattr(browser,"open",lambda url: {"url":"https://www.youtube.com.example.org/"})
    assert execute(TASK).startswith("Error:")
    assert browser.queries == ["jujalag"]


def test_explicit_validation_does_not_run_unsafe_task(env):
    model, browser = env
    assert execute("Borra el historial de Chrome",True,"validate").startswith("Error:")
    assert model.calls == 0 and not browser.queries


def test_observed_submit_button_can_be_replayed(env,monkeypatch):
    from core.search_skills import from_trace, replay
    _,browser=env
    original=browser.snapshot
    def with_button():
        page=original()
        page["elements"].append({"search_submit":True,"ref":"button"})
        return page
    def click(ref):
        assert ref=="button"
        browser.url=HOME+"results?search_query="+quote_plus(browser.queries[-1])
        return {"target":{"search_submit":True},"url":browser.url}
    monkeypatch.setattr(browser,"snapshot",with_button)
    monkeypatch.setattr(browser,"click",click)
    results=HOME+"results?search_query=jujalag"
    def event(name,**kwargs):
        return ToolMessage(name=name,tool_call_id=name,content=json.dumps({"ok":True,**kwargs}))
    intent=parse_search("Busca en YouTube jujalag")
    messages=[event("browser_open",url=HOME),
              event("browser_type",ref="old",value="jujalag",url=HOME,target={"search_field":True}),
              event("browser_click",url=results,target={"search_submit":True}),
              event("browser_snapshot",url=results)]
    stored=from_trace(intent,messages)["search"]
    assert stored["steps"][3]=="browser_click"
    assert "Búsqueda" in replay(parse_search("Busca en YouTube python"),stored,{})
    assert browser.queries==["python"]
