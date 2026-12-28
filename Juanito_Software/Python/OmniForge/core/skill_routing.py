"""Catálogo y selección de procedimientos activos de OmniForge."""

import json
import re

from core.generalized_program import _key
from core.skill_engine import BoundProgram, REGISTRY
from core.skill_intents import _NAME, _fold, cosine, embed_descriptors

COMMAND = re.compile(r"^/([\w.-]+)(?:\s+(.*))?$", re.S)
_FILE = r"(?:(?:el )?(?:archivo|fichero|documento) )?"
_COPY = re.compile(
    rf"(?:por favor[ ,]+)?(?:copia|copiar|duplica|haz una copia de) {_FILE}(?P<source>{_NAME})"
    rf"\s+(?:a|en|como|llamad[ao]|y ll[aá]mala)\s+{_FILE}(?P<target>{_NAME})", re.I,
)
_TWO_NAMES = re.compile(rf"(?P<source>{_NAME})\s+(?P<target>{_NAME})")
_ZIP = {
    "compress_to_zip": ("comprimir-zip", "Crear un archivo ZIP al comprimir, empaquetar o compactar archivos y carpetas."),
    "extract_archive": ("extraer-zip", "Extraer o descomprimir el contenido de un ZIP existente a una carpeta de destino."),
}
_MIN_SCORE = 0.76
_MIN_MARGIN = 0.03


def _copy_recipe():
    return {
        "kind": "parameterized_program", "schema": 4,
        "parameters": [{"name": "p1", "type": "name"}, {"name": "p2", "type": "name"}],
        "steps": [
            {"tool": "file.read", "arguments": {"name": {"param": "p1"}},
             "verify": REGISTRY["file.read"].validator},
            {"tool": "file.create.content", "arguments": {"name": {"param": "p2"},
             "content": {"result": {"step": 1, "field": "content"}}},
             "verify": REGISTRY["file.create.content"].validator},
        ],
    }


COPY_KEY = _key(_copy_recipe())


def bind_copy(task, store, *, shorthand=False):
    text = task.strip()
    text = text[:-1] if text.endswith((".", "!")) else text
    match = _COPY.fullmatch(text) or (_TWO_NAMES.fullmatch(text) if shorthand else None)
    if not match:
        return None
    row = store.get(COPY_KEY, "trace")
    recipe = _copy_recipe()
    if row is None or row["state"] != "active" or json.loads(row["recipe"]) != recipe:
        return None
    source, target = match["source"], match["target"]
    values = {slot: value[1:-1] if value.startswith(('"', '«')) else value
              for slot, value in (("p1", source), ("p2", target))}
    return BoundProgram(recipe, values, COPY_KEY, store.title(COPY_KEY))


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", _fold(name)).strip("-")


def _name(row, tools):
    if row["skill"] == COPY_KEY:
        return "copiar-archivo"
    if len(tools) == 1 and tools[0] in _ZIP:
        return _ZIP[tools[0]][0]
    if row["skill"] in ("search.google", "search.youtube"):
        site = row["skill"].split(".")[1]
        action = "reproducir" if row["goal"] == "first_video" else "buscar"
        return f"{action}-{site}"
    return _slug(row["title"]) or row["skill"]


def catalog(store):
    items = []
    for row in store.active_metadata():
        tools = json.loads(row["tools"] or "[]")
        name = _name(row, tools)
        description = row["descriptor"] or row["title"]
        if len(tools) == 1 and tools[0] in _ZIP:
            description = _ZIP[tools[0]][1]
        items.append({**dict(row), "tools": tools, "name": name, "description": description})
    return items


def command_name(item, items):
    matching = [candidate for candidate in items if _compact(candidate["name"]) == _compact(item["name"])]
    return item["name"] if len(matching) == 1 else item["skill"]


def _compact(name):
    return _slug(name).replace("-", "")


def resolve_command(store, name):
    items = catalog(store)
    normalized = _compact(name)
    matches = (
        [item for item in items if name.casefold() == item["skill"]]
        or [item for item in items if normalized == _compact(item["name"])]
        or [item for item in items if normalized == _compact(item["title"])]
    )
    if name.casefold() == "search.youtube":
        matches = [item for item in matches if item["goal"] == "search"]
    if not matches:
        raise ValueError(f"No hay una skill activa para /{name}. Consulta --listar-skills.")
    if len(matches) > 1:
        options = ", ".join(sorted({"/" + command_name(item, items) for item in matches}))
        raise ValueError(f"El comando /{name} es ambiguo. Usa {options}.")
    return matches[0]


def guided_match(store, task, config):
    """Selecciona una sola guía con suficiente confianza y margen."""
    if not re.match(r"^\s*(?:por favor[ ,]+)?[\wáéíóúñ]+\s+", task, re.I):
        return None
    if re.search(r"\b(?:no|sin|explica|c[oó]mo|qu[eé] es|en vez de|excepto)\b|[?;\r\n]", task, re.I):
        return None
    candidates = [item for item in catalog(store)
                  if item["kind"] == "observed_trace" and item["tools"]
                  and (item["descriptor"] or item["tools"][0] in _ZIP)]
    if not candidates:
        return None
    query = re.sub(r'\b[\w.-]+\.zip\b', " archivo ZIP ", task, flags=re.I)
    query = re.sub(r'"[^"]*"|«[^»]*»|\b[\w.-]+\.\w{1,8}\b', " ", query)[:500]
    if len(query.split()) < 2:
        return None
    vectors = embed_descriptors(config, [query, *(item["description"] for item in candidates)])
    if len(vectors) != len(candidates) + 1:
        return None
    scored = [(cosine(vectors[0], vector), item) for vector, item in zip(vectors[1:], candidates)]
    ranked = sorted(((score, item) for score, item in scored if score is not None),
                    key=lambda entry: entry[0], reverse=True)
    if not ranked or ranked[0][0] < _MIN_SCORE:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < _MIN_MARGIN:
        return None
    return ranked[0][1]
