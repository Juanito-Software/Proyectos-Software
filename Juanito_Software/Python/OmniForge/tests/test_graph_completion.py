from langchain_core.messages import AIMessage
from core.graph import build_graph
from main import _build_agent_initial_state
from config import OmniForgeConfig

class EmptyModel:
    def bind_tools(self,tools,**kwargs): return self
    def invoke(self,messages): return AIMessage(content="")

def test_empty_response_is_an_error_not_success(monkeypatch):
    import core.llm
    monkeypatch.setattr(core.llm,"build_llm_list",lambda cfg:[EmptyModel()])
    cfg=OmniForgeConfig()
    graph=build_graph(cfg,"browser")
    state=graph.invoke(_build_agent_initial_state("Abre Chrome y busca prueba"),config={"recursion_limit":50})
    assert state["status"]=="error"
    assert state["messages"][-1].content.startswith("Error:")
    assert 1 <= state["iteration"] <= cfg.agent.max_iterations

def test_invalid_tool_is_not_success(monkeypatch):
    import core.llm
    class Bad(EmptyModel):
        def invoke(self,messages):
            return AIMessage(content="",tool_calls=[{"name":"nonexistent","args":{},"id":"bad"}])
    monkeypatch.setattr(core.llm,"build_llm_list",lambda cfg:[Bad()])
    cfg=OmniForgeConfig()
    state=build_graph(cfg,"browser").invoke(_build_agent_initial_state("Abre Chrome y busca prueba"),config={"recursion_limit":50})
    assert state["status"]=="error"
