"""Durable metadata for explicit workflows, separate from memory and skills.

A started but unverified effect is ambiguous even after a process exits.
This journal deliberately never replays it or stores raw file contents.
"""
from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3
import uuid
import re


class RunJournal:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS workflow_runs(
                id TEXT PRIMARY KEY, skill TEXT NOT NULL, schema INTEGER NOT NULL,
                mode TEXT NOT NULL, state TEXT NOT NULL
                    CHECK(state IN ('running','completed','failed','interrupted')),
                started_at TEXT DEFAULT CURRENT_TIMESTAMP,
                finished_at TEXT, error_type TEXT);
            CREATE TABLE IF NOT EXISTS workflow_steps(
                run_id TEXT REFERENCES workflow_runs(id), position INTEGER NOT NULL,
                tool TEXT NOT NULL, state TEXT NOT NULL
                    CHECK(state IN ('pending','started','verified','uncertain')),
                started_at TEXT, verified_at TEXT,
                PRIMARY KEY(run_id,position));
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path,timeout=5)) as db:
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            with db:
                yield db

    def start(self,bound,mode, *, run_id=None):
        run_id=run_id or uuid.uuid4().hex
        with self.db() as db:
            db.execute("INSERT INTO workflow_runs(id,skill,schema,mode,state) VALUES(?,?,?,?,'running')",
                       (run_id,bound.key,bound.recipe["schema"],mode))
            if bound.recipe["schema"] != 5:
                db.executemany("INSERT INTO workflow_steps(run_id,position,tool,state) VALUES(?,?,?,'pending')",
                               ((run_id,i,s["tool"]) for i,s in enumerate(bound.recipe["steps"],1)))
        return run_id

    def begin_dynamic_step(self, run_id, index, tool):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                INSERT INTO workflow_steps(run_id,position,tool,state,started_at)
                SELECT id,?,?,'started',CURRENT_TIMESTAMP FROM workflow_runs
                WHERE id=? AND schema=5 AND state='running'
                  AND (SELECT count(*) FROM workflow_steps WHERE run_id=? AND state='verified')=?
            """, (index, tool, run_id, run_id, index - 1))
            if row.rowcount != 1:
                raise RuntimeError("Transición de inicio de paso inválida.")

    def begin_step(self,run_id,index):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("""UPDATE workflow_steps SET state='started',started_at=CURRENT_TIMESTAMP
               WHERE run_id=? AND position=? AND state='pending'
               AND EXISTS(SELECT 1 FROM workflow_runs WHERE id=? AND state='running')
               AND NOT EXISTS(SELECT 1 FROM workflow_steps WHERE run_id=? AND position<? AND state!='verified')""",
               (run_id,index,run_id,run_id,index))
            if row.rowcount!=1:
                raise RuntimeError("Transición de inicio de paso inválida.")

    def verify_step(self,run_id,index):
        with self.db() as db:
            row=db.execute("""UPDATE workflow_steps SET state='verified',verified_at=CURRENT_TIMESTAMP
               WHERE run_id=? AND position=? AND state='started'
               AND EXISTS(SELECT 1 FROM workflow_runs WHERE id=? AND state='running')""",
               (run_id,index,run_id))
            if row.rowcount!=1:
                raise RuntimeError("Transición de verificación inválida.")

    def finish(self,run_id,state,error_type=None):
        if state not in ("completed","failed","interrupted"):
            raise ValueError("Estado final inválido.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if state=="completed":
                if db.execute("SELECT 1 FROM workflow_steps WHERE run_id=? AND state!='verified'",(run_id,)).fetchone():
                    raise RuntimeError("No todos los pasos están verificados.")
            else:
                db.execute("UPDATE workflow_steps SET state='uncertain' WHERE run_id=? AND state='started'",(run_id,))
            row=db.execute("""UPDATE workflow_runs SET state=?,finished_at=CURRENT_TIMESTAMP,error_type=?
                              WHERE id=? AND state='running'""",(state,error_type,run_id))
            if row.rowcount!=1:
                raise RuntimeError("Transición de finalización inválida.")

    def recent(self):
        with self.db() as db:
            return [dict(row) for row in db.execute("""
                SELECT r.*,count(s.position) total,
                  sum(CASE WHEN s.state='verified' THEN 1 ELSE 0 END) verified
                FROM workflow_runs r LEFT JOIN workflow_steps s ON s.run_id=r.id
                GROUP BY r.id ORDER BY r.started_at DESC,r.rowid DESC LIMIT 50""")]

    def inspect(self,run_id):
        if not re.fullmatch(r"[a-f0-9]{32}",run_id):
            raise ValueError("Identificador de ejecución inválido.")
        with self.db() as db:
            row=db.execute("SELECT * FROM workflow_runs WHERE id=?",(run_id,)).fetchone()
            if row is None:
                raise ValueError("Ejecución no encontrada.")
            return {**dict(row),"steps":[dict(s) for s in db.execute(
                "SELECT position,tool,state,started_at,verified_at FROM workflow_steps WHERE run_id=? ORDER BY position",(run_id,))]}

    def contains(self, run_id):
        with self.db() as db:
            return db.execute("SELECT 1 FROM workflow_runs WHERE id=?", (run_id,)).fetchone() is not None

    def interrupt_if_running(self, run_id, reason):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                UPDATE workflow_runs SET state='interrupted',finished_at=CURRENT_TIMESTAMP,error_type=?
                WHERE id=? AND state='running'
            """, (reason,run_id))
            if row.rowcount:
                db.execute("UPDATE workflow_steps SET state='uncertain' WHERE run_id=? AND state='started'",
                           (run_id,))


def journal_for(config):
    return RunJournal(Path(config.memory.path).parent/"workflow_runs.sqlite3")


def list_runs(config):
    runs=journal_for(config).recent()
    if not runs:
        print("No hay ejecuciones de flujos registradas.")
    for run in runs:
        note=" (en curso o sin finalización registrada; no se reanudará automáticamente)" if run["state"]=="running" else ""
        print(f"{run['id']} | {run['state']} | {run['verified']}/{run['total']} | {run['skill']}{note}")


def inspect_run(config,run_id):
    import json
    print(json.dumps(journal_for(config).inspect(run_id),ensure_ascii=False,indent=2))
    print("Un paso started/uncertain puede haber tenido efectos. Compruébalos antes de repetirlo.")
