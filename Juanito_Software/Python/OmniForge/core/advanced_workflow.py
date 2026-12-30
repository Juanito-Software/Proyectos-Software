"""Flujos JSON declarativos con alcance léxico y presupuesto de ejecución."""

import hashlib
import json
import re

from core import direct_skills
from core.skill_engine import Adapter, BoundProgram, ProgramError, REGISTRY, StepOutput, _text_output
from core.tool_policy import authorize

PREFIX = r"^\s*flujo\s+json\s*:\s*"
MAX_ITEMS = 8
MAX_OPERATIONS = 48
MAX_DEPTH = 3
MAX_INPUT = 16_000
SYMBOL = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,31}")


def _exists(config, args, callbacks):
    target = direct_skills._safe_target(config, args["name"])
    try:
        target.lstat()
    except FileNotFoundError:
        return StepOutput("Ruta ausente.", {"value": False})
    return StepOutput("Ruta existente.", {"value": True})


def _entries(config, args, callbacks):
    entries = direct_skills.list_names(config, args["name"])
    return StepOutput(f"Directorio listado: {len(entries)} entradas.", {"items": entries})


EXTRA_ADAPTERS = {
    "path.exists": Adapter((("name", "name"),), "path_checked", _exists,
                           "filesystem", (("value", "bool"),)),
    "directory.entries": Adapter((("name", "name"),), "directory_entries", _entries,
                                 "filesystem", (("items", "list"),)),
}


def _adapter(name):
    return EXTRA_ADAPTERS.get(name) or REGISTRY.get(name)


class _Compiler:
    def __init__(self):
        self.slots = {}
        self.values = {}
        self.parameters = []

    def expression(self, value, scope, expected=None):
        if isinstance(value, dict) and set(value) == {"var"}:
            name = value["var"]
            kind = scope.get(name)
            if kind is None or (expected is not None and kind != expected):
                raise ValueError("Variable fuera de alcance o de tipo incompatible.")
            return {"var": name}, kind
        if isinstance(value, list):
            if expected not in (None, "list") or len(value) > MAX_ITEMS:
                raise ValueError("Colección incompatible o demasiado grande.")
            return {"items": [self.expression(item, scope, "text")[0] for item in value]}, "list"
        kind = "bool" if type(value) is bool else "text"
        if (expected is not None and kind != expected) or (
            kind == "text" and (not isinstance(value, str) or len(value) > 140 or
                                any(ord(char) < 32 for char in value))
        ):
            raise ValueError("Valor de parámetro inválido.")
        identity = kind, value
        if identity not in self.slots:
            slot = f"p{len(self.slots) + 1}"
            self.slots[identity] = slot
            self.values[slot] = value
            self.parameters.append({"name": slot, "type": kind})
        return {"param": self.slots[identity]}, kind

    @staticmethod
    def symbol(name, scope):
        if not isinstance(name, str) or not SYMBOL.fullmatch(name) or name in scope:
            raise ValueError("Nombre de variable inválido o ya definido.")

    def block(self, steps, scope, depth=0):
        if depth > MAX_DEPTH or not isinstance(steps, list) or not 1 <= len(steps) <= MAX_OPERATIONS:
            raise ValueError("Bloque vacío o fuera de los límites.")
        compiled = []
        cost = 0
        for step in steps:
            if not isinstance(step, dict):
                raise ValueError("Paso inválido.")
            keys = set(step)
            if keys in ({"tool", "args"}, {"tool", "args", "guardar"}):
                item, work = self.call(step, scope), 1
            elif keys in ({"si", "entonces"}, {"si", "entonces", "si_no"}):
                item, work = self.condition(step, scope, depth)
            elif keys == {"para_cada", "hacer"}:
                item, work = self.loop(step, scope, depth)
            else:
                raise ValueError("Estructura de paso desconocida.")
            compiled.append(item)
            cost += work
            if cost > MAX_OPERATIONS:
                raise ValueError("El flujo puede exceder el límite de operaciones.")
        return compiled, cost

    def call(self, step, scope):
        name, args = step["tool"], step["args"]
        adapter = _adapter(name)
        if not adapter or not isinstance(args, dict) or set(args) != dict(adapter.arguments).keys():
            raise ValueError("Herramienta o argumentos no autorizados.")
        compiled = {arg: self.expression(args[arg], scope, "text")[0] for arg, _ in adapter.arguments}
        item = {"tool": name, "arguments": compiled, "verify": adapter.validator}
        if "guardar" in step:
            symbol = step["guardar"]
            self.symbol(symbol, scope)
            if len(adapter.outputs) != 1:
                raise ValueError("La herramienta no tiene una única salida utilizable.")
            scope[symbol] = adapter.outputs[0][1]
            item["guardar"] = symbol
        return item

    def condition(self, step, scope, depth):
        rule = step["si"]
        if (not isinstance(rule, dict) or set(rule) != {"igual"}
                or not isinstance(rule["igual"], list) or len(rule["igual"]) != 2):
            raise ValueError("La condición debe comprobar igualdad.")
        left, right = rule["igual"]
        lhs, kind = self.expression(left, scope)
        rhs, _ = self.expression(right, scope, kind)
        yes, yes_cost = self.block(step["entonces"], scope.copy(), depth + 1)
        no, no_cost = self.block(step["si_no"], scope.copy(), depth + 1) if "si_no" in step else ([], 0)
        return {"igual": [lhs, rhs], "entonces": yes, "si_no": no}, max(yes_cost, no_cost)

    def loop(self, step, scope, depth):
        loop = step["para_cada"]
        if not isinstance(loop, dict) or set(loop) != {"en", "como"}:
            raise ValueError("Colección o variable de bucle inválida.")
        symbol = loop["como"]
        self.symbol(symbol, scope)
        collection, _ = self.expression(loop["en"], scope, "list")
        body, cost = self.block(step["hacer"], {**scope, symbol: "text"}, depth + 1)
        iterations = len(collection["items"]) if "items" in collection else MAX_ITEMS
        return {"en": collection, "como": symbol, "hacer": body}, iterations * cost


