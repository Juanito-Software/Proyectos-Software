"""Programaciones persistentes que entregan trabajos a la cola de OmniForge."""

import re
from datetime import datetime, time, timedelta, timezone
from math import ceil, floor
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.task_queue import DEFAULT_TIMEOUT


def _utc_timestamp(date):
    if date.tzinfo is None or date.utcoffset() is None:
        raise ValueError("La fecha requiere zona horaria, por ejemplo +01:00 o Z.")
    return date.timestamp()


class Calendar:
    def __init__(self, clock, zone, weekdays="1234567"):
        if not isinstance(clock, str) or not re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", clock):
            raise ValueError("La hora local debe tener formato HH:MM.")
        if not isinstance(weekdays, str) or not re.fullmatch(r"[1-7]{1,7}", weekdays):
            raise ValueError("Los días se indican con números ISO del 1 (lunes) al 7 (domingo).")
        self.clock = time.fromisoformat(clock)
        try:
            self.zone = ZoneInfo(zone)
        except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Indica una zona IANA, por ejemplo Europe/Madrid.") from exc
        self.weekdays = "".join(sorted(set(weekdays)))

    def occurrence(self, stamp, direction):
        day = datetime.fromtimestamp(stamp, self.zone).date()
        for offset in range(15):
            candidate = day + timedelta(days=direction * offset)
            if str(candidate.isoweekday()) not in self.weekdays:
                continue
            wall_time = datetime.combine(candidate, self.clock)
            instant = int(wall_time.replace(tzinfo=self.zone, fold=0).timestamp())
            if datetime.fromtimestamp(instant, self.zone).replace(tzinfo=None) != wall_time:
                continue
            if direction * (instant - stamp) >= 0:
                return instant
        raise ValueError("No se encontró una ocurrencia válida del calendario.")


