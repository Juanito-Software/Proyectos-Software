"""Capture actual tool calls independently of the model's conversation history."""
import hashlib
import json
import re
import unicodedata

# Only bounded, non-payload metadata is persisted. Text, commands, URLs,
# paths, screenshots, clipboard and arbitrary plugin values become parameters.
_ENUM = {"button": {"left","right","middle"},
         "language": {"python","shell","bash","powershell","javascript","js","cmd"},
         "key": {"enter","esc","escape","tab","ctrl+l","ctrl+a","ctrl+c","ctrl+v"},
         "format": {"zip","tar","json","csv","txt"}}


def capture_step(name, args, content, dispatched=True):
    params = {}
    if isinstance(args, dict):
        for key, value in args.items():
            if not isinstance(key,str) or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,80}",key):
                continue
            entry = {"type":type(value).__name__}
            if isinstance(value,str) and value.lower() in _ENUM.get(key,set()):
                entry["value"] = value.lower()
            elif key in ("seconds","milliseconds","interval","timeout") and type(value) in (int,float) and 0 <= value <= 3600:
                entry["value"] = value
            else:
                entry["parameter"] = key
            params[key] = entry
    failed = bool(re.match(r"\s*(ERROR\b|\[ERROR\]|Traceback\b)",str(content),re.I))
    if isinstance(content,str) and content.lstrip().startswith("{"):
        try:
            body=json.loads(content)
            failed = failed or (isinstance(body,dict) and body.get("ok") is False)
        except ValueError:
            pass
    safe_name = name if isinstance(name,str) and re.fullmatch(r"[a-zA-Z0-9_\-]{1,100}",name) else "unknown_tool"
    return {"tool":safe_name,"arguments":params,"dispatched":dispatched,
            "result":"error" if failed or not dispatched else "returned"}


def task_key(task):
    # Keep case and internal whitespace: commands, paths and quoted text may
    # depend on both. Canonical Unicode and outer whitespace are immaterial.
    value = unicodedata.normalize("NFC",task.strip())
    return "learned."+hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def trace_title(steps):
    names = list(dict.fromkeys(step["tool"] for step in steps))
    return "Procedimiento: "+" → ".join(names[:4])+(" …" if len(names)>4 else "")


def learn_trace(store, task, state, mode, intent=None, embedding=None):
    from core.skill_intents import describe, admin_request
    if admin_request(task):
        return None
    if state.get("status") not in ("done","unverified"):
        return None
    messages = state.get("messages") or []
    content = getattr(messages[-1],"content",None) if messages else None
    if not isinstance(content,str) or not content.strip() or content.lstrip().startswith("Error:"):
        return None
    trace = state.get("action_trace") or []
    if not trace or not any(step["result"]=="returned" and step.get("dispatched",False) for step in trace):
        return None
    key = task_key(task)
    filtered_trace = [{key: value for key, value in action.items() if key != "program_evidence"}
                      for action in trace]
    recipe = {"schema":2,"kind":"observed_trace","steps":filtered_trace,
              "execution":"guided_only"}
    outcome = "verified" if state["status"]=="done" else "unverified"
    intent = intent or describe(task,trace)
    row = store.observe_trace(key,intent.title,recipe,mode,outcome,intent,embedding)
    key = row["skill"]
    label = "éxito verificado" if outcome=="verified" else "pendiente de confirmar resultado"
    print(f"[Skill] {store.title(key)} ({key}) | v{row['version']} | {label}")
    if outcome=="unverified":
        print(f"[Skill] Si la tarea se completó correctamente: python main.py --confirmar-skill {key}")
    return row

def guidance(store, task, intent=None, embedding=None):
    from core.skill_intents import describe
    intent = intent or describe(task)
    key = store.resolve_trace(task_key(task),intent.family,embedding)
    row = store.get(key,"trace")
    if row is None or row["state"]!="active":
        return []
    recipe = json.loads(row["recipe"])
    if recipe.get("kind")!="observed_trace" or recipe.get("schema")!=2:
        return []
    return [step["tool"] for step in recipe["steps"] if step.get("dispatched")
            and step.get("result")=="returned"][:30]