def compile_request(task):
    source = re.sub(PREFIX, "", task, count=1, flags=re.I)
    if len(source) > MAX_INPUT:
        return None
    try:
        data = json.loads(source)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) != {"pasos"}:
        return None
    return compile_steps(data["pasos"])


def compile_steps(source_steps):
    compiler = _Compiler()
    try:
        steps, _ = compiler.block(source_steps, {})
    except (ValueError, TypeError, RecursionError):
        return None
    recipe = {"kind": "parameterized_program", "schema": 5,
              "parameters": compiler.parameters, "steps": steps}
    digest = hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:32]
    title = ("Creación de archivos con contenido"
             if len(steps) == 1 and steps[0].get("tool") == "file.create.content" else "Flujo estructurado")
    return BoundProgram(recipe, compiler.values, "learned." + digest, title)


def _blocks(step):
    if "igual" in step:
        return step["entonces"], step["si_no"]
    if "hacer" in step:
        return (step["hacer"],)
    return ()


def validate(config, bound, stored):
    if stored != bound.recipe:
        raise ValueError("El programa almacenado no coincide con la petición actual.")

    def check_names(block):
        for step in block:
            if "tool" in step and _adapter(step["tool"]).domain == "filesystem":
                ref = step["arguments"]["name"]
                if "param" in ref:
                    name = bound.values[ref["param"]]
                    authorize(config, step["tool"], {"name": name}, "flujo", preflight=True)
                    direct_skills._safe_target(config, name)
            for child in _blocks(step):
                check_names(child)

    check_names(stored["steps"])


def execute(config, bound, stored, callbacks, journal, run_id):
    validate(config, bound, stored)
    reports = []

    def value(ref, scope):
        if "param" in ref:
            return bound.values[ref["param"]]
        if "var" in ref:
            return scope[ref["var"]]
        return [value(item, scope) for item in ref["items"]]

    def run_call(step, scope):
        tool = step["tool"]
        index = len(reports) + 1
        try:
            if index > MAX_OPERATIONS:
                raise ValueError("Límite de operaciones alcanzado.")
            adapter = _adapter(tool)
            args = {arg: value(ref, scope) for arg, ref in step["arguments"].items()}
            for arg, kind in adapter.arguments:
                if kind == "query" and (not 1 <= len(args[arg]) <= 140 or not args[arg].isprintable()):
                    raise ValueError("Consulta vacía, demasiado larga o con caracteres de control.")
                if kind == "text":
                    _text_output(args[arg])
            authorize(config, tool, args, "flujo")
            if journal:
                journal.begin_dynamic_step(run_id, index, tool)
            run = adapter.run_data or adapter.run
            result = run(config, args, callbacks)
            if not isinstance(result, StepOutput):
                result = StepOutput(result, {})
            if (not isinstance(result.report, str) or not result.report
                    or result.report.startswith(("Error:", "ERROR"))):
                raise ValueError("El adaptador no aportó un resultado verificado.")
            if set(result.fields) != dict(adapter.outputs).keys():
                raise ValueError("La salida no cumple el contrato del adaptador.")
            for key, kind in adapter.outputs:
                output = result.fields[key]
                if kind == "text":
                    _text_output(output)
                elif kind == "bool" and type(output) is not bool:
                    raise ValueError("Se esperaba un valor booleano.")
                elif kind == "list" and (
                    not isinstance(output, list) or len(output) > MAX_ITEMS
                    or any(not isinstance(item, str) or len(item) > 255 for item in output)
                ):
                    raise ValueError("Colección de salida inválida o superior a ocho elementos.")
            if "guardar" in step:
                scope[step["guardar"]] = result.fields[adapter.outputs[0][0]]
            if journal:
                journal.verify_step(run_id, index)
            reports.append(result.report)
        except Exception as exc:
            raise ProgramError(index, len(reports), exc) from exc

    def run_block(steps, scope):
        for step in steps:
            if "tool" in step:
                run_call(step, scope)
            elif "igual" in step:
                left, right = step["igual"]
                branch = "entonces" if value(left, scope) == value(right, scope) else "si_no"
                run_block(step[branch], scope.copy())
            else:
                for item in value(step["en"], scope):
                    run_block(step["hacer"], {**scope, step["como"]: item})

    run_block(stored["steps"], {})
    report = "\n\n".join(f"{index}. {text}" for index, text in enumerate(reports, 1))
    if len(report) > 100_000:
        report = report[:100_000] + "\n[Informe acotado: salida restante omitida]"
    return f"Flujo verificado: {len(reports)} pasos completados.\n{report}"
