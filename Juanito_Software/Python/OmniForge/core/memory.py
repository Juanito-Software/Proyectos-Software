"""Memoria de tareas, hechos y sugerencias en SQLite, con FTS5 y Ollama."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4


class MemoryStore:
    def __init__(
        self,
        path: str,
        max_entries: int = 200,
        max_context_chars: int = 2000,
        n_recent: int = 8,
        max_facts: int = 50,
        semantic_threshold: int = 500,
        embedding_model: str = "nomic-embed-text",
        embedding_base_url: str = "http://localhost:11434",
    ) -> None:
        legacy_path = Path(path)
        self.path = legacy_path.with_suffix(".db") if legacy_path.suffix == ".json" else legacy_path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_entries = max_entries
        self.max_context_chars = max_context_chars
        self.n_recent = n_recent
        self.max_facts = max_facts
        self.semantic_threshold = semantic_threshold
        self.embedding_model = embedding_model
        self.embedding_base_url = embedding_base_url
        self._embedder = None
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
                    timestamp TEXT NOT NULL, task TEXT NOT NULL, result TEXT NOT NULL,
                    agents TEXT NOT NULL, embedding TEXT
                );
                CREATE TABLE IF NOT EXISTS notes (
                    seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY);
                CREATE VIRTUAL TABLE IF NOT EXISTS task_fts USING fts5(
                    task, result, content='tasks', content_rowid='seq', tokenize='unicode61'
                );
                CREATE TRIGGER IF NOT EXISTS tasks_insert AFTER INSERT ON tasks BEGIN
                    INSERT INTO task_fts(rowid, task, result) VALUES(new.seq, new.task, new.result);
                END;
                CREATE TRIGGER IF NOT EXISTS tasks_delete AFTER DELETE ON tasks BEGIN
                    INSERT INTO task_fts(task_fts, rowid, task, result)
                    VALUES('delete', old.seq, old.task, old.result);
                END;
            """)
            if legacy_path != self.path:
                self._migrate(db, legacy_path)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    @staticmethod
    def _migrate(db, path):
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM metadata WHERE key='legacy_json'").fetchone():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except json.JSONDecodeError:
            return
        if isinstance(data, list):
            data = {"tasks": data}
        if not isinstance(data, dict):
            return
        try:
            embed_path = path.with_suffix(".embeddings.json")
            embeddings = json.loads(embed_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            embeddings = {}
        if not isinstance(embeddings, dict):
            embeddings = {}

        for task in data.get("tasks", []):
            vector = embeddings.get(str(task["id"]))
            db.execute(
                "INSERT INTO tasks(id,timestamp,task,result,agents,embedding) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(id) DO NOTHING",
                (str(task["id"]), task["timestamp"], task["task"], task["result"],
                 json.dumps(task.get("agents_used", [])), json.dumps(vector) if vector else None),
            )
        facts = data.get("facts", [])
        hints = data.get("hints", [])
        if not hints:
            hints = [fact.removeprefix("[HINT] ") for fact in facts if fact.startswith("[HINT]")]
            facts = [fact for fact in facts if not fact.startswith("[HINT]")]
        for kind, texts in (("fact", facts), ("hint", hints)):
            db.executemany("INSERT INTO notes(kind,text) VALUES(?,?)", ((kind, text) for text in texts))
        db.execute("INSERT INTO metadata VALUES('legacy_json')")

    @staticmethod
    def _entry(row):
        return {
            "id": row["id"], "timestamp": row["timestamp"], "task": row["task"],
            "result": row["result"], "agents_used": json.loads(row["agents"]),
        }

    @property
    def _tasks(self):
        with self._db() as db:
            return [self._entry(row) for row in db.execute("SELECT * FROM tasks ORDER BY seq")]

    def __len__(self):
        with self._db() as db:
            return db.execute("SELECT count(*) FROM tasks").fetchone()[0]

    def add(self, task: str, result: str, agents_used: list[str] | None = None) -> None:
        entry_id = uuid4().hex
        timestamp = datetime.now().isoformat(timespec="seconds")
        with self._db() as db:
            db.execute("INSERT INTO tasks(id,timestamp,task,result,agents) VALUES(?,?,?,?,?)",
                       (entry_id, timestamp, task, result, json.dumps(agents_used or [])))
            db.execute("DELETE FROM tasks WHERE seq IN "
                       "(SELECT seq FROM tasks ORDER BY seq DESC LIMIT -1 OFFSET ?)",
                       (max(0, self.max_entries),))
        if len(self) >= max(1, self.semantic_threshold - 100):
            try:
                self._save_vector(entry_id, self._embed(task))
            except Exception:
                # La entrada persiste aunque el modelo local esté apagado.
                pass

    def _notes(self, kind):
        with self._db() as db:
            return [row["text"] for row in db.execute(
                "SELECT text FROM notes WHERE kind=? ORDER BY seq", (kind,),
            )]

    def _add_notes(self, kind, texts):
        added = []
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = [row["text"].lower() for row in db.execute(
                "SELECT text FROM notes WHERE kind=?", (kind,),
            )]
            for value in texts:
                text = value.strip()
                term = text.lower()
                if not term or any(term in other or other in term for other in current):
                    continue
                db.execute("INSERT INTO notes(kind,text) VALUES(?,?)", (kind, text))
                current.append(term)
                added.append(text)
            db.execute("DELETE FROM notes WHERE seq IN "
                       "(SELECT seq FROM notes WHERE kind=? ORDER BY seq DESC LIMIT -1 OFFSET ?)",
                       (kind, max(0, self.max_facts)))
        return added

    def add_fact(self, fact: str) -> bool:
        return bool(self._add_notes("fact", [fact]))

    def add_facts(self, facts: list[str]) -> list[str]:
        return self._add_notes("fact", facts)

    def add_hint(self, hint: str) -> bool:
        return bool(self._add_notes("hint", [hint]))

    @property
    def facts(self):
        return self._notes("fact")

    @property
    def hints(self):
        return self._notes("hint")

    def _embed(self, text):
        if self._embedder is None:
            from langchain_ollama import OllamaEmbeddings
            self._embedder = OllamaEmbeddings(
                model=self.embedding_model, base_url=self.embedding_base_url,
            )
        return self._embedder.embed_query(text)

    def _save_vector(self, task_id, vector):
        with self._db() as db:
            db.execute("UPDATE tasks SET embedding=? WHERE id=?",
                       (json.dumps(vector, allow_nan=False), task_id))

    def _semantic_search(self, query, top_k):
        import numpy as np

        query_vector = np.asarray(self._embed(query), dtype=np.float32)
        with self._db() as db:
            rows = db.execute("SELECT * FROM tasks ORDER BY seq").fetchall()
        scores = []
        for row in rows:
            vector = json.loads(row["embedding"]) if row["embedding"] else []
            if len(vector) != len(query_vector):
                vector = self._embed(row["task"])
                self._save_vector(row["id"], vector)
            vector = np.asarray(vector, dtype=np.float32)
            similarity = np.dot(vector, query_vector) / (np.linalg.norm(vector) *
                                                         np.linalg.norm(query_vector) + 1e-8)
            scores.append((similarity, row["seq"], row))
        selected = sorted(scores, reverse=True)[:top_k]
        return [self._entry(row) for _, _, row in sorted(selected, key=lambda match: match[1])]

    def _lexical_search(self, query):
        terms = re.findall(r"[^\W_]+", query)[:32]
        if not terms:
            return []
        expression = " OR ".join(f'"{term}"' for term in terms)
        with self._db() as db:
            rows = db.execute("""
                SELECT tasks.* FROM task_fts JOIN tasks ON tasks.seq=task_fts.rowid
                WHERE task_fts MATCH ? ORDER BY rank, tasks.seq DESC LIMIT ?
            """, (expression, self.n_recent)).fetchall()
        return [self._entry(row) for row in reversed(rows)]

    def _recent(self):
        with self._db() as db:
            rows = db.execute("SELECT * FROM tasks ORDER BY seq DESC LIMIT ?", (self.n_recent,)).fetchall()
        return [self._entry(row) for row in reversed(rows)]

    def get_context(self, query: str | None = None) -> str | None:
        parts = []
        hints, facts = self.hints, self.facts
        if hints:
            parts.append("[PLANNING HINTS — rules derived from past failures, follow these]\n"
                         + "\n".join(f"• {hint}" for hint in hints))
        if facts:
            parts.append("[SYSTEM FACTS — use these to inform decisions]\n"
                         + "\n".join(f"• {fact}" for fact in facts))

        relevant = []
        if query and self.n_recent > 0:
            if len(self) > self.semantic_threshold:
                try:
                    relevant = self._semantic_search(query, self.n_recent)
                except Exception:
                    # FTS5 sigue disponible cuando Ollama no responde.
                    pass
            relevant = relevant or self._lexical_search(query)
        recent = relevant or self._recent()
        if recent:
            label = "RELEVANT PAST SESSION LOG" if relevant else "PAST SESSION LOG"
            lines = []
            for entry in recent:
                ts = entry["timestamp"][:16].replace("T", " ")
                agents = ", ".join(entry["agents_used"]) or "?"
                lines.append(f"• [{ts}] ({agents}) previously completed: {entry['task'][:120]}\n"
                             f"  outcome: {entry['result'][:200]}")
            parts.append(f"[{label} — completed tasks, shown for context only. Do NOT re-execute these.]\n"
                         + "\n".join(lines))
        return "\n\n".join(parts)[:self.max_context_chars] if parts else None
