"""Cola SQLite de OmniForge. El trabajo se ejecuta fuera de las transacciones."""

import os
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


@dataclass(frozen=True)
class Job:
    id: str
    task: str
    solo: bool
    skill_policy: str
    workspace: str | None


class WorkerBusy(ValueError):
    """Otro proceso tiene el control de la ejecución y reconciliación."""


class TaskQueue:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, solo INTEGER NOT NULL,
                    skill_policy TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending'
                        CHECK(state IN ('pending','running','completed','failed','cancelled','review')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    started_at TEXT, finished_at TEXT, result TEXT, outcome TEXT,
                    priority INTEGER NOT NULL DEFAULT 0, workspace TEXT
                )
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
            if "priority" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")
            if "workspace" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN workspace TEXT")

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db

    @staticmethod
    def _validate(task, skill_policy, priority):
        if not task.strip() or skill_policy not in ("auto", "off", "validate"):
            raise ValueError("Tarea vacía o política de skills inválida.")
        if type(priority) is not int or not -100 <= priority <= 100:
            raise ValueError("La prioridad debe ser un entero entre -100 y 100.")

    @staticmethod
    def _insert(db, task, solo, skill_policy, priority, workspace):
        job_id = uuid4().hex
        db.execute("INSERT INTO jobs(id,task,solo,skill_policy,priority,workspace) VALUES(?,?,?,?,?,?)",
                   (job_id, task, solo, skill_policy, priority, workspace))
        return job_id

    def enqueue(self, task, *, solo=False, skill_policy="auto", priority=0):
        self._validate(task, skill_policy, priority)
        with self._connect() as db:
            return self._insert(db, task, solo, skill_policy, priority, str(Path.cwd().resolve()))

    @staticmethod
    def _job(row):
        return Job(row["id"], row["task"], bool(row["solo"]), row["skill_policy"], row["workspace"])

    def claim(self):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE state='pending' "
                             "ORDER BY priority DESC,rowid LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET state='running',started_at=CURRENT_TIMESTAMP WHERE id=?",
                       (row["id"],))
            return self._job(row)

    @contextmanager
    def worker(self):
        """El SO libera el bloqueo también si el proceso se interrumpe."""
        with self.path.with_suffix(".worker.db").open("a+b") as lock:
            lock.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise WorkerBusy("Ya hay un trabajador de la cola activo.") from exc
            yield

    def running(self):
        with self._connect() as db:
            return [self._job(row) for row in db.execute("SELECT * FROM jobs WHERE state='running' ORDER BY rowid")]

    def finish(self, job_id, state, result, outcome):
        if state not in ("completed", "failed", "review"):
            raise ValueError("Estado final inválido.")
        with self._connect() as db:
            updated = db.execute(
                "UPDATE jobs SET state=?,result=?,outcome=?,finished_at=CURRENT_TIMESTAMP "
                "WHERE id=? AND state='running'", (state, result, outcome, job_id),
            )
            if updated.rowcount != 1:
                raise ValueError("La tarea debe estar activa para finalizarla.")

    def cancel(self, job_id):
        with self._connect() as db:
            updated = db.execute(
                "UPDATE jobs SET state='cancelled',finished_at=CURRENT_TIMESTAMP "
                "WHERE id=? AND state IN ('pending','review')", (job_id,),
            )
            if updated.rowcount != 1:
                raise ValueError("Solo se pueden cancelar tareas pendientes o en revisión.")
        return "cancelled"

    def recent(self):
        with self._connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,task,state,outcome,priority,created_at FROM jobs ORDER BY rowid DESC LIMIT 50"
            )]

    def inspect(self, job_id):
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("Identificador de tarea inválido.")
        with self._connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise ValueError("Tarea no encontrada.")
        return dict(row)


def queue_for(config):
    return TaskQueue(Path(config.memory.path).parent / "task_queue.db")
