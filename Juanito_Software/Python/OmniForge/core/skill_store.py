"""Versioned procedures and validation outcomes. Never store raw tasks or DOM."""
from contextlib import contextmanager, closing
from pathlib import Path
import json
import sqlite3
import uuid


class SkillStore:
    def __init__(self, path, *, project=None):
        self.path = Path(path)
        self.project = project
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS skills(
                id TEXT PRIMARY KEY, title TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS variants(
                skill TEXT REFERENCES skills(id), goal TEXT, version INTEGER,
                recipe TEXT NOT NULL, state TEXT NOT NULL
                    CHECK(state IN ('candidate','active','suspended')),
                PRIMARY KEY(skill,goal,version));
            CREATE TABLE IF NOT EXISTS attempts(
                id TEXT PRIMARY KEY, skill TEXT, goal TEXT, version INTEGER,
                action TEXT, outcome TEXT, mode TEXT,
                at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(skill,goal,version) REFERENCES variants(skill,goal,version));
            CREATE TABLE IF NOT EXISTS skill_profiles(
                skill TEXT PRIMARY KEY REFERENCES skills(id),
                family TEXT, descriptor TEXT NOT NULL, parameters TEXT NOT NULL,
                model TEXT, vector TEXT);
            CREATE INDEX IF NOT EXISTS by_skill_family ON skill_profiles(family);
            CREATE TABLE IF NOT EXISTS skill_aliases(
                task_key TEXT PRIMARY KEY, skill TEXT NOT NULL REFERENCES skills(id));
            CREATE INDEX IF NOT EXISTS by_skill_alias ON skill_aliases(skill);
            CREATE INDEX IF NOT EXISTS by_variant ON attempts(skill,goal,version);
            CREATE TABLE IF NOT EXISTS skill_visibility(
                skill TEXT PRIMARY KEY REFERENCES skills(id) ON DELETE CASCADE,
                project TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS legacy_skill_stores(project TEXT PRIMARY KEY);
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.create_function("skill_project", 0, lambda: self.project, deterministic=True)
            db.execute("""
                CREATE TEMP VIEW visible_skills AS
                SELECT s.*, CASE WHEN p.project IS NULL THEN 'compartida' ELSE 'privada' END visibility
                FROM skills s LEFT JOIN skill_visibility p ON p.skill=s.id
                WHERE p.project IS NULL OR p.project=skill_project()
            """)
            with db:
                yield db

    @staticmethod
    def _latest(db, key, goal):
        return db.execute("""SELECT v.* FROM variants v JOIN visible_skills s ON s.id=v.skill
                          WHERE v.skill=? AND v.goal=? ORDER BY v.version DESC LIMIT 1""", (key,goal)).fetchone()

    @staticmethod
    def _guard(db,key):
        private = db.execute("SELECT 1 FROM skill_visibility WHERE skill=?", (key,)).fetchone()
        if private and not db.execute("SELECT 1 FROM visible_skills WHERE id=?", (key,)).fetchone():
            raise ValueError("Skill no disponible en este proyecto.")

    def set_private(self, key, private):
        if not self.project:
            raise ValueError("Selecciona un perfil registrado para cambiar la visibilidad.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM visible_skills WHERE id=?", (key,)).fetchone():
                raise ValueError("Skill no encontrada en este proyecto.")
            if private:
                db.execute("INSERT OR IGNORE INTO skill_visibility VALUES (?,?)", (key,self.project))
            else:
                db.execute("DELETE FROM skill_visibility WHERE skill=? AND project=?", (key,self.project))

    def get(self, key, goal):
        with self.db() as db:
            return self._latest(db,key,goal)

    @staticmethod
    def _record(db, row, action, outcome, mode, run_id):
        db.execute("""INSERT INTO attempts(id,skill,goal,version,action,outcome,mode)
                    VALUES(?,?,?,?,?,?,?)""",
                   (run_id,row["skill"],row["goal"],row["version"],action,outcome,mode))

    def observe(self, key, title, recipes, mode):
        # The same source UUID links the search and optional playback variants.
        source = uuid.uuid4().hex
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._guard(db,key)
            db.execute("INSERT OR IGNORE INTO skills VALUES(?,?)",(key,title))
            for goal, recipe in recipes.items():
                current = self._latest(db,key,goal)
                encoded = json.dumps(recipe,sort_keys=True)
                if current is None or current["state"] == "suspended":
                    version = current["version"] + 1 if current else 1
                    db.execute("INSERT INTO variants VALUES(?,?,?,?,'candidate')",
                               (key,goal,version,encoded))
                    current = self._latest(db,key,goal)
                if current["recipe"] == encoded:
                    self._record(db,current,"source","verified",mode,source+"-"+goal)

    def complete(self, rows, mode, success):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in rows:
                current = self._latest(db,row["skill"],row["goal"])
                if not current or current["version"] != row["version"] or current["state"] == "suspended":
                    continue
                db.execute("UPDATE variants SET state=? WHERE skill=? AND goal=? AND version=?",
                           ("active" if success else "suspended",row["skill"],row["goal"],row["version"]))
                self._record(db,row,"validate" if row["state"]=="candidate" else "reuse",
                             "verified" if success else "failed",mode,uuid.uuid4().hex)

    def list_current(self):
        with self.db() as db:
            return db.execute("""
              SELECT s.title,s.visibility,v.*,count(a.id) attempts FROM variants v
              JOIN visible_skills s ON s.id=v.skill LEFT JOIN attempts a
              USING(skill,goal,version)
              WHERE v.version=(SELECT max(x.version) FROM variants x
                WHERE x.skill=v.skill AND x.goal=v.goal)
              GROUP BY v.skill,v.goal,v.version ORDER BY s.title,v.goal
            """).fetchall()

    def active_metadata(self):
        """Lee el catálogo ligero sin devolver recetas ni cargas de datos."""
        with self.db() as db:
            return db.execute("""
                SELECT v.skill,v.goal,v.version,s.title,p.family,p.descriptor,
                    json_extract(v.recipe,'$.kind') kind,
                    json_extract(v.recipe,'$.schema') schema,
                    (SELECT json_group_array(json_extract(v.recipe,step.fullkey||'.tool'))
                     FROM json_each(v.recipe,'$.steps') step
                     WHERE step.type='object'
                     AND coalesce(json_extract(v.recipe,step.fullkey||'.dispatched'),1)
                     AND coalesce(json_extract(v.recipe,step.fullkey||'.result'),'returned')='returned') tools
                FROM variants v JOIN visible_skills s ON s.id=v.skill
                LEFT JOIN skill_profiles p ON p.skill=v.skill
                WHERE v.state='active' AND json_valid(v.recipe)
                  AND v.version=(SELECT max(x.version) FROM variants x
                                 WHERE x.skill=v.skill AND x.goal=v.goal)
                ORDER BY v.skill,v.goal
            """).fetchall()

    def record_guided(self, row, mode, fulfilled):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._latest(db, row["skill"], row["goal"])
            if current and current["version"] == row["version"] and current["state"] == "active":
                self._record(db,current,"guided_reuse","observed" if fulfilled else "failed",
                             mode,uuid.uuid4().hex)

    @staticmethod
    def _resolve_trace(db, key, family=None, embedding=None):
        # Legacy exact keys and aliases always win. Family only comes from a
        # strict contract, never from a nearest vector alone.
        if SkillStore._latest(db,key,"trace") is not None:
            return key
        alias = db.execute("""SELECT a.skill FROM skill_aliases a JOIN visible_skills s ON s.id=a.skill
                           WHERE a.task_key=?""", (key,)).fetchone()
        if alias:
            return alias["skill"]
        if family:
            rows = db.execute("""SELECT p.* FROM skill_profiles p JOIN visible_skills s ON s.id=p.skill
                              WHERE p.family=? ORDER BY p.rowid""",
                              (family,)).fetchall()
            if rows:
                if embedding:
                    from core.skill_intents import cosine
                    model, vector = embedding
                    ranked = []
                    for row in rows:
                        if row["model"] != model or not row["vector"]:
                            continue
                        try:
                            score = cosine(vector, json.loads(row["vector"]))
                        except ValueError:
                            continue
                        if score is not None and score >= .85:
                            ranked.append((score, row["skill"]))
                    if ranked:
                        return max(ranked)[1]
                # Deterministic contract equivalence still works offline.
                return rows[0]["skill"]
        return key

    def resolve_trace(self, key, family=None, embedding=None):
        with self.db() as db:
            return self._resolve_trace(db,key,family,embedding)

    def profile(self,key):
        with self.db() as db:
            row = db.execute("""SELECT p.family,p.descriptor,p.parameters FROM skill_profiles p
                             JOIN visible_skills s ON s.id=p.skill WHERE p.skill=?""",(key,)).fetchone()
            return dict(row) if row else None

    def has_profile_family(self, family):
        with self.db() as db:
            return db.execute("""SELECT 1 FROM skill_profiles p JOIN visible_skills s ON s.id=p.skill
                              WHERE p.family=? LIMIT 1""", (family,)).fetchone() is not None

    def record_direct(self,row,mode,success,alias=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._latest(db,row["skill"],row["goal"])
            if not current or current["version"] != row["version"] or current["state"] != "active":
                raise ValueError("La versión activa cambió durante la ejecución.")
            self._record(db,current,"direct_reuse","verified" if success else "failed",mode,uuid.uuid4().hex)
            if success and alias and alias != row["skill"]:
                if not self._latest(db,alias,"trace"):
                    db.execute("INSERT OR IGNORE INTO skill_aliases VALUES(?,?)",(alias,row["skill"]))

    def record_program_failure(self,row,mode):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._latest(db,row["skill"],row["goal"])
            if not current or current["version"] != row["version"]:
                raise ValueError("La versión cambió durante la ejecución.")
            self._record(db,current,"program_attempt","failed",mode,uuid.uuid4().hex)

    def profile_embedding(self, descriptor, model):
        with self.db() as db:
            row = db.execute("""SELECT p.vector FROM skill_profiles p JOIN visible_skills s ON s.id=p.skill
                             WHERE p.descriptor=? AND p.model=? AND p.vector IS NOT NULL LIMIT 1""",
                             (descriptor,model)).fetchone()
            return json.loads(row["vector"]) if row else None

    def similar_profiles(self, embedding, exclude=None, threshold=.85):
        """Other profiles are review suggestions only, never automatic merges."""
        if not embedding:
            return []
        from core.skill_intents import cosine
        model, vector = embedding
        with self.db() as db:
            rows = db.execute("""SELECT p.*,s.title FROM skill_profiles p JOIN visible_skills s ON s.id=p.skill
                              WHERE p.model=? AND p.vector IS NOT NULL""",
                              (model,)).fetchall()
            out = []
            for row in rows:
                if row["skill"] == exclude:
                    continue
                try:
                    score = cosine(vector,json.loads(row["vector"]))
                except ValueError:
                    continue
                if score is not None and score >= threshold:
                    out.append((score,row["skill"],row["title"]))
            return sorted(out,reverse=True)[:3]

    def observe_trace(self, key, title, recipe, mode, outcome, intent=None, embedding=None):
        """New version for changed procedure; aliases share a safe goal contract."""
        encoded = json.dumps(recipe,sort_keys=True,ensure_ascii=False)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            original_key = key
            self._guard(db,original_key)
            key = self._resolve_trace(db,key,intent.family if intent else None,embedding)
            db.execute("INSERT OR IGNORE INTO skills VALUES(?,?)",(key,title))
            # Upgrade legacy tool-chain titles on a fresh observation, without
            # overwriting a manually chosen name.
            db.execute("UPDATE skills SET title=? WHERE id=? AND title LIKE 'Procedimiento: %'",(title,key))
            if original_key != key:
                db.execute("INSERT OR IGNORE INTO skill_aliases VALUES(?,?)",(original_key,key))
            if intent:
                model, vector = embedding if embedding else (None,None)
                db.execute("""INSERT INTO skill_profiles VALUES(?,?,?,?,?,?)
                    ON CONFLICT(skill) DO UPDATE SET
                    model=COALESCE(excluded.model,skill_profiles.model),
                    vector=COALESCE(excluded.vector,skill_profiles.vector)
                    WHERE skill_profiles.descriptor=excluded.descriptor""",
                    (key,intent.family,intent.descriptor,json.dumps(intent.parameters),
                     model,json.dumps(vector) if vector is not None else None))
            latest = self._latest(db,key,"trace")
            if latest is None or latest["recipe"] != encoded or latest["state"] == "suspended":
                version = latest["version"]+1 if latest else 1
                db.execute("INSERT INTO variants VALUES(?,?,?,?,'candidate')",
                           (key,"trace",version,encoded))
            row = self._latest(db,key,"trace")
            self._record(db,row,"source",outcome,mode,uuid.uuid4().hex)
            self._activate_trace(db,row)
            return self._latest(db,key,"trace")

    @staticmethod
    def _activate_trace(db,row):
        n = db.execute("""SELECT count(*) FROM attempts WHERE skill=? AND goal=? AND version=?
                      AND action='source' AND outcome IN ('verified','user_confirmed')""",
                       (row["skill"],row["goal"],row["version"])).fetchone()[0]
        if n >= 2:
            db.execute("""UPDATE variants SET state='active'
                          WHERE skill=? AND goal=? AND version=? AND state='candidate'""",
                       (row["skill"],row["goal"],row["version"]))

    def confirm_trace(self,key):
        """Confirm the most recent source, once. Never rerun a tool."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._latest(db,key,"trace")
            if row is None:
                raise ValueError("Skill general no encontrada.")
            attempt = db.execute("""SELECT id,outcome FROM attempts WHERE skill=? AND goal=?
                AND version=? AND action='source' ORDER BY rowid DESC LIMIT 1""",
                (key,"trace",row["version"])).fetchone()
            if not attempt or attempt["outcome"]!="unverified":
                raise ValueError("La última ejecución ya está confirmada o verificada.")
            db.execute("UPDATE attempts SET outcome='user_confirmed' WHERE id=?",(attempt["id"],))
            self._activate_trace(db,row)
            return self._latest(db,key,"trace")

    def title(self,key):
        with self.db() as db:
            row = db.execute("SELECT title FROM visible_skills WHERE id=?",(key,)).fetchone()
            return row["title"] if row else key

    def inspect(self,key):
        with self.db() as db:
            rows = db.execute("""SELECT v.*,s.title,s.visibility FROM variants v JOIN visible_skills s ON s.id=v.skill
                WHERE v.skill=? ORDER BY v.goal,v.version DESC""",(key,)).fetchall()
            if not rows:
                return []
            profile = db.execute("SELECT family,descriptor,parameters,model FROM skill_profiles WHERE skill=?",(key,)).fetchone()
            semantic = dict(profile) if profile else None
            if semantic:
                semantic["parameters"] = json.loads(semantic["parameters"])
            return [{
                "semantic":semantic,
                "id":row["skill"], "title":row["title"], "goal":row["goal"],
                "visibility":row["visibility"],
                "version":row["version"],"state":row["state"],"procedure":json.loads(row["recipe"]),
                "attempts":[dict(a) for a in db.execute("""SELECT action,outcome,mode,at FROM attempts
                    WHERE skill=? AND goal=? AND version=? ORDER BY rowid""",
                    (key,row["goal"],row["version"]))],
            } for row in rows]

    def rename(self,key,title):
        title = title.strip()
        if not title or len(title)>120 or any(ord(c)<32 for c in title):
            raise ValueError("Nombre inválido (1 a 120 caracteres, una línea).")
        with self.db() as db:
            if db.execute("UPDATE skills SET title=? WHERE id IN (SELECT id FROM visible_skills WHERE id=?)",
                          (title,key)).rowcount != 1:
                raise ValueError("Skill no encontrada.")

    def delete(self,key):
        """Remove one exact skill, its versions, aliases and validation history."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._guard(db,key)
            tables = ("attempts","variants","skill_aliases","skill_profiles")
            exists = db.execute("SELECT 1 FROM skills WHERE id=?",(key,)).fetchone()
            # Prior manual SQL deletions may have left orphaned child rows.
            # Only repair the explicit ID, never sweep unrelated records.
            if not exists and not any(db.execute(f"SELECT 1 FROM {table} WHERE skill=? LIMIT 1",(key,)).fetchone()
                                      for table in tables):
                raise ValueError("Skill no encontrada.")
            for table in tables:
                db.execute(f"DELETE FROM {table} WHERE skill=?",(key,))
            db.execute("DELETE FROM skills WHERE id=?",(key,))
            if db.execute("SELECT 1 FROM skills WHERE id=?",(key,)).fetchone():
                raise RuntimeError("No se pudo confirmar la eliminación.")
