"""Comprobaciones estáticas del framework 0.1, sin dependencias externas."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "prompts"
WORKFLOWS = {
    "create-game", "continue-game", "design-game", "audit-game",
    "improve-game", "polish-game", "repair-game", "optimize-game",
    "validate-game", "release-game",
}
TEMPLATES = {
    "TASK.md", "RESULT.md", "GAME_VISION.md", "GAME_DESIGN_DOCUMENT.md",
    "TECHNICAL_DESIGN_DOCUMENT.md", "ART_DIRECTION_DOCUMENT.md",
    "MUSIC_DESIGN_DOCUMENT.md",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def indexed(entries):
    result = {}
    for entry in entries:
        identifier = entry["id"]
        require(re.fullmatch(r"[a-z]+(?:-[a-z0-9]+)*", identifier), identifier)
        require(identifier not in result, f"ID duplicado {identifier}")
        require(entry["purpose"].strip(), f"Propósito vacío en {identifier}")
        result[identifier] = entry
    return result


def check_documents(entries, directories, headings):
    paths = set()
    for identifier, entry in entries.items():
        relative = Path(entry["path"])
        require(
            not relative.is_absolute() and ".." not in relative.parts
            and len(relative.parts) > 1 and relative.parts[0] in directories
            and relative.name == f"{identifier}.md",
            f"Ruta inesperada para {identifier}",
        )
        path = (PROMPTS / relative).resolve()
        require(path.is_relative_to(PROMPTS), f"Ruta fuera del framework {path}")
        require(path not in paths, f"Documento repetido {path}")
        paths.add(path)
        body = path.read_text(encoding="utf-8")
        for heading in headings:
            pattern = rf"^## {re.escape(heading)}\n\n[^#\s]"
            require(re.search(pattern, body, re.MULTILINE), f"{path}: {heading}")
    actual = {
        path.resolve()
        for directory in directories
        for path in (PROMPTS / directory).rglob("*.md")
    }
    require(paths == actual, f"Diferencias entre catálogo y biblioteca: {paths ^ actual}")


def check_links():
    checked = 0
    directories = (ROOT, ROOT / "docs", PROMPTS, ROOT / "templates",
                   ROOT / "clients", ROOT / "examples")
    for directory in directories:
        paths = directory.glob("*.md") if directory == ROOT else directory.rglob("*.md")
        for file in paths:
            body = file.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^ )]+)\)", body):
                if "://" in link or link.startswith("#"):
                    continue
                target = (file.parent / link.split("#", 1)[0]).resolve()
                require(target.is_relative_to(ROOT) and target.is_file(), f"{file}: {link}")
                checked += 1
    return checked


def main():
    catalog = json.loads((PROMPTS / "catalog.json").read_text(encoding="utf-8"))
    require(catalog["version"] == "0.1.0", "Versión inesperada")
    require(catalog["constitution"] == "constitution/ULTRACODE.md", "Constitución inesperada")
    constitution = (PROMPTS / catalog["constitution"]).read_text(encoding="utf-8")
    require(
        re.findall(r"^(\d+)\. ", constitution, re.MULTILINE)
        == [str(number) for number in range(1, 19)],
        "Se esperaban 18 reglas canónicas consecutivas",
    )
    profiles = indexed(catalog["profiles"])
    workflows = indexed(catalog["workflows"])
    require(workflows.keys() == WORKFLOWS, "Inventario de flujos distinto al contrato")
    check_documents(
        profiles, {"directors", "specialists"},
        ("Entradas", "Capacidades requeridas", "Entregables", "Límites", "Revisión"),
    )
    check_documents(
        workflows, {"workflows"},
        ("Roles", "Entradas", "Operaciones autorizadas", "Pasos", "Entregables",
         "Controles y condiciones de parada"),
    )
    used = set()
    for identifier, flow in workflows.items():
        primary = flow["primaryRoles"]
        roles = primary + flow["optionalRoles"]
        require(primary and len(roles) == len(set(roles)), f"Roles inválidos en {identifier}")
        require(set(roles) <= profiles.keys(), f"Rol no registrado en {identifier}")
        used.update(roles)
    require(used == profiles.keys(), "Hay perfiles sin flujos compatibles")
    require(TEMPLATES <= {file.name for file in (ROOT / "templates").glob("*.md")},
            "Faltan plantillas del contrato")
    print("PASS · 18 reglas canónicas numeradas")
    print(f"PASS · {len(profiles)} perfiles y {len(workflows)} flujos enlazados")
    print(f"PASS · {len(TEMPLATES)} plantillas requeridas")
    print(f"PASS · {check_links()} enlaces locales")


if __name__ == "__main__":
    main()