class Scheduler:
    def __init__(self, queue):
        self.queue = queue
        with queue._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, solo INTEGER NOT NULL,
                    skill_policy TEXT NOT NULL, priority INTEGER NOT NULL,
                    next_due INTEGER NOT NULL, interval_seconds INTEGER,
                    state TEXT NOT NULL CHECK(state IN ('active','paused','completed','cancelled')),
                    workspace TEXT
                );
                CREATE TABLE IF NOT EXISTS schedule_occurrences (
                    schedule_id TEXT NOT NULL REFERENCES schedules(id),
                    due_at INTEGER NOT NULL,
                    job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id),
                    PRIMARY KEY(schedule_id, due_at)
                );
                CREATE INDEX IF NOT EXISTS schedules_by_due ON schedules(state,next_due);
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(schedules)")}
            migrations = {"workspace": "TEXT", "local_time": "TEXT", "zone": "TEXT", "weekdays": "TEXT",
                          "timeout_seconds": f"INTEGER NOT NULL DEFAULT {DEFAULT_TIMEOUT}"}
            for name, declaration in migrations.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE schedules ADD COLUMN {name} {declaration}")

    def create(self, task, when, *, interval=None, solo=False, skill_policy="auto", priority=0,
               timeout_seconds=DEFAULT_TIMEOUT, local_time=None, zone=None, weekdays="1234567", now=None):
        self.queue._validate(task, skill_policy, priority, timeout_seconds)
        if interval is not None and (type(interval) is not int or not 1 <= interval <= 31_536_000):
            raise ValueError("El intervalo debe estar entre un segundo y 365 días.")
        if local_time is not None:
            if when is not None or interval is not None:
                raise ValueError("El calendario es independiente de la fecha y el intervalo fijo.")
            calendar = Calendar(local_time, zone, weekdays)
            next_due = calendar.occurrence(ceil(_utc_timestamp(now or datetime.now(timezone.utc))), 1)
            weekdays = calendar.weekdays
        else:
            if when is None or zone is not None or weekdays != "1234567":
                raise ValueError("Indica una fecha con zona o un calendario local completo.")
            next_due = ceil(_utc_timestamp(when))
        schedule_id = uuid4().hex
        with self.queue._connect() as db:
            db.execute("INSERT INTO schedules(id,task,solo,skill_policy,priority,next_due,interval_seconds,"
                       "state,workspace,timeout_seconds,local_time,zone,weekdays) "
                       "VALUES(?,?,?,?,?,?,?,'active',?,?,?,?,?)",
                       (schedule_id, task, solo, skill_policy, priority, next_due, interval,
                        str(Path.cwd().resolve()), timeout_seconds, local_time, zone, weekdays))
        return schedule_id

    def tick(self, now=None):
        """Encola como máximo la última ocurrencia vencida de cada programación."""
        now = floor(_utc_timestamp(now if now is not None else datetime.now(timezone.utc)))
        jobs = []
        with self.queue._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            schedules = db.execute(
                "SELECT * FROM schedules WHERE state='active' AND next_due<=? "
                "ORDER BY priority DESC,next_due,rowid", (now,),
            ).fetchall()
            for schedule in schedules:
                key, due = schedule["id"], schedule["next_due"]
                interval = schedule["interval_seconds"]
                next_due = None
                if interval is not None:
                    due += ((now - due) // interval) * interval
                    next_due = due + interval
                elif schedule["local_time"] is not None:
                    calendar = Calendar(schedule["local_time"], schedule["zone"], schedule["weekdays"])
                    due, next_due = calendar.occurrence(now, -1), calendar.occurrence(now + 1, 1)
                if next_due is not None:
                    db.execute("UPDATE schedules SET next_due=? WHERE id=?", (next_due, key))
                    outstanding = db.execute("""
                        SELECT 1 FROM schedule_occurrences o JOIN jobs j ON j.id=o.job_id
                        WHERE o.schedule_id=? AND j.state IN ('pending','running','review')
                    """, (key,)).fetchone()
                    if outstanding:
                        continue
                else:
                    db.execute("UPDATE schedules SET state='completed' WHERE id=?", (key,))
                job_id = self.queue._insert(db, schedule["task"], schedule["solo"],
                                            schedule["skill_policy"], schedule["priority"], schedule["workspace"],
                                            schedule["timeout_seconds"])
                db.execute("INSERT INTO schedule_occurrences VALUES(?,?,?)", (key, due, job_id))
                jobs.append(job_id)
        return jobs

    def change(self, schedule_id, state):
        allowed = {"paused": ("active",), "active": ("paused",), "cancelled": ("active", "paused")}
        if state not in allowed:
            raise ValueError("Estado de programación inválido.")
        with self.queue._connect() as db:
            current = db.execute("SELECT state FROM schedules WHERE id=?", (schedule_id,)).fetchone()
            if not current or current["state"] not in allowed[state]:
                raise ValueError("La programación no existe o no admite esa transición.")
            updated = db.execute("UPDATE schedules SET state=? WHERE id=? AND state=?",
                                 (state, schedule_id, current["state"]))
            if updated.rowcount != 1:
                raise ValueError("El estado de la programación cambió durante la operación.")

    def recent(self):
        with self.queue._connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM schedules ORDER BY rowid DESC LIMIT 50")]

    def inspect(self, schedule_id):
        if not re.fullmatch(r"[a-f0-9]{32}", schedule_id):
            raise ValueError("Identificador de programación inválido.")
        with self.queue._connect() as db:
            row = db.execute("SELECT * FROM schedules WHERE id=?", (schedule_id,)).fetchone()
            if row is None:
                raise ValueError("Programación no encontrada.")
            occurrences = db.execute("SELECT due_at,job_id FROM schedule_occurrences "
                                     "WHERE schedule_id=? ORDER BY due_at DESC LIMIT 50",
                                     (schedule_id,)).fetchall()
        return {**dict(row), "occurrences": [dict(item) for item in occurrences]}
