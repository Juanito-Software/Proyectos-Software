"""Opt-in real Chromium integration against a local site. No external website or LLM.
Set OMNIFORGE_BROWSER_TEST=1 and optionally OMNIFORGE_TEST_CHROMIUM.
"""
import json
import os
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import pytest
from langchain_core.messages import AIMessage, ToolMessage

pytestmark = pytest.mark.skipif(os.getenv("OMNIFORGE_BROWSER_TEST") != "1", reason="opt-in browser integration")

@pytest.fixture
def local_site(tmp_path):
    pytest.importorskip("playwright")
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed for a silent local video fixture")
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=160x90:r=15",
        "-t","12","-an","-c:v","libvpx","-y",str(tmp_path/"clip.webm")],check=True)
    (tmp_path/"index.html").write_text('<form action="/results.html"><input aria-label="Search" name="q"><button>Search</button></form>')
    (tmp_path/"results.html").write_text('<main><a data-video-result href="/first.html">First video</a><a data-video-result href="/second.html">Second video</a></main>')
    (tmp_path/"first.html").write_text('<title>First video</title><video src="/clip.webm" autoplay muted controls width="320" height="180"></video>')
    (tmp_path/"second.html").write_text('<title>Second video</title>')
    httpd=ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory=str(tmp_path)))
    thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown();httpd.server_close();thread.join()

class ScriptedModel:
    """Fake LLM consumes actual tool results; never supplies success evidence itself."""
    def __init__(self,url): self.url=url
    def bind_tools(self,tools,**kwargs): return self
    def invoke(self,messages):
        events=[(m.name,json.loads(m.content)) for m in messages if isinstance(m,ToolMessage) and not m.content.startswith("ERROR")]
        if not events: name,args="browser_open",{"url":self.url}
        else:
            tool,data=events[-1]
            if tool=="browser_open": name,args="browser_snapshot",{}
            elif tool=="browser_snapshot" and data.get("first_video"):
                name,args="browser_click",{"ref":data["first_video"]["ref"]}
            elif tool=="browser_snapshot":
                elem=next(x for x in data["elements"] if x.get("editable"))
                name,args="browser_type",{"ref":elem["ref"],"text":"alpha"}
            elif tool=="browser_type": name,args="browser_press_key",{"ref":data["ref"],"key":"Enter"}
            elif tool=="browser_press_key": name,args="browser_snapshot",{}
            elif tool=="browser_click": name,args="browser_wait",{"milliseconds":500}
            elif tool=="browser_wait": name,args="browser_media_status",{}
            else: return AIMessage(content="Terminado")
        return AIMessage(content="",tool_calls=[{"name":name,"args":args,"id":f"call-{len(events)}"}])

@pytest.mark.parametrize("solo",[True,False])
def test_real_browser_with_scripted_model(local_site,monkeypatch,solo):
    from config import CONFIG
    import core.llm
    from core.graph import build_graph
    from core.planner import build_planner_graph
    from main import _build_agent_initial_state,_build_planner_initial_state
    from tools.browser import close_browser_session
    fake=ScriptedModel(local_site+"/index.html")
    monkeypatch.setattr(core.llm,"build_llm",lambda cfg:fake)
    monkeypatch.setattr(core.llm,"build_llm_list",lambda cfg:[fake])
    monkeypatch.setattr(CONFIG.tools,"browser_headless",True)
    monkeypatch.setattr(CONFIG.tools,"browser_executable_path",os.getenv("OMNIFORGE_TEST_CHROMIUM") or shutil.which("chromium"))
    task=f"Abre navegador en {local_site}, busca alpha, reproduce el primer vídeo."
    try:
        graph=build_graph(CONFIG,"browser") if solo else build_planner_graph(CONFIG)
        initial=_build_agent_initial_state(task) if solo else _build_planner_initial_state(task)
        result=graph.invoke(initial,config={"recursion_limit":100})
        assert result["status"]=="done",result["messages"][-1].content
        assert "Reproducción verificada" in result["messages"][-1].content
        assert "/first.html" in result["messages"][-1].content
    finally:
        close_browser_session()
