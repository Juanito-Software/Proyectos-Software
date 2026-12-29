"""
Estados del sistema — fuente única de verdad para LangGraph.
LangGraph es el ÚNICO responsable de mutar estos estados.
"""
from operator import add
from typing import Annotated, Optional
from typing_extensions import TypedDict, NotRequired
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """Estado de un agente especializado (hoja del árbol de agentes)."""
    messages: Annotated[list, add_messages]     # historial — append-only
    last_tool_result: Optional[str]
    iteration: int
    task: str
    status: Optional[str]
    error_count: int
    action_trace: Annotated[list[dict], add]
    procedure_tools: NotRequired[list[str]]
    procedure_required: NotRequired[list[str]]
    conversation: NotRequired[list]


class PlannerState(TypedDict):
    conversation: NotRequired[list]
    procedure_trace: NotRequired[list]
    action_trace: Annotated[list[dict], add]
    procedure_tools: NotRequired[list[str]]
    procedure_required: NotRequired[list[str]]
    """Estado del Planner (raíz del árbol de agentes)."""
    messages: Annotated[list, add_messages]     # respuesta final al usuario
    task: str                                   # tarea original — inmutable
    plan: list[dict]                            # [{agent, subtask}, ...]
    plan_step: int                              # índice del paso en curso
    results: Annotated[list[str], add]          # resultados acumulados de cada agente
    status: Optional[str]
    iteration: int
