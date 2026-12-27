"""Memória persistente (SQLite): fatos, vetores, procedimentos, histórico, lembretes e agenda."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..nlu.text import fold, norm_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fact_vectors(fact_id INTEGER PRIMARY KEY, embedder TEXT NOT NULL, vec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS procedures(
    trigger TEXT PRIMARY KEY, display TEXT NOT NULL, steps TEXT NOT NULL,
    created_at TEXT NOT NULL, uses INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, text TEXT, skill TEXT, ok INTEGER);
CREATE TABLE IF NOT EXISTS reminders(
    id INTEGER PRIMARY KEY, due TEXT NOT NULL, text TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'reminder',
    created_at TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY, uid TEXT UNIQUE, title TEXT NOT NULL, start TEXT NOT NULL, end TEXT,
    all_day INTEGER NOT NULL DEFAULT 0, location TEXT, notes TEXT, source TEXT NOT NULL DEFAULT 'local',
    rrule TEXT, exdates TEXT, notified_for TEXT);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class MemoryStore:
    def __init__(self, path: str | Path = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)  # o agendador roda em outra thread
        self._lock = threading.RLock()
        if str(path) != ":memory:":
            try:
                os.chmod(path, 0o600)  # dados pessoais: só o dono lê
            except OSError:
                pass
        with self._lock:
            self.db.execute("PRAGMA secure_delete = ON")  # o que é apagado não fica legível no arquivo
            self.db.executescript(SCHEMA)
            self.db.commit()

    def _run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.db.execute(sql, params)
            self.db.commit()
            return cur

    def _all(self, sql: str, params: tuple = ()) -> list:
        with self._lock:
            return self.db.execute(sql, params).fetchall()

    # ---- fatos ----
    def add_fact(self, text: str) -> int:
        return self._run("INSERT INTO facts(text, created_at) VALUES (?, ?)", (text.strip(), _now())).lastrowid

    def facts(self) -> list[tuple[int, str]]:
        return [(r[0], r[1]) for r in self._all("SELECT id, text FROM facts ORDER BY id")]

    def search_facts(self, query: str | None = None) -> list[str]:
        rows = [t for _, t in self.facts()]
        if not query:
            return rows
        tokens = [t for t in fold(query).split() if len(t) > 2]
        if not tokens:
            return rows
        return [r for r in rows if any(t in fold(r) for t in tokens)]

    def forget_facts(self, query: str) -> int:
        victims = set(self.search_facts(query))
        for text in victims:
            self.delete_fact_text(text)
        return len(victims)

    def delete_fact_text(self, text: str) -> None:
        for (fid,) in self._all("SELECT id FROM facts WHERE text = ?", (text,)):
            self._run("DELETE FROM fact_vectors WHERE fact_id = ?", (fid,))
        self._run("DELETE FROM facts WHERE text = ?", (text,))

    def get_vector(self, fact_id: int, embedder: str):
        row = self._all("SELECT vec FROM fact_vectors WHERE fact_id = ? AND embedder = ?", (fact_id, embedder))
        return json.loads(row[0][0]) if row else None

    def all_vectors(self, embedder: str) -> dict[int, object]:
        return {i: json.loads(v) for i, v in self._all("SELECT fact_id, vec FROM fact_vectors WHERE embedder = ?", (embedder,))}

    def set_vector(self, fact_id: int, embedder: str, vec) -> None:
        self._run("INSERT OR REPLACE INTO fact_vectors(fact_id, embedder, vec) VALUES (?,?,?)",
                  (fact_id, embedder, json.dumps(vec)))

    # ---- procedimentos ----
    def save_procedure(self, trigger: str, steps: list[str]) -> None:
        self._run("INSERT OR REPLACE INTO procedures(trigger, display, steps, created_at, uses) VALUES (?,?,?,?,0)",
                  (norm_key(trigger), trigger.strip(), json.dumps(steps, ensure_ascii=False), _now()))

    def get_procedure(self, trigger_key: str) -> list[str] | None:
        row = self._all("SELECT steps FROM procedures WHERE trigger = ?", (trigger_key,))
        if not row:
            return None
        self._run("UPDATE procedures SET uses = uses + 1 WHERE trigger = ?", (trigger_key,))
        return json.loads(row[0][0])

    def list_procedures(self) -> list[tuple[str, list[str]]]:
        return [(d, json.loads(s)) for d, s in self._all("SELECT display, steps FROM procedures ORDER BY display")]

    def delete_procedure(self, trigger: str) -> bool:
        return self._run("DELETE FROM procedures WHERE trigger = ?", (norm_key(trigger),)).rowcount > 0

    # ---- histórico ----
    def log_history(self, skill: str, ok: bool) -> None:
        """Só metadados: a frase do usuário nunca é gravada."""
        self._run("INSERT INTO history(ts, skill, ok) VALUES (?,?,?)", (_now(), skill, int(ok)))

    def purge_history(self, days: int) -> int:
        if days <= 0:
            return 0
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        return self._run("DELETE FROM history WHERE ts < ?", (cutoff,)).rowcount

    # ---- exportar e apagar ----
    TABLES = {"history": ("history",), "facts": ("fact_vectors", "facts"), "procedures": ("procedures",),
              "reminders": ("reminders",), "events": ("events",)}

    def export_data(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for table in ("facts", "procedures", "history", "reminders", "events"):
            with self._lock:
                cur = self.db.execute(f"SELECT * FROM {table}")
                names = [d[0] for d in cur.description]
                out[table] = [dict(zip(names, row)) for row in cur.fetchall()]
        return out

    def delete_data(self, target: str) -> int:
        groups = list(self.TABLES) if target == "all" else [target]
        total = 0
        for group in groups:
            for table in self.TABLES[group]:
                rows = self._run(f"DELETE FROM {table}").rowcount
                total += rows if table != "fact_vectors" else 0
        with self._lock:
            self.db.execute("VACUUM")
        return total

    # ---- lembretes e timers (horários locais, sem fuso) ----
    def add_reminder(self, due: datetime, text: str, kind: str = "reminder") -> int:
        return self._run("INSERT INTO reminders(due, text, kind, created_at) VALUES (?,?,?,?)",
                         (due.isoformat(timespec="seconds"), text, kind, _now())).lastrowid

    def due_reminders(self, now: datetime) -> list[dict]:
        rows = self._all("SELECT id, due, text, kind FROM reminders WHERE done = 0 AND due <= ? ORDER BY due",
                         (now.isoformat(timespec="seconds"),))
        return [{"id": i, "due": _dt(d), "text": t, "kind": k} for i, d, t, k in rows]

    def pending_reminders(self) -> list[dict]:
        rows = self._all("SELECT id, due, text, kind FROM reminders WHERE done = 0 ORDER BY due")
        return [{"id": i, "due": _dt(d), "text": t, "kind": k} for i, d, t, k in rows]

    def mark_reminder_done(self, rid: int) -> None:
        self._run("UPDATE reminders SET done = 1 WHERE id = ?", (rid,))

    def cancel_reminders(self, kind: str | None = None, match: str | None = None) -> int:
        n = 0
        for r in self.pending_reminders():
            if (kind is None or r["kind"] == kind) and (not match or fold(match) in fold(r["text"])):
                self.mark_reminder_done(r["id"])
                n += 1
        return n

    # ---- agenda ----
    def add_event(self, title: str, start: datetime, end: datetime | None = None, *, all_day: bool = False,
                  location: str = "", notes: str = "", source: str = "local", uid: str | None = None,
                  rrule: str | None = None, exdates: list[str] | None = None) -> int:
        return self._run(
            "INSERT OR REPLACE INTO events(uid, title, start, end, all_day, location, notes, source, rrule, exdates) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (uid or f"{uuid.uuid4()}@james", title, start.isoformat(timespec="seconds"),
             end.isoformat(timespec="seconds") if end else None, int(all_day), location, notes, source, rrule,
             json.dumps(exdates or []))).lastrowid

    def all_events(self) -> list[dict]:
        rows = self._all("SELECT id, uid, title, start, end, all_day, location, notes, source, rrule, exdates, "
                         "notified_for FROM events ORDER BY start")
        return [{"id": r[0], "uid": r[1], "title": r[2], "start": _dt(r[3]), "end": _dt(r[4]), "all_day": bool(r[5]),
                 "location": r[6] or "", "notes": r[7] or "", "source": r[8], "rrule": r[9],
                 "exdates": json.loads(r[10] or "[]"), "notified_for": r[11]} for r in rows]

    def delete_events(self, ids: list[int]) -> None:
        for i in ids:
            self._run("DELETE FROM events WHERE id = ?", (i,))

    def delete_source(self, source: str) -> None:
        self._run("DELETE FROM events WHERE source = ?", (source,))

    def mark_event_notified(self, event_id: int, occurrence_iso: str) -> None:
        self._run("UPDATE events SET notified_for = ? WHERE id = ?", (occurrence_iso, event_id))
