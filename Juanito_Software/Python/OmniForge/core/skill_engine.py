"""Parameterized, bounded program interpreter for explicit multi-step tasks.

A stored program is data, never Python, shell, a selector or a callable.
Only registered operations and verified contracts are runnable. Each invocation
is independently compiled from the user's current instruction and must match
the stored structure before execution. Parameters never enter the skill DB.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Callable

from core import direct_skills, search_skills
from core.skill_intents import _NAME
from core.tool_policy import authorize

MAX_STEPS = 8
MAX_PROGRAM_TEXT = 3000
MAX_REPORT_CHARS = 100_000


@dataclass(frozen=True)
class Adapter:
    arguments: tuple[tuple[str,str], ...]
    validator: str
    run: Callable
    domain: str
    outputs: tuple[tuple[str,str], ...] = ()
    accepts_results: tuple[str, ...] = ()
    run_data: Callable | None = None


@dataclass(frozen=True)
class StepOutput:
    report: str
    fields: dict


def _text_output(value):
    if not isinstance(value,str) or len(value.encode("utf-8"))>direct_skills.MAX_READ:
        raise ValueError("El resultado de texto excede 64 KiB o no es texto UTF-8.")
    return StepOutput(f"Texto verificado ({len(value.encode('utf-8'))} bytes).",
                      {"content":value})


def _read_data(config,args,callbacks):
    return _text_output(direct_skills.read_text(config,args["name"]))


def _list_data(config,args,callbacks):
    return _text_output("\n".join(direct_skills.list_names(config,args["name"])))


def _transform(operation):
    def run(config,args,callbacks):
        value = args["content"]
        if operation=="upper":
            transformed=value.upper()
        elif operation=="lower":
            transformed=value.lower()
        elif operation=="trim":
            transformed=value.strip()
        elif operation=="replace":
            old,new=args["old"],args["new"]
            # Reject excessive expansion before allocating a large replacement.
            projected=len(value.encode("utf-8"))+value.count(old)*(len(new.encode("utf-8"))-len(old.encode("utf-8")))
            if projected>direct_skills.MAX_READ:
                raise ValueError("La sustitución excedería 64 KiB.")
            transformed=value.replace(old,new)
        else:
            raise ValueError("Transformación no disponible.")
        return _text_output(transformed)
    return run


def _compare(config,args,callbacks):
    if args["left"]!=args["right"]:
        raise ValueError("Los contenidos no coinciden.")
    return StepOutput("Contenido idéntico: comparación exacta verificada.",{})


def _filesystem(family):
    # Reuse the constrained, objectively checked primitives, not the legacy
    # arbitrary write_file or terminal tools.
    return lambda config,args,callbacks: direct_skills.execute(config,family,args)


def _search(site,play):
    def execute(config,args,callbacks):
        intent = search_skills.Search(site,args["term"],play)
        runtime = callbacks if isinstance(callbacks,dict) else {"callbacks":callbacks}
        return search_skills.replay(intent,search_skills.recipe("browser_press_key",play),runtime)
    return execute


def _process_data(config,args,callbacks):
    # Explicit trusted plugin, no runtime discovery/import from stored data.
    from skills.system_info import get_running_processes
    runtime = callbacks if isinstance(callbacks,dict) else {"callbacks":callbacks}
    result = get_running_processes.invoke({},config=runtime)
    if not isinstance(result,str) or result.startswith("ERROR"):
        raise RuntimeError("No se pudo consultar la lista de procesos.")
    if not (result.startswith("No se encontraron procesos") or
            re.search(r"^\s*\d+\s+\S+",result,re.M)):
        raise RuntimeError("La lista de procesos no contiene evidencia reconocible.")
    return _text_output(result)


def _list_processes(config,args,callbacks):
    return "Procesos consultados:\n"+_process_data(config,args,callbacks).fields["content"]


# Adding an approved primitive requires a handler + validator, not a bespoke
# executor for each combination. No discovery/import of arbitrary plugins.
REGISTRY = {
    "directory.create": Adapter((("name","name"),),"directory_exists",_filesystem("directory.create"),"filesystem"),
    "file.create": Adapter((("name","name"),),"empty_file",_filesystem("file.create"),"filesystem"),
    "file.create.content": Adapter((("name","name"),("content","text")),"content_equals",_filesystem("file.create.content"),"filesystem",accepts_results=("content",)),
    "file.read": Adapter((("name","name"),),"utf8_read",_filesystem("file.read"),"filesystem",outputs=(("content","text"),),run_data=_read_data),
    "directory.list": Adapter((("name","name"),),"directory_listed",_filesystem("directory.list"),"filesystem",outputs=(("content","text"),),run_data=_list_data),
    "browser.search.google": Adapter((("term","query"),),"search_results",_search("Google",False),"browser"),
    "browser.search.youtube": Adapter((("term","query"),),"search_results",_search("YouTube",False),"browser"),
    "browser.play_first.youtube": Adapter((("term","query"),),"first_video_playing",_search("YouTube",True),"browser"),
    "plugin.list_processes": Adapter((),"process_list_read",_list_processes,"plugin",outputs=(("content","text"),),run_data=_process_data),
    **{f"text.{operation}": Adapter((("content","text"),),f"text_{operation}",
        _transform(operation),"text",(("content","text"),),("content",))
       for operation in ("upper","lower","trim")},
    "text.replace": Adapter((("content","text"),("old","text"),("new","text")),
        "text_replace",_transform("replace"),"text",(("content","text"),),("content",)),
    "text.equal": Adapter((("left","text"),("right","text")),"text_equal",
        _compare,"text",accepts_results=("left","right")),

}
_LABELS = {
    "text.upper":"Convertir a mayúsculas","text.lower":"Convertir a minúsculas",
    "text.trim":"Recortar espacios exteriores","text.replace":"Sustituir texto",
    "text.equal":"Comparar contenidos",
    "directory.create":"Crear directorio","file.create":"Crear archivo vacío",
    "file.create.content":"Crear archivo con contenido","file.read":"Leer archivo",
    "directory.list":"Listar directorio","browser.search.google":"Buscar en Google",
    "plugin.list_processes":"Consultar procesos",
    "browser.search.youtube":"Buscar en YouTube","browser.play_first.youtube":"Reproducir primer vídeo",
}


@dataclass(frozen=True)
class BoundProgram:
    recipe: dict
    values: dict
    key: str
    title: str


def explicitly_requested(task):
    return bool(re.match(r"\s*flujo(?:\s+json)?\s*:",task,re.I))


def _clauses(task):
    text = re.sub(r"^\s*flujo\s*:\s*","",task,count=1,flags=re.I)
    if len(text)>MAX_PROGRAM_TEXT or "\n" in text or "\r" in text:
        return None
    parts,buf,quote = [],[],None
    # Recognize explicit sequence connectors outside literal quoted values.
    separator=re.compile(r"\s+(?:y\s+(?:luego|despu[eé]s)|(?:luego|despu[eé]s))\s+|"
                         r",\s*(?:luego|despu[eé]s)\s+|"
                         r"\s+y\s+(?=(?:crea|crear|lee|leer|lista|listar|busca|buscar)\b)",re.I)
    i=0
    while i<len(text):
        char=text[i]
        if quote:
            if char==quote:
                quote=None
        elif char in ('"', '«', '“'):
            quote = {'"':'"','«':'»','“':'”'}[char]
        else:
            match=separator.match(text,i)
            if char==';' or match:
                parts.append("".join(buf).strip())
                buf=[]
                i=match.end() if match else i+1
                continue
        buf.append(char)
        i+=1
    parts.append("".join(buf).strip())
    if quote or not 2<=len(parts)<=MAX_STEPS or not all(parts):
        return None
    return parts


def _result_ref(number):
    return {"result":{"step":int(number),"field":"content"}}


def _unquote(value):
    return value[1:-1] if value.startswith(('"','«')) else value


_TXT_REQUEST = re.compile(
    rf"(?:crea|crear|genera|generar)\s+"
    rf"(?:(?:dentro de|en) la carpeta\s+(?P<folder>{_NAME})\s+"
    rf"(?:en la ruta actual(?: del entorno de trabajo)?\s+)?)?"
    rf"un\s+(?:txt|archivo (?:de texto|txt))\s+(?:llamado|denominado|de nombre|con el nombre)\s+"
    rf"(?P<name>{_NAME})\s+(?:que diga|con el texto|con el contenido)\s+(?P<content>.+)",
    re.I,
)
_TXT_SECOND_ACTION = re.compile(
    r"\b(?:y luego|y despu[eé]s|y (?:crea|genera|guarda|escribe|copia|mueve|borra|elimina|abre|lee|ejecuta)\b)",
    re.I,
)


def _txt_step(task):
    match = _TXT_REQUEST.fullmatch(task.strip())
    if not match:
        return None
    folder = match["folder"]
    if folder and _unquote(folder).casefold() != Path.cwd().name.casefold():
        return None
    name = _unquote(match["name"])
    if not re.fullmatch(r"[\w][\w .-]{0,119}", name):
        return None
    if not Path(name).suffix:
        name += ".txt"
    if Path(name).suffix.casefold() != ".txt":
        return None

    content = match["content"]
    literal = re.fullmatch(r'(?:"([^"]*)"|«([^»]*)»|“([^”]*)”)[.!]?', content)
    if literal:
        content = next(value for value in literal.groups() if value is not None)
    elif re.search(r'[;,"«»“”]', content) or _TXT_SECOND_ACTION.search(content):
        return None
    return {"tool": "file.create.content", "args": {"name": name, "content": content}}


def _data_clause(text):
    # References have explicit syntax; quoted literals are never interpreted.
    # Only the named content field of an earlier registered producer is allowed.
    match=re.fullmatch(rf"(?:guarda|guardar) el contenido del paso ([1-8]) en un archivo (?:llamado|denominado) ({_NAME})",text,re.I)
    if match:
        return "file.create.content",{"name":_unquote(match[2]),"content":_result_ref(match[1])}
    match=re.fullmatch(rf"(?:crea|crear) un archivo (?:llamado|denominado) ({_NAME}) con el contenido del paso ([1-8])",text,re.I)
    if match:
        return "file.create.content",{"name":_unquote(match[1]),"content":_result_ref(match[2])}
    match=re.fullmatch(r"(?:convierte|convertir|transforma) el contenido del paso ([1-8]) a (may[uú]sculas|min[uú]sculas)",text,re.I)
    if match:
        operation="upper" if match[2].lower().startswith("may") else "lower"
        return "text."+operation,{"content":_result_ref(match[1])}
    match=re.fullmatch(r"(?:recorta|elimina) los espacios exteriores del contenido del paso ([1-8])",text,re.I)
    if match:
        return "text.trim",{"content":_result_ref(match[1])}
    match=re.fullmatch(rf"(?:reemplaza|sustituye) ({_NAME}) por ({_NAME}) en el contenido del paso ([1-8])",text,re.I)
    if match:
        return "text.replace",{"content":_result_ref(match[3]),"old":_unquote(match[1]),"new":_unquote(match[2])}
    match=re.fullmatch(r"(?:comprueba|verifica) que el contenido del paso ([1-8]) (?:es igual al|coincide con el) del paso ([1-8])",text,re.I)
    if match:
        return "text.equal",{"left":_result_ref(match[1]),"right":_result_ref(match[2])}
    return None


def _bind_clause(text):
    data = _data_clause(text)
    if data:
        return data
    # A reference in an unsupported position must not silently become a
    # literal search term or a filename. Preserve explicitly quoted literals.
    unquoted=re.sub(r'"[^"]*"|«[^»]*»|“[^”]*”',"",text)
    if re.search(r"\bcontenido del paso \d+\b",unquoted,re.I):
        return None
    if re.fullmatch(r"(?:lista|listar|enumera|consulta) (?:los )?procesos(?: en ejecuci[oó]n)?[.!]?",text,re.I):
        return "plugin.list_processes",{}
    item = direct_skills.bind(text)
    if item is not None:
        return item
    search = search_skills.parse_search(text)
    if search:
        name = "browser.play_first.youtube" if search.play else "browser.search."+search.site.lower()
        return name,{"term":search.term}
    return None


def compile_request(task):
    """Compile explicit clauses, preserving equality relations and literal case.

    Slot names are generated, not supplied by a model. Repeated values of the
    same type share a slot; different types never alias. The fingerprint uses
    the schema/operations/slot relations, not the literal task.
    """
    from core import advanced_workflow
    if re.match(advanced_workflow.PREFIX, task, re.I):
        return advanced_workflow.compile_request(task)
    if (step := _txt_step(task)) is not None:
        return advanced_workflow.compile_steps([step])
    parts = _clauses(task)
    if not parts:
        return None
    values,slots,declared,steps = {},{},[],[]
    schema=3
    for text in parts:
        bound = _bind_clause(text)
        if not bound:
            return None
        name,args = bound
        adapter = REGISTRY.get(name)
        if not adapter or set(args)!=dict(adapter.arguments).keys():
            return None
        refs = {}
        for arg,kind in adapter.arguments:
            value = args[arg]
            if isinstance(value,dict):
                schema=4
                refs[arg]=value
                continue
            if not isinstance(value,str):
                return None
            identity = (kind,value)
            slot = slots.get(identity)
            if slot is None:
                slot = f"p{len(slots)+1}"
                slots[identity]=slot
                values[slot]=value
                declared.append({"name":slot,"type":kind})
            refs[arg]={"param":slot}
        steps.append({"tool":name,"arguments":refs,"verify":adapter.validator})
    recipe={"kind":"parameterized_program","schema":schema,"parameters":declared,"steps":steps}
    digest = hashlib.sha256((f"omniforge-program-v{schema}:"+json.dumps(recipe,sort_keys=True)).encode()).hexdigest()[:32]
    title = "Flujo: " + " → ".join(_LABELS[s["tool"]] for s in steps[:3])
    if len(steps)>3:
        title += " …"
    return BoundProgram(recipe,values,"learned."+digest,title)


def validate(bound, stored):
    """Require the exact independently compiled program, plus strict schema.

    Reject unexpected keys/constants, changed validators, unknown operations,
    nested calls, and references out of scope before the first effect.
    """
    if not isinstance(stored,dict) or stored!=bound.recipe:
        raise ValueError("El programa almacenado no coincide con la petición actual.")
    if set(stored)!={"kind","schema","parameters","steps"} or stored["kind"]!="parameterized_program" or type(stored["schema"]) is not int or stored["schema"] not in (3,4):
        raise ValueError("Esquema de programa no admitido.")
    if not 2<=len(stored["steps"])<=MAX_STEPS:
        raise ValueError("Número de pasos no admitido.")
    types={}
    for p in stored["parameters"]:
        if set(p)!={"name","type"} or p["name"] in types or p["type"] not in ("name","text","query"):
            raise ValueError("Declaración de parámetros inválida.")
        types[p["name"]]=p["type"]
    if set(types)!=set(bound.values):
        raise ValueError("Faltan parámetros.")
    for slot,value in bound.values.items():
        limit={"name":120,"text":120,"query":140}[types[slot]]
        if not isinstance(value,str) or not 1<=len(value)<=limit or any(ord(c)<32 for c in value):
            raise ValueError("Valor de parámetro no permitido.")
    resolved=[]
    for index,step in enumerate(stored["steps"],1):
        if set(step)!={"tool","arguments","verify"}:
            raise ValueError("Paso inválido.")
        adapter=REGISTRY.get(step["tool"])
        if not adapter or adapter.validator!=step["verify"] or set(step["arguments"])!=dict(adapter.arguments).keys():
            raise ValueError("Herramienta, argumentos o validador no autorizados.")
        args={}
        for arg,kind in adapter.arguments:
            ref=step["arguments"][arg]
            if isinstance(ref,dict) and set(ref)=={"param"} and types.get(ref["param"])==kind:
                args[arg]=bound.values[ref["param"]]
                if adapter.domain=="text" and arg in adapter.accepts_results:
                    raise ValueError("Esta transformación requiere un resultado previo.")
            elif isinstance(ref,dict) and set(ref)=={"result"} and stored["schema"]==4:
                result=ref["result"]
                if (arg not in adapter.accepts_results or not isinstance(result,dict)
                    or set(result)!={"step","field"} or type(result["step"]) is not int
                    or not 1<=result["step"]<index):
                    raise ValueError("Referencia de resultado inválida: debe apuntar a un paso anterior autorizado.")
                producer=resolved[result["step"]-1][1]
                if dict(producer.outputs).get(result["field"])!=kind:
                    raise ValueError("Campo o tipo de resultado incompatible.")
                args[arg]=ref
            else:
                raise ValueError("Referencia de parámetro inválida.")
        if stored["schema"]==3 and adapter.domain=="text":
            raise ValueError("Las transformaciones requieren el esquema 4.")
        resolved.append((step["tool"],adapter,args))
    return resolved


def preflight(config,resolved):
    """Check all filesystem names and predictable conflicts, including steps
    that depend on earlier creations. The primitive checks again at runtime.
    """
    virtual={}
    for name,adapter,args in resolved:
        if adapter.domain!="filesystem":
            continue
        authorize(config, name, args, "flujo", preflight=True)
        target=direct_skills._safe_target(config,args["name"])
        key=os.path.normcase(str(target))
        previous=virtual.get(key)
        if previous is None:
            previous="dir" if target.is_dir() else "file" if target.is_file() else "absent"
        if name in ("directory.create","file.create","file.create.content"):
            if previous!="absent":
                raise FileExistsError(f"El destino ya existe: {target}")
            virtual[key]="dir" if name=="directory.create" else "file"
        elif name=="file.read" and previous!="file":
            raise FileNotFoundError(f"No hay un archivo de lectura: {target}")
        elif name=="directory.list" and previous!="dir":
            raise FileNotFoundError(f"No hay un directorio para listar: {target}")


class ProgramError(RuntimeError):
    def __init__(self,index,completed,cause):
        self.index=index
        self.completed=completed
        super().__init__(f"Paso {index}: {type(cause).__name__}: {cause}")


def execute(config,bound,stored,callbacks,journal=None,run_id=None):
    if bound.recipe["schema"] == 5:
        from core import advanced_workflow
        return advanced_workflow.execute(config,bound,stored,callbacks,journal,run_id)
    resolved=validate(bound,stored)
    preflight(config,resolved)
    for name, _, args in resolved:
        if not any(isinstance(value, dict) for value in args.values()):
            authorize(config, name, args, "flujo", consume=False)
    results=[]
    outputs=[]
    for index,(name,adapter,args) in enumerate(resolved,1):
        try:
            print(f"  [Flujo] {index}/{len(resolved)} {name}")
            actual={}
            for arg,value in args.items():
                if isinstance(value,dict):
                    ref=value["result"]
                    actual[arg]=outputs[ref["step"]-1][ref["field"]]
                else:
                    actual[arg]=value
            authorize(config, name, actual, "flujo")
            # El diario registra la intención después de la autorización y antes del efecto.
            if journal:
                journal.begin_step(run_id,index)
            run=adapter.run_data if stored["schema"]==4 and adapter.run_data else adapter.run
            result=run(config,actual,callbacks)
            if not isinstance(result,StepOutput):
                result=StepOutput(result,{})
            if (not isinstance(result.report,str) or not result.report
                    or result.report.startswith(("Error:","ERROR"))):
                raise RuntimeError("La herramienta no devolvió un resultado verificado.")
            expected=dict(adapter.outputs) if stored["schema"]==4 else {}
            if set(result.fields)!=set(expected):
                raise ValueError("La salida no cumple el contrato del adaptador.")
            for field,value in result.fields.items():
                if expected[field]!="text":
                    raise ValueError("Tipo de salida no admitido.")
                _text_output(value)
            if journal:
                journal.verify_step(run_id,index)
            outputs.append(result.fields)
            results.append(result.report)
        except Exception as exc:
            raise ProgramError(index,len(results),exc) from exc
    # Each primitive returns only after its objective validator. Limit final
    # display size without hiding that the output was shortened.
    report="\n\n".join(f"{i}. {r}" for i,r in enumerate(results,1))
    if len(report)>MAX_REPORT_CHARS:
        report=report[:MAX_REPORT_CHARS]+"\n[Informe acotado: salida restante omitida]"
    return f"Flujo verificado: {len(results)} pasos completados.\n"+report
