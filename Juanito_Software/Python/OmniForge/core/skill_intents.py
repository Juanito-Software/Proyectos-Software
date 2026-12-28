"""Conservative semantic profiles. Only unambiguous single-goal contracts merge.

Embeddings are local and describe the abstract operation, never slot values.
An embedding score is supporting evidence, not an authorization or a validator.
"""
from dataclasses import dataclass
import math
import re
import unicodedata


@dataclass(frozen=True)
class Intent:
    title: str
    descriptor: str
    family: str | None = None
    parameters: tuple[str, ...] = ()


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if unicodedata.category(c) != "Mn")


# Only static words are included in descriptors. A bare slot is deliberately
# limited to a name; paths or clauses must be handled by the ordinary agent.
_NAME = r'(?:"[^"\r\n]{1,120}"|«[^»\r\n]{1,120}»|[\w][\w.-]{0,119})'
_CREATE = r"crea|crear|genera|generar|haz|hacer"
_DIRECTORY = r"carpeta|directorio"
_FILE = r"archivo|fichero|documento"
_PATTERNS = [
    (rf"(?P<verb>{_CREATE}) (?:una? |el |la )?(?P<obj>{_DIRECTORY}) (?:llamad[ao]|denominad[ao]|con (?:el )?nombre) {_NAME}",
     "directory.create", "Creación de directorios", ("nombre",)),
    (rf"(?P<verb>{_CREATE}) (?:una? |el |la )?(?P<obj>{_FILE}) (?:llamad[ao]|denominad[ao]|con (?:el )?nombre) {_NAME}",
     "file.create", "Creación de archivos", ("nombre",)),
    (rf"(?P<verb>{_CREATE}) (?:una? |el |la )?(?P<obj>{_DIRECTORY}) (?:llamad[ao]|denominad[ao]|con (?:el )?nombre) {_NAME} en el escritorio",
     "directory.create.desktop", "Creación de directorios en el escritorio", ("nombre",)),
    (rf"(?P<verb>{_CREATE}) (?:una? |el |la )?(?P<obj>{_FILE}) (?:llamad[ao]|denominad[ao]|con (?:el )?nombre) {_NAME} con (?:el texto|el contenido) {_NAME}",
     "file.create.content", "Creación de archivos con contenido", ("nombre","contenido")),
    (rf"(?P<verb>lee|leer|muestra|mostrar) (?:el )?(?P<obj>{_FILE}) {_NAME}",
     "file.read", "Lectura de archivos", ("nombre",)),
    (rf"(?P<verb>lista|listar|enumera|enumerar) (?:el contenido de )?(?:la |el )?(?P<obj>{_DIRECTORY}) {_NAME}",
     "directory.list", "Listado de directorios", ("nombre",)),
    (rf"(?P<verb>borra|borrar|elimina|eliminar) (?:el )?(?P<obj>{_FILE}) {_NAME}",
     "file.delete", "Eliminación de archivos", ("nombre",)),
]
# Free-form instructions receive a useful title but no shared family. Additional
# objectives/constraints must never disappear simply because embeddings are close.
_TITLES = [
    (rf"\b(?:{_CREATE})\b.*\b(?:{_DIRECTORY})\b", "Creación de directorios"),
    (rf"\b(?:{_CREATE}|escribe|escribir)\b.*\b(?:{_FILE})\b", "Creación y escritura de archivos"),
    (rf"\b(?:borra|elimina|borrar|eliminar)\b.*\b(?:{_DIRECTORY}|{_FILE})\b", "Eliminación de archivos o directorios"),
    (rf"\b(?:lee|leer|analiza|analizar)\b.*\b(?:{_FILE})\b", "Lectura y análisis de archivos"),
    (r"\b(?:busca|buscar|investiga|investigar)\b", "Búsqueda e investigación"),
    (r"\b(?:prueba|pruebas|tests|depura|depurar)\b", "Pruebas y diagnóstico"),
    (r"\b(?:abre|abrir|inicia|iniciar)\b", "Apertura de aplicaciones"),
    (r"\b(?:instala|instalar)\b", "Instalación de software"),
    (r"\b(?:convierte|convertir)\b", "Conversión de datos"),
    (r"\b(?:resume|resumir|informe)\b", "Elaboración de informes"),
]
_TOOL_TITLES = {"write_file":"Escritura de archivos", "read_file":"Lectura de archivos",
                "list_dir":"Listado de archivos", "run_code":"Ejecución de código",
                "run_command":"Ejecución de comandos", "browser_open":"Navegación web"}


