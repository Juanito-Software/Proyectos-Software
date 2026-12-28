"""Regression: large DOM output must not overflow local Qwen context."""
import json
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from core.browser_context import browser_messages, compact_result
from core.browser_contract import verify_browser

def snapshot(first=True):
    return {"ok":True,"url":"https://www.youtube.com/results?search_query=jujalag",
            "text":"x"*20000,"elements":[{"ref":f"link{i}","href":"https://example.test/"+"x"*200,
                                        "name":"arbitrary link "*40} for i in range(120)] +
                         [{"ref":"search","editable":True,"name":"Search"}],
            "first_video":{"ref":"video","href":"https://www.youtube.com/watch?v=first","name":"First video"} if first else None}

def test_compact_snapshot_keeps_essential_refs():
    compact = compact_result(json.dumps(snapshot()), budget=700)
    assert len(compact) <= 725
    result=json.loads(compact)
    assert result["first_video"]["ref"]=="video"
    assert any(e.get("ref")=="search" for e in result["elements"])
    assert result["truncated"]

def test_projection_preserves_graph_state_and_tool_message_pairs():
    original = HumanMessage(content="Old memory " + "x"*30000)
    messages=[original]
    for i in range(12):
        messages.extend([AIMessage(content="thought "*500,tool_calls=[{
            "name":"browser_snapshot","args":{},"id":f"call-{i}"}]),
            ToolMessage(content=json.dumps(snapshot()),name="browser_snapshot",tool_call_id=f"call-{i}")])
    state={"task":"Busca jujalag y reproduce el primer vídeo", "messages":messages}
    original_content=messages[-1].content
    outgoing=browser_messages(SystemMessage(content="Browser"),state)
    tight=browser_messages(SystemMessage(content="Browser"),state,tight=True)
    assert len(outgoing)<=6 and len(tight)<=4
    assert "Old memory" not in str(outgoing)
    assert "thought thought" not in str(outgoing)
    assert len(str(tight))<len(str(outgoing))
    assert messages[-1].content==original_content
    for new in (outgoing,tight):
        for i,m in enumerate(new):
            if isinstance(m,ToolMessage):
                assert m.tool_call_id==new[i-1].tool_calls[0]["id"]
    assert json.loads(tight[-1].content)["first_video"]["ref"]=="video"
    assert verify_browser(state["task"], state["messages"])[0]!="verified"


def test_snapshot_filter_and_page_keep_actual_first_video_ref(monkeypatch):
    from tools.browser_engine import BrowserSession
    class Handle:
        def __init__(self, value): self.value = value
        def evaluate(self, _): return self.value
    def element(name, **kwargs):
        return Handle({"name": name, "tag": "a", "type": "", "role": "", "href": "",
                       "editable": False, "media_result": False, **kwargs})
    items = [element(f"menu {i}") for i in range(45)]
    items += [element("First video", href="https://www.youtube.com/watch?v=first", media_result=True),
              element("Second video", href="https://www.youtube.com/watch?v=second", media_result=True),
              element("Search", tag="input", editable=True)]
    class Locator:
        def element_handles(self): return items
        def inner_text(self, **kw): return "Results"
    class Page:
        url="https://www.youtube.com/results?search_query=jujalag"
        def title(self): return "YouTube"
        def locator(self, _): return Locator()
    session=BrowserSession()
    monkeypatch.setattr(session, "_require", lambda: Page())
    session._page=Page()
    result=session.snapshot()
    assert result["elements"][0]["name"]=="Search"
    assert result["first_video"]["href"].endswith("v=first")
    ref=result["first_video"]["ref"]
    assert session._element(ref)[1]["name"]=="First video"
    narrowed=session.snapshot(query="second")
    assert len(narrowed["elements"])==1
    assert narrowed["elements"][0]["name"]=="Second video"
    assert narrowed["first_video"]["href"].endswith("v=first")
    assert ref not in session._refs
