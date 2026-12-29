"""Cola SQLite de OmniForge. El trabajo se ejecuta fuera de las transacciones."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

DEFAULT_TIMEOUT = 300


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
            migrations = {
                "priority": "INTEGER NOT NULL DEFAULT 0", "workspace": "TEXT",
                "timeout_seconds": f"INTEGER NOT NULL DEFAULT {DEFAULT_TIMEOUT}",
                "deadline_at": "REAL", "cancel_requested_at": "REAL",
                "effects_started": "INTEGER NOT NULL DEFAULT 0",
            }
            for name, declaration in migrations.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {declaration}")
            db.execute("""
                CREATE TABLE IF NOT EXISTS job_history (
                    job_id TEXT NOT NULL REFERENCES jobs(id), event TEXT NOT NULL,
                    at REAL NOT NULL, detail TEXT
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS job_history_by_job ON job_history(job_id)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS worker_status (
                    id INTEGER PRIMARY KEY CHECK(id=1), pid INTEGER NOT NULL, child_pid INTEGER,
                    job_id TEXT REFERENCES jobs(id), heartbeat REAL NOT NULL, state TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS task_notices (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id), payload TEXT NOT NULL,
                    created_at REAL NOT NULL, delivered_at REAL, attempts INTEGER NOT NULL DEFAULT 0,
                    error TEXT
                )
            """)

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db

    @staticmethod
    def _validate(task, skill_policy, priority, timeout_seconds=DEFAULT_TIMEOUT):
        if not task.strip() or skill_policy not in ("auto", "off", "validate"):
            raise ValueError("Tarea vacía o política de skills inválida.")
        if type(priority) is not int or not -100 <= priority <= 100:
            raise ValueError("La prioridad debe ser un entero entre -100 y 100.")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 86400:
            raise ValueError("El plazo debe estar entre 1 y 86400 segundos.")

    @staticmethod
    def _event(db, job_id, event, detail=None):
        db.execute("INSERT INTO job_history VALUES(?,?,?,?)", (job_id,event,time.time(),detail))

    @staticmethod
    def _insert(db, task, solo, skill_policy, priority, workspace, timeout_seconds=DEFAULT_TIMEOUT):
        job_id = uuid4().hex
        db.execute("INSERT INTO jobs(id,task,solo,skill_policy,priority,workspace,timeout_seconds) VALUES(?,?,?,?,?,?,?)",
                   (job_id, task, solo, skill_policy, priority, workspace, timeout_seconds))
        TaskQueue._event(db, job_id, "queued")
        return job_id

    def enqueue(self, task, *, solo=False, skill_policy="auto", priority=0,
                timeout_seconds=DEFAULT_TIMEOUT):
        self._validate(task, skill_policy, priority, timeout_seconds)
        with self._connect() as db:
            return self._insert(db, task, solo, skill_policy, priority, str(Path.cwd().resolve()), timeout_seconds)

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
            db.execute("UPDATE jobs SET state='running',started_at=CURRENT_TIMESTAMP,deadline_at=? WHERE id=?",
                       (time.time() + row["timeout_seconds"], row["id"]))
            self._event(db, row["id"], "started")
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

    def ensure_deadline(self, job_id):
        with self._connect() as db:
            db.execute("UPDATE jobs SET deadline_at=?+timeout_seconds WHERE id=? AND deadline_at IS NULL",
                       (time.time(), job_id))
        return self.control(job_id)

    def control(self, job_id):
        with self._connect() as db:
            return dict(db.execute("SELECT deadline_at,cancel_requested_at,effects_started FROM jobs WHERE id=?",
                                   (job_id,)).fetchone())

    def mark_effect(self, job_id):
        with self._connect() as db:
            return db.execute("""
                UPDATE jobs SET effects_started=1 WHERE id=? AND state='running'
                  AND cancel_requested_at IS NULL AND (deadline_at IS NULL OR deadline_at>?)
            """, (job_id,time.time())).rowcount == 1

    def heartbeat(self, state, job_id=None, child_pid=None):
        with self._connect() as db:
            db.execute("""
                INSERT INTO worker_status VALUES(1,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET pid=excluded.pid,child_pid=excluded.child_pid,
                job_id=excluded.job_id,heartbeat=excluded.heartbeat,state=excluded.state
            """, (os.getpid(),child_pid,job_id,time.time(),state))

    def worker_status(self):
        with self._connect() as db:
            row = db.execute("SELECT * FROM worker_status WHERE id=1").fetchone()
        if row is None:
            return None
        return {**dict(row), "stale": row["state"] != "stopped" and time.time() - row["heartbeat"] > 5}

    @staticmethod
    def _notice(db, job_id, state, result, outcome):
        payload = json.dumps({"job_id": job_id, "state": state, "result": result, "outcome": outcome},
                             ensure_ascii=False)
        db.execute("INSERT OR IGNORE INTO task_notices(job_id,payload,created_at) VALUES(?,?,?)",
                   (job_id,payload,time.time()))

    def finish(self, job_id, state, result, outcome):
        if state not in ("completed", "failed", "review", "cancelled"):
            raise ValueError("Estado final inválido.")
        with self._connect() as db:
            updated = db.execute(
                "UPDATE jobs SET state=?,result=?,outcome=?,finished_at=CURRENT_TIMESTAMP "
                "WHERE id=? AND state='running'", (state, result, outcome, job_id),
            )
            if updated.rowcount != 1:
                raise ValueError("La tarea debe estar activa para finalizarla.")
            self._event(db, job_id, "finished", state)
            self._notice(db, job_id, state, result, outcome)

    def cancel(self, job_id):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state,cancel_requested_at FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row and row["state"] == "running":
                if row["cancel_requested_at"] is None:
                    db.execute("UPDATE jobs SET cancel_requested_at=? WHERE id=?", (time.time(),job_id))
                    self._event(db, job_id, "cancel_requested")
                return "cancel_requested"
            updated = db.execute(
                "UPDATE jobs SET state='cancelled',finished_at=CURRENT_TIMESTAMP, "
                "outcome=coalesce(outcome,'cancelled'),result=coalesce(result,'Tarea cancelada.') "
                "WHERE id=? AND state IN ('pending','review')", (job_id,),
            )
            if updated.rowcount != 1:
                raise ValueError("La tarea no admite cancelación.")
            self._event(db, job_id, "finished", "cancelled")
            self._notice(db, job_id, "cancelled", "Tarea cancelada.", "cancelled")
        return "cancelled"

    def recent(self):
        with self._connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,task,state,outcome,priority,created_at,deadline_at,cancel_requested_at "
                "FROM jobs ORDER BY rowid DESC LIMIT 50"
            )]

    def inspect(self, job_id):
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("Identificador de tarea inválido.")
        with self._connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            history = db.execute("SELECT event,at,detail FROM job_history WHERE job_id=? ORDER BY rowid",
                                 (job_id,)).fetchall()
        if row is None:
            raise ValueError("Tarea no encontrada.")
        return {**dict(row), "history": [dict(event) for event in history]}


def queue_for(config):
    return TaskQueue(Path(config.memory.path).parent / "task_queue.db")
