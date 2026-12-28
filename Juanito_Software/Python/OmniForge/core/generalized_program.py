"""Convierte secuencias de acciones comprobadas en procedimientos parametrizados."""

import hashlib
import json
import re
import secrets

from core import direct_skills
from core.skill_engine import BoundProgram, MAX_STEPS, REGISTRY

PREFIX = r"^\s*flujo\s+aprendido\s*:\s*"
_OBSERVATION_KEY = secrets.token_bytes(32)
_MAPPING = {"read_file": "file.read", "list_dir": "directory.list", "write_file": "file.create.content"}


def _token(value):
    return hashlib.blake2b(value.encode("utf-8"), key=_OBSERVATION_KEY, digest_size=16).hexdigest()


def prepare(config, name, args):
    """Obtiene la precondición de una acción antes de llamar a la herramienta."""
    if name not in _MAPPING or not isinstance(args, dict):
        return None
    expected = {"path", "content"} if name == "write_file" else {"path"}
    if set(args) != expected or any(
        not isinstance(value, str) or not 1 <= len(value) <= 120 or any(ord(char) < 32 for char in value)
        or not value.isprintable()
        for value in args.values()
    ):
        return None
    try:
        target = direct_skills._safe_target(config, args["path"])
        if name == "write_file" and target.exists():
            return None
    except (OSError, ValueError):
        return None
    return target


def verify(config, name, args, result, target):
    if target is None or result.startswith(("ERROR", "Error:")):
        return None
    try:
        if name == "write_file":
            expected = f"OK: Archivo escrito en {args['path']} ({len(args['content'])} caracteres)"
            valid = result == expected and direct_skills.read_text(config, args["path"]) == args["content"]
        elif name == "read_file":
            valid = direct_skills.read_text(config, args["path"]) == result
        else:
            names = direct_skills.list_names(config, args["path"])
            expected = "\n".join(f"{'DIR ' if (target / item).is_dir() else 'FILE'}  {item}" for item in names)
            valid = result == (expected or "(directorio vacío)")
    except (OSError, ValueError):
        return None
    if not valid:
        return None
    arguments = {"name": args["path"]}
    if name == "write_file":
        arguments["content"] = args["content"]
    # Las marcas comparan valores sin guardar los originales en el procedimiento.
    evidence = {"tool": _MAPPING[name], "tokens": {arg: _token(value) for arg, value in arguments.items()}}
    if name == "read_file":
        evidence["content"] = _token(result)
    return evidence


def _key(recipe):
    source = "omniforge-observed:" + json.dumps(recipe, sort_keys=True)
    return "learned." + hashlib.sha256(source.encode()).hexdigest()[:32]


def from_trace(trace):
    if not 2 <= len(trace) <= MAX_STEPS:
        return None
    slots, parameters, steps, reads = {}, [], [], {}
    schema = 3
    for index, action in enumerate(trace, 1):
        evidence = action.get("program_evidence")
        if not evidence or not action.get("dispatched") or action.get("result") != "returned":
            return None
        name, tokens = evidence["tool"], evidence["tokens"]
        adapter = REGISTRY[name]
        arguments = {}
        for arg, kind in adapter.arguments:
            sources = reads.get(tokens[arg], [])
            if name == "file.create.content" and arg == "content" and len(sources) == 1:
                arguments[arg] = {"result": {"step": sources[0], "field": "content"}}
                schema = 4
                continue
            identity = kind, tokens[arg]
            if identity not in slots:
                slot = f"p{len(slots) + 1}"
                slots[identity] = slot
                parameters.append({"name": slot, "type": kind})
            arguments[arg] = {"param": slots[identity]}
        steps.append({"tool": name, "arguments": arguments, "verify": adapter.validator})
        if "content" in evidence:
            reads.setdefault(evidence["content"], []).append(index)
    recipe = {"kind": "parameterized_program", "schema": schema, "parameters": parameters, "steps": steps}
    title = "Programa observado: " + " → ".join(step["tool"] for step in steps[:3])
    return BoundProgram(recipe, {}, _key(recipe), title)


def learn(store, state, mode):
    program = from_trace(state["action_trace"])
    if program is None:
        return
    outcome = "verified" if state["status"] == "done" else "unverified"
    row = store.observe_trace(program.key, program.title, program.recipe, mode, outcome)
    print(f"[Programa observado] {program.key} | v{row['version']} | {row['state']}")
    if outcome == "unverified":
        print(f"[Skill] Confirma el resultado con python main.py --confirmar-skill {program.key}")


def bind_request(task, store):
    source = re.sub(PREFIX, "", task, count=1, flags=re.I)
    if len(source) > 4000:
        raise ValueError("La petición excede el límite de tamaño.")
    try:
        data = json.loads(source)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Se requiere JSON con id y parametros.") from exc
    if (not isinstance(data, dict) or set(data) != {"id", "parametros"}
            or not isinstance(data["id"], str) or not re.fullmatch(r"learned\.[a-f0-9]{32}", data["id"])
            or not isinstance(data["parametros"], dict)):
        raise ValueError("Identificador o parámetros inválidos.")
    row = store.get(data["id"], "trace")
    if row is None or row["state"] != "active":
        raise ValueError("El programa observado debe estar activo para ejecutarse.")
    recipe = json.loads(row["recipe"])
    if _key(recipe) != row["skill"]:
        raise ValueError("El identificador no corresponde al programa observado.")
    return BoundProgram(recipe, data["parametros"], row["skill"], store.title(row["skill"]))
