"""Conversaciones persistentes e índice de mensajes por proyecto."""

import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from core.file_lock import LockBusy, lock_file


DATABASE = "sessions.db"
HISTORY_TURNS = 6
HISTORY_CHARS = 12000


class SessionStore:
    def __init__(self, config):
        self.config = config
        self.retention_days = config.project.retention_days if config.project else 90
        self.path = Path(config.memory.path).resolve().parent / DATABASE
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db(prune=False) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, workspace TEXT NOT NULL,
                    solo INTEGER NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
                    policy_path TEXT, skill_policy TEXT NOT NULL,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_by_update ON sessions(updated_at);
                CREATE TABLE IF NOT EXISTS session_turns (
                    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    question TEXT NOT NULL, response TEXT, status TEXT NOT NULL, at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS session_turns_by_session ON session_turns(session_id,seq);
                CREATE VIRTUAL TABLE IF NOT EXISTS session_fts USING fts5(
                    question, response, content='session_turns', content_rowid='seq', tokenize='unicode61'
                );
                CREATE TRIGGER IF NOT EXISTS session_turns_insert AFTER INSERT ON session_turns BEGIN
                    INSERT INTO session_fts(rowid,question,response) VALUES(new.seq,new.question,new.response);
                END;
                CREATE TRIGGER IF NOT EXISTS session_turns_delete AFTER DELETE ON session_turns BEGIN
                    INSERT INTO session_fts(session_fts,rowid,question,response)
                    VALUES('delete',old.seq,old.question,old.response);
                END;
                CREATE TRIGGER IF NOT EXISTS session_turns_update AFTER UPDATE OF response ON session_turns BEGIN
                    INSERT INTO session_fts(session_fts,rowid,question,response)
                    VALUES('delete',old.seq,old.question,old.response);
                    INSERT INTO session_fts(rowid,question,response) VALUES(new.seq,new.question,new.response);
                END;
            """)

    @contextmanager
    def _db(self, *, prune=True):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                if prune and self.retention_days:
                    cutoff = time.time() - self.retention_days * 86400
                    if db.execute("SELECT 1 FROM sessions WHERE updated_at < ? LIMIT 1", (cutoff,)).fetchone():
                        db.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff,))
                        db.commit()
                yield db

    def create(self, title, workspace, *, solo, skill_policy):
        session_id = uuid4().hex
        now = time.time()
        workspace = Path(workspace).resolve(strict=True)
        if self.config.project and not workspace.is_relative_to(self.config.project.root):
            raise ValueError("El directorio de sesión queda fuera del proyecto.")
        with self._db() as db:
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)", (
                session_id, title.strip()[:160] or "Sesión", str(workspace), int(solo),
                self.config.llm.provider, self.config.llm.model, self.config.tools.policy_path, skill_policy, now, now,
            ))
            return self._session(db, session_id)

    @staticmethod
    def _session(db, session_id):
        row = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise ValueError("Sesión no encontrada en el proyecto activo.")
        return dict(row)

    def get(self, session_id):
        with self._db() as db:
            return self._session(db, session_id)

    def list(self):
        with self._db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 50")]

    def search(self, query):
        terms = re.findall(r"[^\W_]+", query)
        if not terms:
            raise ValueError("Introduce palabras para buscar en las sesiones.")
        match = " AND ".join(f'"{term[:100]}"' for term in terms[:12])
        with self._db() as db:
            return [dict(row) for row in db.execute("""
                SELECT t.session_id, t.id AS turn_id, s.title, t.at,
                       snippet(session_fts,-1,'[',']',' … ',20) AS excerpt
                FROM session_fts JOIN session_turns t ON t.seq=session_fts.rowid
                JOIN sessions s ON s.id=t.session_id
                WHERE session_fts MATCH ? ORDER BY rank, t.seq DESC LIMIT 50
            """, (match,))]

    def view(self, session_id):
        with self._db() as db:
            session = self._session(db, session_id)
            turns = [dict(row) for row in db.execute("""
                SELECT id,question,response,status,at FROM session_turns WHERE session_id=? ORDER BY seq
            """, (session_id,))]
        return {"session": session, "turns": turns}

    def export(self, session_id):
        if self.config.project and not self.config.project.export_sessions:
            raise ValueError("La exportación está deshabilitada en este proyecto.")
        return self.view(session_id)

    def run_turn(self, session_id, question, execute):
        try:
            with lock_file(self.path.with_suffix(".worker.db")):
                return self._run_turn(session_id, question, execute)
        except LockBusy as exc:
            raise ValueError("Ya hay una sesión ejecutando un turno en este proyecto.") from exc

    def _run_turn(self, session_id, question, execute):
        turn_id = uuid4().hex
        started = time.time()
        with self._db() as db:
            self._session(db, session_id)
            prior = db.execute("""
                SELECT substr(question,1,?) AS question, substr(response,1,?) AS response
                FROM session_turns WHERE session_id=? AND response IS NOT NULL
                ORDER BY seq DESC LIMIT ?
            """, (HISTORY_CHARS, HISTORY_CHARS, session_id, HISTORY_TURNS)).fetchall()
            db.execute("INSERT INTO session_turns(id,session_id,question,status,at) VALUES (?,?,?,?,?)",
                       (turn_id, session_id, question, "interrupted", started))
            db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (started, session_id))

        history = []
        remaining = HISTORY_CHARS
        for row in prior:
            if remaining < 2:
                break
            pair = (row["question"][:remaining // 2], row["response"][:remaining // 2])
            history.append(pair)
            remaining -= sum(map(len, pair))
        response, status = execute(list(reversed(history)), turn_id)
        with self._db() as db:
            db.execute("UPDATE session_turns SET response=?,status=? WHERE id=?", (response, status, turn_id))
            db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (time.time(), session_id))
        return response
