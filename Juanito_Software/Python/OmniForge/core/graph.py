"""
AgentCore — grafo LangGraph.
_build_agent_graph() es el constructor genérico que usan los agentes especializados.
build_graph()        es el wrapper que construye OmniForge con todas las tools.

Mejoras arquitectónicas aplicadas:
  - Provider fallback chain (Hermes): si el LLM primario falla, intenta el siguiente.
  - Sandwich compression (Hermes): comprime mensajes del medio preservando cabeza + cola.
  - Sequential tool node (propio): evita ejecución paralela de tools en Ollama.
"""
from typing import Literal
import json
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import StateGraph, END
from langgraph.graph.message import RemoveMessage
from langchain_core.runnables import RunnableConfig
from core.browser_contract import BROWSER_PROMPT, select_profile, verify_browser
from core.browser_context import browser_messages, is_context_error

from core.state import AgentState
from core.learned_trace import capture_step
from core import generalized_program
from config import OmniForgeConfig
from core.tool_policy import PathOutsideScope, authorize, tools_for_policy
from core.projects import workspace_instruction
from core.task_control import check_cancelled


OMNIFORGE_PROMPT = """You are OmniForge, an autonomous agent that fully controls a PC.
Your capabilities:
- Execute code in Python, shell, JavaScript, and other languages
- Navigate the web via an automated browser
- Read, write, and manage files on the local filesystem
- Control the screen: take screenshots, click, type, press keys, scroll

Rules:
- Always use tools to act — never guess outputs, file contents, or screen state.
- After taking a screenshot, describe what you see before deciding what to do next.
- If a tool returns an error, analyze it and retry with a corrected approach (max {max_retries} retries).
- When the task is fully complete, respond with a concise summary and stop calling tools.
- Prefer targeted tool calls over broad ones.
- Do not explain what you are about to do — just do it.
"""

# Cuántas palabras aproximadas caben en un mensaje antes de comprimir el historial.
# 0 = sin compresión. Ajustar según el context window del modelo.
_COMPRESS_AFTER_MESSAGES = 40   # umbral: número de mensajes en el historial
_COMPRESS_PROTECT_TAIL = 6      # preservar siempre los últimos N mensajes