# Additional abstract features improve semantic suggestions for free-form
# tasks; retain only a bounded vocabulary, not arbitrary task text or names.
_FEATURES = {
    "crea":"crear", "crear":"crear", "genera":"crear", "generar":"crear",
    "lee":"leer", "leer":"leer", "escribe":"escribir", "escribir":"escribir",
    "elimina":"eliminar", "eliminar":"eliminar", "borra":"eliminar",
    "borrar":"eliminar", "busca":"buscar", "buscar":"buscar",
    "comprueba":"verificar", "verifica":"verificar", "verificar":"verificar",
    "carpeta":"directorio", "directorio":"directorio",
    "archivo":"archivo", "fichero":"archivo", "documento":"archivo",
    "escritorio":"escritorio", "contenido":"contenido", "texto":"contenido",
    "informe":"informe", "pruebas":"pruebas", "tests":"pruebas",
    "proyecto":"proyecto", "repositorio":"repositorio", "codigo":"codigo",
    "navegador":"navegador", "youtube":"youtube", "google":"google",
    "descarga":"descargar", "descargar":"descargar", "sube":"subir",
    "publica":"publicar", "instala":"instalar", "instalar":"instalar",
    "sin":"sin", "no":"no", "excepto":"excepto", "antes":"antes",
    "despues":"despues", "luego":"despues", "y":"y", "solo":"solo",
}


def _abstract(title,text):
    # Quoted values may contain words also in the vocabulary. Remove them first.
    text = re.sub(r'"[^"]*"|«[^»]*»', ' ', text)
    words = [_FEATURES[w] for w in re.findall(r"\b\w+\b",text) if w in _FEATURES]
    return title + (": " + " ".join(words[:32]) if words else "")


def describe(task, steps=()):
    text = _fold(task.strip())
    if "\n" not in text and "\r" not in text:
        for pattern, family, title, parameters in _PATTERNS:
            m = re.fullmatch(pattern + r"[.!]?", text)
            if m:
                return Intent(title, f"{title}: {m['verb']} {m['obj']} con parámetros variables",
                              family, parameters)
    for pattern, title in _TITLES:
        if re.search(pattern, text):
            return Intent(title, _abstract(title,text))
    names = [s.get("tool") for s in steps if s.get("dispatched")]
    name = next((n for n in names if n in _TOOL_TITLES), None)
    title = _TOOL_TITLES.get(name, "Ejecución de tarea general")
    return Intent(title, _abstract(title,text))


def embed_descriptor(config, descriptor):
    """Reuse the existing Ollama embedding configuration; fail closed/offline."""
    model, client = _embedding_client(config)
    vector = client.embed_query("search_document: " + descriptor)
    return model, validate_vector(vector)


def _embedding_client(config):
    from langchain_ollama import OllamaEmbeddings
    model = config.memory.embedding_model
    if model == "nomic-embed-text":
        model += ":latest"
    client = OllamaEmbeddings(model=model, base_url=config.memory.embedding_base_url,
                              client_kwargs={"timeout": 5})
    return model, client


def embed_descriptors(config, descriptors):
    _, client = _embedding_client(config)
    return client.embed_documents(["search_document: " + value for value in descriptors])


def validate_vector(vector):
    if not isinstance(vector, (list, tuple)) or not 1 <= len(vector) <= 8192:
        raise ValueError("Vector inválido")
    values = [float(x) for x in vector]
    if not all(math.isfinite(x) for x in values) or not any(values):
        raise ValueError("Vector inválido")
    return values


def cosine(left, right):
    try:
        left, right = validate_vector(left), validate_vector(right)
        if len(left) != len(right):
            return None
        a, b = math.hypot(*left), math.hypot(*right)
        return max(-1.0, min(1.0, sum(x/a*y/b for x,y in zip(left,right))))
    except (ValueError, TypeError, OverflowError):
        return None


def admin_request(task):
    """Only explicit skill management requests are routed outside the agent."""
    return bool(re.match(r"\s*(?:por favor[ ,]+)?(?:elimina|eliminar|borra|borrar|"
                         r"suprime|quita|renombra|renombrar|confirma|confirmar|"
                         r"lista|listar|muestra|mostrar)\s+(?:(?:esta|esa|la|una|las|mis|todas las)\s+)?"
                         r"(?:skill|skills)\b", task, re.I))
