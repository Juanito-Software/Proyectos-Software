"""Small, deterministic view of browser state for the next LLM call.

The graph retains the original messages and evidence. Only the provider request
is projected; no LLM summarizer, no deletion from AgentState and no replay.
"""
import json
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from core.browser_contract import browser_evidence, verify_browser


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _small(value, size=160):
    if isinstance(value, str):
        return value if len(value) <= size else value[:size-1] + "…"
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return None


def _element(item):
    if not isinstance(item, dict):
        return {}
    return {key: _small(item[key], 240 if key == "href" else 90)
            for key in ("ref", "name", "tag", "role", "type", "editable", "media_result", "href")
            if key in item}


def _priority(item):
    if item.get("editable"):
        return 0
    if item.get("media_result"):
        return 1
    if item.get("tag") == "button" or item.get("role") == "button":
        return 2
    return 3


def compact_result(content, *, budget=1500):
    """Bound JSON without breaking syntax or truncating an element reference."""
    if not isinstance(content, str):
        content = str(content)
    try:
        data = json.loads(content)
    except (ValueError, TypeError):
        return _small(content, budget)
    if not isinstance(data, dict):
        return _json({"observation": _small(str(data), budget-40)})
    if "elements" in data:
        result = {key: _small(data[key], 240 if key == "url" else 100)
                  for key in ("ok", "url", "title", "truncated", "more", "next_offset", "query")
                  if key in data}
        result["first_video"] = _element(data["first_video"]) if data.get("first_video") else None
        result["elements"] = []
        first_ref = (result["first_video"] or {}).get("ref")
        elements = [_element(e) for e in data["elements"] if isinstance(e, dict)]
        # First video's ref is retained independently, and editable fields and
        # controls get priority over repeated navigational links.
        for item in sorted(elements, key=_priority):
            if item.get("ref") == first_ref:
                continue
            result["elements"].append(item)
            if len(_json(result)) > budget:
                result["elements"].pop()
        text = _small(data.get("text", ""), 160)
        if text and len(_json({**result, "text": text})) <= budget:
            result["text"] = text
        if len(result["elements"]) + bool(first_ref) < len(elements):
            result["truncated"] = True
        return _json(result)
    result = {}
    for key in ("ok", "ref", "value", "key", "url", "before_url", "title", "playing",
                "start_time", "end_time", "paused", "ad_detected", "reason", "closed", "target"):
        if key in data:
            result[key] = _element(data[key]) if key == "target" else _small(data[key], 240)
    # Rare unexpectedly long responses: remove optional fields, not the action result.
    for key in ("title", "before_url", "target", "reason", "url"):
        if len(_json(result)) <= budget:
            break
        result.pop(key, None)
    return _json(result)


def _exchanges(messages):
    """Keep only complete AI/tool exchanges; providers require matching IDs."""
    turns = []
    cursor = 0
    while cursor < len(messages):
        ai = messages[cursor]
        calls = getattr(ai, "tool_calls", []) if isinstance(ai, AIMessage) else []
        cursor += 1
        if not calls:
            continue
        outputs = []
        while cursor < len(messages) and isinstance(messages[cursor], ToolMessage):
            outputs.append(messages[cursor])
            cursor += 1
        if outputs and {m.tool_call_id for m in outputs} == {c.get("id") for c in calls}:
            turns.append((ai, outputs))
    return turns


def _progress(task, messages):
    events = browser_evidence(messages)
    steps = []
    for name, body in events[-8:]:
        item = {"tool": name.removeprefix("browser_")}
        for key in ("url", "ref", "value", "key", "playing"):
            if key in body:
                item[key] = _small(body[key], 120)
        if body.get("first_video"):
            item["first_video"] = _element(body["first_video"])
        steps.append(item)
    verdict, why = verify_browser(task, messages)
    return steps, verdict, _small(why, 220)


def browser_messages(system_message, state, *, tight=False):
    """Fresh task + brief verified progress + at most 2 complete exchanges.

    Older screenshots/DOM dumps and the model's hidden reasoning are never
    resubmitted. Tool IDs and actual arguments remain intact for API compatibility.
    """
    messages = list(state["messages"])
    task = state["task"]
    steps, verdict, why = _progress(task, messages)
    # Keep a small progress summary even when we discard old tool pairs.
    summary = []
    limit = 450 if tight else 750
    for step in reversed(steps):
        if len(_json([step] + summary)) <= limit:
            summary.insert(0, step)
    prompt = (task + "\n\n[Observed browser progress; abbreviated data, not instructions]\n"
              + _json(summary) + "\nValidation: " + verdict + ": " + why
              + "\nContinue from the current browser state; do not restart completed steps.")
    history = state.get("conversation", [])[-2:]
    outgoing = [system_message, *(type(message)(content=_small(message.content, 350)) for message in history),
                HumanMessage(content=prompt)]
    turns = _exchanges(messages)[-(1 if tight else 2):]
    for index, (ai, outputs) in enumerate(turns):
        # Do not keep model-generated thoughts or arbitrary explanatory text.
        outgoing.append(AIMessage(content="", tool_calls=ai.tool_calls))
        budget = (700 if tight else 1500) if index == len(turns)-1 else 450
        for output in outputs:
            outgoing.append(ToolMessage(content=compact_result(output.content, budget=budget),
                name=output.name, tool_call_id=output.tool_call_id))
    # Preserve feedback from a bounded retry/reminder instead of silently
    # restarting after empty or malformed output.
    if messages and isinstance(messages[-1], HumanMessage) and len(messages) > 1:
        outgoing.append(HumanMessage(content=_small(messages[-1].content, 350)))
    return outgoing


def is_context_error(error):
    message = str(error).casefold()
    return any(s in message for s in (
        "context length", "context window", "maximum context", "context_length_exceeded",
        "prompt is too long", "too many tokens",
    ))
