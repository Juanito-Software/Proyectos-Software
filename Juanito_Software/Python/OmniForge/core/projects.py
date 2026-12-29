"""Selección del perfil local por el directorio de proyecto más específico."""

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

from config import ProjectConfig


def resolve_project(config, cwd=None, manifest=None):
    """Separa el estado persistente sin mover el almacén anterior."""
    cwd = Path(cwd or Path.cwd()).resolve()
    state_root = Path(config.memory.path).resolve().parent
    source = manifest or os.getenv("OMNIFORGE_PROJECTS")
    path = Path(source).expanduser() if source else state_root / "projects.json"
    if not path.is_absolute():
        raise ValueError("OMNIFORGE_PROJECTS debe ser una ruta absoluta.")
    if not source and not path.exists():
        return config
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or set(data) != {"projects"} or not isinstance(data["projects"], dict):
        raise ValueError("El registro de proyectos debe contener un objeto projects.")

    profiles = {}
    for location, options in data["projects"].items():
        root = (path.parent / location).resolve()
        if not location or root in profiles:
            raise ValueError("Hay una ruta de proyecto vacía o duplicada.")
        if not isinstance(options, dict) or set(options) - {
            "model", "tool_policy", "skills", "retention_days", "export_sessions",
        }:
            raise ValueError(f"Opciones inválidas del proyecto {location}.")
        for field in ("model", "tool_policy"):
            if field in options and (not isinstance(options[field], str) or not options[field].strip()):
                raise ValueError(f"{field} debe ser un texto no vacío en {location}.")
        skills = options.get("skills", "auto")
        days = options.get("retention_days", 90)
        export = options.get("export_sessions", True)
        if (skills not in ("auto", "off", "validate") or type(days) is not int or
                not 0 <= days <= 3650 or type(export) is not bool):
            raise ValueError(f"Preferencias de skills, retención o exportación inválidas en {location}.")
        profiles[root] = (options, ProjectConfig(root, state_root, path.resolve(), skills, days, export))

    root = max((root for root in profiles if cwd.is_relative_to(root)),
               key=lambda root: len(root.parts), default=None)
    if root is None:
        return config
    options, project = profiles[root]
    key = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()
    directory = state_root / "projects" / key
    if directory.resolve() != directory:
        raise ValueError("La carpeta de estado del proyecto debe permanecer en el almacén local.")
    policy_path = (str((path.parent / options["tool_policy"]).resolve())
                   if "tool_policy" in options else config.tools.policy_path)
    return replace(
        config, project=project,
        llm=replace(config.llm, model=options.get("model", config.llm.model)),
        tools=replace(config.tools, policy_path=policy_path),
        memory=replace(config.memory, path=str(directory / "memory.json")),
        evaluator=replace(config.evaluator, eval_dir=str(directory / "evaluations")),
        logging=replace(config.logging, log_dir=str(directory / "logs")),
    )


def skill_policy_for(config, requested=None):
    """Una sesión o comando puede restringir las skills del proyecto."""
    preference = config.project.skills if config.project else "auto"
    if "off" in (preference, requested):
        return "off"
    if "validate" in (preference, requested):
        return "validate"
    return "auto"
