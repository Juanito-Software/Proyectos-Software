"""Both real LangGraph paths with a deterministic fake browser and model."""
from tests.test_browser_integration import ScriptedModel
import pytest

class FakeBrowser:
    active=False
    def __init__(self,**kwargs): self.phase=0; self.text=""
    def open(self,url):
        self.active=True;self.url=url;return {"url":url,"title":"Home"}
    def snapshot(self):
        if self.phase==0:
            return {"url":self.url,"elements":[{"ref":"search","editable":True}],"first_video":None}
        return {"url":self.url,"elements":[{"ref":"first","href":"http://example.test/first.html","media_result":True}],
                "first_video":{"ref":"first","href":"http://example.test/first.html","name":"First"}}
    def type_text(self,ref,text):
        assert ref=="search" and self.phase==0
        self.text=text
        return {"ref":ref,"value":text,"url":self.url}
    def press_key(self,ref,key):
        assert ref=="search" and key=="Enter" and self.text=="alpha"
        self.phase=1;self.url="http://example.test/results?q=alpha"
        return {"ref":ref,"key":key,"url":self.url}
    def click(self,ref):
        assert ref=="first" and self.phase==1
        self.phase=2;self.url="http://example.test/first.html"
        return {"url":self.url,"target":{"href":self.url,"media_result":True}}
    def wait(self,milliseconds): return {"url":self.url}
    def media_status(self):
        assert self.phase==2
        return {"url":self.url,"title":"First","playing":True,"start_time":1,"end_time":2.2}
    def close(self): self.active=False;return {"closed":True}

@pytest.mark.parametrize("solo",[True,False])
def test_modes_end_to_end_with_fake_browser(monkeypatch,solo):
    from config import CONFIG
    import core.llm
    import tools.browser as browser
    from core.graph import build_graph
    from core.planner import build_planner_graph
    from main import _build_agent_initial_state,_build_planner_initial_state
    fake=ScriptedModel("http://example.test/")
    monkeypatch.setattr(core.llm,"build_llm",lambda cfg:fake)
    monkeypatch.setattr(core.llm,"build_llm_list",lambda cfg:[fake])
    monkeypatch.setattr(browser,"BrowserSession",FakeBrowser)
    task="Abre navegador en http://example.test, busca alpha, reproduce el primer vídeo."
    try:
        g=build_graph(CONFIG,"browser") if solo else build_planner_graph(CONFIG)
        initial=_build_agent_initial_state(task) if solo else _build_planner_initial_state(task)
        result=g.invoke(initial,config={"recursion_limit":100})
        assert result["status"]=="done",result["messages"][-1].content
        assert "Reproducción verificada" in result["messages"][-1].content
        assert "/first.html" in result["messages"][-1].content
    finally:
        browser.close_browser_session()


@pytest.mark.parametrize("solo", [True, False])
def test_large_dom_context_error_retries_inference_not_actions(monkeypatch, solo):
    """Simulate a provider 400 after search results, with both real graph entry points."""
    import json
    from langchain_core.messages import ToolMessage
    from config import CONFIG
    import core.llm
    import tools.browser as browser
    from core.graph import build_graph
    from core.planner import build_planner_graph
    from main import _build_agent_initial_state,_build_planner_initial_state

    counts={"open":0,"type":0,"press":0,"click":0,"overflow":0}
    class LargeBrowser(FakeBrowser):
        def open(self,url):
            counts["open"]+=1
            return super().open(url)
        def type_text(self,ref,text):
            counts["type"]+=1
            return super().type_text(ref,text)
        def press_key(self,ref,key):
            counts["press"]+=1
            return super().press_key(ref,key)
        def click(self,ref):
            counts["click"]+=1
            return super().click(ref)
        def snapshot(self):
            data=super().snapshot()
            data["text"]="x"*15000
            data["elements"] += [{"ref":f"other{i}","name":"x"*300,"href":"http://example.test/"+"y"*300} for i in range(100)]
            return data
    class TinyContext(ScriptedModel):
        def invoke(self,messages):
            assert sum(len(str(m.content)) for m in messages) < 6000
            latest=next((m for m in reversed(messages) if isinstance(m,ToolMessage)),None)
            if latest and latest.name=="browser_snapshot" and json.loads(latest.content).get("first_video"):
                if not counts["overflow"]:
                    counts["overflow"]+=1
                    raise RuntimeError("the prompt is longer than the context length currently available to the model (status code: 400)")
                assert len(latest.content)<900
            return super().invoke(messages)
    fake=TinyContext("http://example.test/")
    monkeypatch.setattr(core.llm,"build_llm",lambda cfg:fake)
    monkeypatch.setattr(core.llm,"build_llm_list",lambda cfg:[fake])
    monkeypatch.setattr(browser,"BrowserSession",LargeBrowser)
    task="Abre navegador en http://example.test, escribe alpha en el buscador, reproduce el primer vídeo."
    try:
        g=build_graph(CONFIG,"browser") if solo else build_planner_graph(CONFIG)
        initial=_build_agent_initial_state(task) if solo else _build_planner_initial_state(task)
        result=g.invoke(initial,config={"recursion_limit":100})
        assert result["status"]=="done",result["messages"][-1].content
        assert counts=={"open":1,"type":1,"press":1,"click":1,"overflow":1}
    finally:
        browser.close_browser_session()
