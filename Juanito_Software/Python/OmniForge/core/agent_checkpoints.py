"""Almacenamiento de checkpoints del agente, separado del diario de skills."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver


def checkpoint_path(config):
    return Path(config.memory.path).parent / "agent_checkpoints.db"


@contextmanager
def open_checkpoints(config):
    path = checkpoint_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10, check_same_thread=False)) as connection:
        saver = SqliteSaver(connection)
        saver.setup()
        connection.execute("PRAGMA synchronous=FULL")
        yield saver


def inspect_checkpoint(config, thread_id):
    if not re.fullmatch(r"[a-f0-9]{32}", thread_id):
        raise ValueError("Identificador de checkpoint inválido.")
    if not checkpoint_path(config).is_file():
        raise ValueError("Checkpoint no encontrado.")
    with open_checkpoints(config) as saver:
        item = saver.get_tuple({"configurable": {"thread_id": thread_id}})
    if item is None:
        raise ValueError("Checkpoint no encontrado.")
    values = item.checkpoint["channel_values"]
    summary = {
        "id": thread_id,
        "checkpoint": item.checkpoint["id"],
        "fecha": item.checkpoint["ts"],
        "estado": values.get("status"),
        "iteracion": values.get("iteration", 0),
        "paso_plan": values.get("plan_step"),
        "pasos_plan": len(values.get("plan", [])),
        "mensajes": len(values.get("messages", [])),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