def _build_agent_graph(
    config: OmniForgeConfig,
    tools: list,
    system_prompt: str,
    required_action_tools: frozenset | None = None,
    sequential_tools: bool = False,
    profile: str = "general",
    *,
    checkpointer=None,
):
    """
    Constructor genérico — crea un CompiledGraph con las tools y el prompt dados.

    required_action_tools: el agente no puede declarar done hasta haber llamado
      al menos una de estas tools (anti-hallucination).
    sequential_tools: si True, usa un nodo secuencial propio en lugar de ToolNode
      para garantizar ejecución ordenada independientemente del provider.
    """
    from core.llm import build_llm, build_llm_list
    agent_config = config
    available = tools_for_policy(config, tools)
    available_names = {tool.name for tool in available}

    # ── LLM principal + fallbacks (Hermes pattern) ────────────────────────────
    llm_chain = build_llm_list(config)   # [primario, fallback1, fallback2, ...]
    llm = llm_chain[0]

    bind_kwargs = {}
    if sequential_tools and config.llm.provider.lower() != "ollama":
        bind_kwargs["parallel_tool_calls"] = False

    def _bind(base_llm):
        if not available:
            return base_llm
        try:
            return base_llm.bind_tools(available, **bind_kwargs)
        except TypeError:
            return base_llm.bind_tools(available)

    llm_with_tools = _bind(llm)
    fallback_llms_with_tools = [_bind(fb) for fb in llm_chain[1:]]

    # All tool invocations are ordered and their real results reach the model.
    _tool_map = {t.name: t for t in tools}

    def tool_node(state: AgentState, config: RunnableConfig) -> dict:
        last = state["messages"][-1]
        results = []
        trace = []
        required = state.get("procedure_required")
        used = sum(step.get("dispatched", False) for step in state.get("action_trace", []))
        path_blocked = False
        for i, tc in enumerate(getattr(last, "tool_calls", []) or []):
            name = tc.get("name", "")
            fn = _tool_map.get(name)
            dispatched = False
            evidence = None
            if path_blocked:
                content = "ERROR: llamada omitida hasta corregir la ruta del paso anterior."
            elif i and profile == "browser":
                content = "ERROR: browser actions must be requested one at a time; observe the previous result first."
            elif required is not None and (used >= len(required) or required[used] != name):
                content = "ERROR: la herramienta no corresponde al paso pendiente de la skill explícita."
            elif fn is None:
                content = f"ERROR: herramienta '{name}' no encontrada."
            else:
                args = tc.get("args", {})
                try:
                    authorize(agent_config, name, args, "grafo")
                except PathOutsideScope as exc:
                    path_blocked = True
                    content = (
                        f"ERROR: {exc} La herramienta no se ejecutó. "
                        "Si la petición apunta a la carpeta de trabajo, usa una ruta relativa. "
                        "Para un archivo en esa carpeta, pasa solo su nombre con extensión. "
                        "Si el destino pedido está fuera del ámbito, informa del límite."
                    )
                else:
                    try:
                        before = generalized_program.prepare(agent_config, name, args)
                        dispatched = True
                        used += 1
                        value = fn.invoke(args, config=config)
                        content = str(getattr(value, "content", value))
                        evidence = generalized_program.verify(agent_config, name, args, content, before)
                    except Exception as e:
                        content = f"ERROR en {name}: {type(e).__name__}: {e}"
            results.append(ToolMessage(content=content, tool_call_id=tc.get("id") or f"invalid-{i}", name=name))
            step = capture_step(name,tc.get("args",{}),content,dispatched)
            if evidence is not None:
                step["program_evidence"] = evidence
            trace.append(step)
        return {"messages": results,"action_trace":trace}

    instruction = workspace_instruction(config)
    if len(available) != len(tools):
        names = ", ".join(sorted(available_names)) or "ninguna"
        instruction += f"\nHerramientas disponibles según la política activa: {names}. Usa solo esas herramientas."
    system_message = SystemMessage(content=system_prompt + instruction)

    # ── Nodos ─────────────────────────────────────────────────────────────────

    def reason(state: AgentState) -> AgentState:
        nonlocal llm_with_tools
        check_cancelled()
        required = state.get("procedure_required")
        prior = [n for n in state.get("procedure_tools",[]) if n in available_names][:30]
        prompt = system_message
        if required is not None:
            used = sum(step.get("dispatched", False) for step in state.get("action_trace", []))
            remaining = required[used:]
            instruction = ("Ejecuta únicamente los pasos pendientes de la skill explícita, en este orden: "
                           + " → ".join(remaining)) if remaining else "La secuencia terminó. Resume el resultado."
            prompt = SystemMessage(content=system_message.content + "\n" + instruction)
        elif prior:
            prompt = SystemMessage(content=system_message.content +
                "\nPreviously confirmed tool sequence for the same task (advisory only): " +
                " -> ".join(prior) +
                ". Use fresh arguments from the current task; observe results, adapt and avoid repeating unsafe actions.")
        messages_for_llm = (browser_messages(prompt, state) if profile == "browser"
                            else [prompt, *state.get("conversation", []), *state["messages"]])

        # Hermes pattern: proba el LLM primario y luego cada fallback en orden.
        last_err: Exception | None = None
        for attempt in [llm_with_tools] + fallback_llms_with_tools:
            try:
                response: AIMessage = attempt.invoke(messages_for_llm)
                return {
                    "messages": [response],
                    "iteration": state["iteration"] + 1,
                    "last_tool_result": None,
                }
            except Exception as e:
                if profile == "browser" and is_context_error(e):
                    # Retry only inference once with a smaller projection, never
                    # repeat a browser action or restart a successful search.
                    if config.agent.verbose:
                        print("  [Context] Límite del modelo: reintentando con observación reducida.")
                    try:
                        response = attempt.invoke(browser_messages(prompt, state, tight=True))
                        return {"messages": [response], "iteration": state["iteration"] + 1,
                                "last_tool_result": None}
                    except Exception as compact_error:
                        last_err = compact_error
                        continue
                if available and "parallel_tool_calls" in str(e):
                    # Provider rechaza el param en runtime — reconstruir sin él y persistir
                    llm_with_tools = llm.bind_tools(available)
                    try:
                        response = llm_with_tools.invoke(messages_for_llm)
                        return {
                            "messages": [response],
                            "iteration": state["iteration"] + 1,
                            "last_tool_result": None,
                        }
                    except Exception as e2:
                        last_err = e2
                        continue
                last_err = e
                continue  # probar siguiente fallback

        raise last_err  # todos los providers fallaron

    def compress(state: AgentState) -> dict:
        """
        Sandwich compression (Hermes pattern):
        preserva el primer mensaje (contexto de tarea) + los últimos N,
        y resume el bloque intermedio con el LLM más barato disponible.

        IMPORTANTE: AgentState.messages usa add_messages (append-only).
        Para eliminar mensajes usamos RemoveMessage(id=...) — LangGraph los borra
        antes de añadir los nuevos. La cabeza y la cola se conservan intactas;
        solo el bloque intermedio se reemplaza por el resumen.
        """
        msgs = list(state["messages"])
        if len(msgs) <= _COMPRESS_PROTECT_TAIL + 1:
            return {}

        middle = msgs[1:-_COMPRESS_PROTECT_TAIL]   # excluye head[0] y tail[-N:]

        if not middle:
            return {}

        middle_text = "\n".join(
            f"[{type(m).__name__}] {getattr(m, 'content', '')!s:.300}"
            for m in middle
        )
        summary_prompt = (
            "Summarize the following agent conversation steps into 3-5 bullet points. "
            "Keep key findings, tool results, and decisions. Be factual and brief.\n\n"
            + middle_text
        )
        try:
            summary_resp = llm.invoke([HumanMessage(content=summary_prompt)])
            summary_content = getattr(summary_resp, "content", str(summary_resp))
            summary_msg = HumanMessage(content=f"[COMPRESSED HISTORY]\n{summary_content}")
            # Eliminar mensajes intermedios por ID; el summary queda justo después de head.
            # add_messages procesa primero los RemoveMessage y luego hace append del summary.
            to_remove = [RemoveMessage(id=m.id) for m in middle if getattr(m, "id", None)]
            if not to_remove:
                return {}   # mensajes sin ID — compresión no posible
            return {"messages": to_remove + [summary_msg]}
        except Exception:
            return {}   # si falla la compresión, continuar sin ella

    def should_compress(state: AgentState) -> Literal["compress", "reason"]:
        if (
            profile != "browser" and _COMPRESS_AFTER_MESSAGES > 0
            and len(state["messages"]) > _COMPRESS_AFTER_MESSAGES
        ):
            return "compress"
        return "reason"

    def _action_tool_called(messages: list) -> bool:
        if not required_action_tools:
            return True
        return any(isinstance(m, ToolMessage) and m.name in required_action_tools
                   and not str(m.content).startswith("ERROR") for m in messages)

    def check(state: AgentState):
        if profile == "browser":
            return verify_browser(state["task"], state["messages"])
        if "conversation" in state and not state.get("action_trace"):
            return "unverified", "Respuesta de conversación sin acciones verificadas."
        if not _action_tool_called(state["messages"]):
            return "failed", "Falta una acción requerida que haya tenido éxito."
        # Generic goals require dedicated validators; no claim of verified success.
        return "unverified", "No hay un validador objetivo específico para esta tarea."

    def _text(message):
        content = getattr(message, "content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return " ".join(x if isinstance(x,str) else x.get("text","")
                            for x in content if isinstance(x,(str,dict))).strip()
        return ""

    def route(state: AgentState) -> Literal["tools", "remind", "finish"]:
        last = state["messages"][-1]
        if state["error_count"] >= config.agent.max_retries:
            return "finish"
        if getattr(last, "tool_calls", None):
            return "tools"
        verdict, _ = check(state)
        if verdict == "verified":
            return "finish"
        if state["iteration"] >= config.agent.max_iterations:
            return "finish"
        if getattr(last, "invalid_tool_calls", None) or not _text(last) or verdict == "failed":
            return "remind"
        return "finish"

    def remind(state: AgentState) -> dict:
        _, why = check(state)
        return {"messages": [HumanMessage(content=(
            "The task is not verified. Do not stop or repeat blind actions. "
            f"Missing evidence: {why}. If a tool call was invalid or your answer was empty, "
            "make one valid tool call using the available schema. Observe the actual result."
        ))], "error_count": state["error_count"] + 1}

    def handle_tool_error(state: AgentState) -> AgentState:
        batch = []
        for msg in reversed(state["messages"]):
            if not isinstance(msg, ToolMessage):
                break
            batch.append(msg)
        failed = any(str(m.content).startswith("ERROR") for m in batch)
        return {"last_tool_result": str(state["messages"][-1].content),
                "error_count": state["error_count"] + 1 if failed else 0}

    def after_tools(state: AgentState) -> Literal["compress", "reason", "finish"]:
        verdict, _ = check(state)
        if (verdict == "verified" and "Reproducción verificada:" in check(state)[1]) or state["iteration"] >= config.agent.max_iterations or state["error_count"] >= config.agent.max_retries:
            return "finish"
        return should_compress(state)

    def after_remind(state: AgentState) -> Literal["reason", "finish"]:
        if state["error_count"] >= config.agent.max_retries or state["iteration"] >= config.agent.max_iterations:
            return "finish"
        return "reason"

    def finish(state: AgentState) -> dict:
        verdict, why = check(state)
        last = state["messages"][-1]
        final_text = _text(last) if isinstance(last, AIMessage) and not getattr(last, "tool_calls", None) else ""
        if verdict == "verified":
            return {"status": "done", "messages": [AIMessage(content=why + ("\n" + final_text if final_text else ""))]}
        if verdict == "failed" or not final_text:
            reason = why if verdict == "failed" else "El modelo terminó sin respuesta final válida."
            last_error = next((str(m.content) for m in reversed(state["messages"])
                               if isinstance(m,ToolMessage) and str(m.content).startswith("ERROR")),None)
            if last_error:
                reason += "\nÚltimo error de herramienta: " + last_error[:500]
            return {"status": "error", "messages": [AIMessage(content=f"Error: {reason}")]}
        return {"status": "unverified", "messages": [AIMessage(content=f"Resultado no verificado: {why}\n{final_text}")]}

    # ── Construcción del grafo ─────────────────────────────────────────────────
    graph = StateGraph(AgentState)
    graph.add_node("reason", reason)
    graph.add_node("compress", compress)
    graph.add_node("tools", tool_node)
    graph.add_node("post_tools", handle_tool_error)
    graph.add_node("remind", remind)
    graph.add_node("finish", finish)

    graph.set_entry_point("reason")
    graph.add_conditional_edges("reason", route, {
        "tools": "tools",
        "remind": "remind",
        "finish": "finish",
    })
    graph.add_edge("tools", "post_tools")
    # Después de cada ciclo de tools: comprimir si el historial es largo
    graph.add_conditional_edges("post_tools", after_tools, {
        "compress": "compress",
        "reason": "reason",
        "finish": "finish",
    })
    graph.add_edge("compress", "reason")
    graph.add_conditional_edges("remind", after_remind, {"reason": "reason", "finish": "finish"})
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def build_graph(config: OmniForgeConfig, profile: str = "general", *, checkpointer=None):
    """Build the focused solo graph. Mixed tasks retain broad tool access."""
    from tools import ALL_TOOLS, BROWSER_TOOLS
    from core.agents import REGISTRY, add_skill_tools
    if profile == "browser":
        tools, prompt = BROWSER_TOOLS, BROWSER_PROMPT
    elif profile == "desktop":
        entry = REGISTRY["pc_controller"]
        tools, prompt = entry["tools"], entry["system_prompt"]
    elif profile == "coder":
        entry = REGISTRY["coder"]
        tools, prompt = entry["tools"], entry["system_prompt"]
    else:
        tools = ALL_TOOLS
        prompt = OMNIFORGE_PROMPT.format(max_retries=config.agent.max_retries) + "\nFor web actions prefer structured browser tools, not screen coordinates."
    if profile in ("general", "coder"):
        tools, prompt = add_skill_tools(tools, prompt, "coder")
    return _build_agent_graph(config, tools, prompt,
        required_action_tools=REGISTRY["pc_controller"]["required_action_tools"] if profile == "desktop" else None,
        sequential_tools=True, profile=profile, checkpointer=checkpointer)
