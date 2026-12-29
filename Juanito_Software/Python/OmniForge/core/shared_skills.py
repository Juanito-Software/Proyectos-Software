"""Consolida una sola vez los almacenes anteriores de los perfiles."""

import json
import re
import sqlite3
from contextlib import closing
from itertools import groupby
from pathlib import Path

from core.skill_store import SkillStore


DATABASE = "skills.db"
LEGACY_DATABASE = "procedures.sqlite3"


def shared_store(config):
    profile_directory = Path(config.memory.path).resolve().parent
    root = config.project.state_root if config.project else profile_directory
    store = SkillStore(root / DATABASE, project=profile_directory.name if config.project else None)
    with store.db() as db:
        migrated = {row["project"] for row in db.execute("SELECT project FROM legacy_skill_stores")}
    legacy = root / LEGACY_DATABASE
    if "default" not in migrated and legacy.is_file() and legacy.resolve() == legacy:
        _merge(store, legacy, "default")
    sources = root / "projects"
    if sources.is_dir():
        for path in sorted(sources.glob(f"*/{LEGACY_DATABASE}")):
            project = path.parent.name
            if project not in migrated and re.fullmatch(r"[a-f0-9]{64}", project) and path.resolve() == path:
                _merge(store, path, project)
    return store


def _merge(store, path, project):
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM legacy_skill_stores WHERE project=?", (project,)).fetchone():
            return
        private = {row["skill"] for row in db.execute("SELECT skill FROM skill_visibility")}
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as old:
            old.row_factory = sqlite3.Row
            old.execute("BEGIN")
            titles = {row["id"]: row["title"] for row in old.execute("SELECT id,title FROM skills")
                      if row["id"] not in private}
            db.executemany("INSERT OR IGNORE INTO skills VALUES(?,?)", titles.items())
            versions = _merge_versions(db, old, titles)
            for attempt in old.execute("SELECT id,skill,goal,version,action,outcome,mode,at FROM attempts"):
                version = versions.get((attempt["skill"], attempt["goal"], attempt["version"]))
                if version is not None:
                    db.execute("INSERT OR IGNORE INTO attempts VALUES(?,?,?,?,?,?,?,?)", (
                        attempt["id"], attempt["skill"], attempt["goal"], version, attempt["action"],
                        attempt["outcome"], attempt["mode"], attempt["at"],
                    ))
            profiles = old.execute("SELECT skill,family,descriptor,parameters,model,vector FROM skill_profiles")
            db.executemany("INSERT OR IGNORE INTO skill_profiles VALUES(?,?,?,?,?,?)",
                           (tuple(row) for row in profiles if row["skill"] in titles))
            aliases = old.execute("SELECT task_key,skill FROM skill_aliases")
            db.executemany("INSERT OR IGNORE INTO skill_aliases VALUES(?,?)",
                           (tuple(row) for row in aliases if row["skill"] in titles))
        db.execute("INSERT INTO legacy_skill_stores VALUES(?)", (project,))


def _merge_versions(db, old, titles):
    mapped = {}
    source = old.execute("SELECT skill,goal,version,recipe,state FROM variants ORDER BY skill,goal,version")
    for (skill, goal), versions in groupby(source, key=lambda row: (row["skill"], row["goal"])):
        if skill not in titles:
            continue
        current = db.execute("""SELECT version,recipe,state FROM variants WHERE skill=? AND goal=?
                             ORDER BY version DESC LIMIT 1""", (skill, goal)).fetchone()
        head = current["version"] if current else 0
        signature = _signature(current) if current else None
        original_signature = signature
        for row in versions:
            incoming = _signature(row)
            if incoming != signature:
                head += 1
                db.execute("INSERT INTO variants VALUES(?,?,?,?,?)", (skill, goal, head, row["recipe"], row["state"]))
                signature = incoming
            mapped[(skill, goal, row["version"])] = head
        # Los estados ya decididos en el catálogo común prevalecen frente al historial de otro perfil.
        if current and current["state"] in ("active", "suspended") and signature != original_signature:
            db.execute("INSERT INTO variants VALUES(?,?,?,?,?)",
                       (skill, goal, head + 1, current["recipe"], current["state"]))
    return mapped


def _signature(row):
    try:
        recipe = json.dumps(json.loads(row["recipe"]), sort_keys=True)
    except ValueError:
        recipe = row["recipe"]
    return recipe, row["state"]
