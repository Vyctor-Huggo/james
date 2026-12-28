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
CREATE TABLE IF NOT EXISTS tasks(
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, steps TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS routines(
    id INTEGER PRIMARY KEY, trigger TEXT NOT NULL, at TEXT NOT NULL, days TEXT NOT NULL, last_run TEXT);
"""

# metadados dos fatos (bancos antigos ganham as colunas ao abrir)
_FACT_COLUMNS = {"category": "TEXT NOT NULL DEFAULT 'geral'", "origin": "TEXT NOT NULL DEFAULT 'usuario'",
                 "confidence": "REAL NOT NULL DEFAULT 1.0", "sensitive": "INTEGER NOT NULL DEFAULT 0",
                 "expires_at": "TEXT", "project": "TEXT"}
FINISHED = ("concluida", "cancelada")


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
            have = {r[1] for r in self.db.execute("PRAGMA table_info(facts)")}
            for name, kind in _FACT_COLUMNS.items():
                if name not in have:
                    self.db.execute(f"ALTER TABLE facts ADD COLUMN {name} {kind}")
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
    def add_fact(self, text: str, *, category: str = "geral", sensitive: bool = False, expires: datetime | None = None,
                 project: str | None = None, origin: str = "usuario", confidence: float = 1.0) -> int:
        return self._run(
            "INSERT INTO facts(text, created_at, category, origin, confidence, sensitive, expires_at, project) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (text.strip(), _now(), category, origin, confidence, int(sensitive),
             expires.isoformat(timespec="seconds") if expires else None, project)).lastrowid

    def fact_records(self) -> list[dict]:
        """Só os fatos ainda válidos, com os metadados."""
        rows = self._all("SELECT id, text, category, origin, confidence, sensitive, expires_at, project FROM facts "
                         "WHERE expires_at IS NULL OR expires_at > ? ORDER BY id",
                         (datetime.now().isoformat(timespec="seconds"),))
        keys = ("id", "text", "category", "origin", "confidence", "sensitive", "expires_at", "project")
        return [dict(zip(keys, r)) for r in rows]

    def facts(self) -> list[tuple[int, str]]:
        return [(r["id"], r["text"]) for r in self.fact_records()]

    def purge_expired_facts(self) -> None:
        for (text,) in self._all("SELECT text FROM facts WHERE expires_at <= ?",
                                 (datetime.now().isoformat(timespec="seconds"),)):
            self.delete_fact_text(text)

    # ---- tarefas (os passos só existem enquanto a tarefa não termina) ----
    def add_task(self, title: str, steps: list[dict]) -> int:
        return self._run("INSERT INTO tasks(title, steps, total, state, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                         (title, json.dumps(steps, ensure_ascii=False), len(steps), "executando", _now(), _now())).lastrowid

    def update_task(self, tid: int, state: str, done: int | None = None) -> None:
        self._run("UPDATE tasks SET state = ?, done = COALESCE(?, done), updated_at = ? WHERE id = ?",
                  (state, done, _now(), tid))
        if state in FINISHED:
            self._run("UPDATE tasks SET steps = '[]' WHERE id = ?", (tid,))

    def tasks(self) -> list[dict]:
        rows = self._all("SELECT id, title, steps, done, total, state FROM tasks ORDER BY id")
        return [{"id": i, "title": t, "steps": json.loads(s), "done": d, "total": n, "state": st}
                for i, t, s, d, n, st in rows]

    def interrupt_tasks(self) -> None:
        """O que ficou 'executando' de uma sessão anterior foi interrompido."""
        self._run("UPDATE tasks SET state = 'interrompida' WHERE state IN ('executando', 'aguardando')")

    def purge_tasks(self, days: int) -> None:
        if days > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
            self._run("DELETE FROM tasks WHERE updated_at < ?", (cutoff,))

    # ---- rotinas ----
    def add_routine(self, trigger: str, at: str, days: str) -> int:
        return self._run("INSERT INTO routines(trigger, at, days) VALUES (?,?,?)", (trigger, at, days)).lastrowid

    def routines(self) -> list[dict]:
        rows = self._all("SELECT id, trigger, at, days, last_run FROM routines ORDER BY at")
        return [{"id": i, "trigger": t, "at": a, "days": d, "last_run": r} for i, t, a, d, r in rows]

    def mark_routine_run(self, rid: int, day: str) -> None:
        self._run("UPDATE routines SET last_run = ? WHERE id = ?", (day, rid))

    def delete_routine(self, rid: int) -> bool:
        return self._run("DELETE FROM routines WHERE id = ?", (rid,)).rowcount > 0

    def search_facts(self, query: str | None = None) -> list[str]:
        rows = [t for _, t in self.facts()]
        if not query:
            return rows
        tokens = [t for t in fold(query).split() if len(t) > 2]
        if not tokens:
            return rows
        return [r for r in rows if any(t in fold(r) for t in tokens)]

    def delete_fact_text(self, text: str) -> None:
        for (fid,) in self._all("SELECT id FROM facts WHERE text = ?", (text,)):
            self._run("DELETE FROM fact_vectors WHERE fact_id = ?", (fid,))
        self._run("DELETE FROM facts WHERE text = ?", (text,))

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
        return json.loads(row[0][0])

    def count_procedure_use(self, trigger_key: str) -> None:
        self._run("UPDATE procedures SET uses = uses + 1 WHERE trigger = ?", (trigger_key,))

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

    def purge_done_reminders(self, days: int) -> int:
        if days <= 0:
            return 0
        cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")  # due é horário local
        return self._run("DELETE FROM reminders WHERE done = 1 AND due < ?", (cutoff,)).rowcount

    # ---- exportar e apagar ----
    TABLES = {"history": ("history",), "facts": ("fact_vectors", "facts"), "procedures": ("procedures",),
              "reminders": ("reminders",), "events": ("events",),
              "tasks": ("tasks",), "routines": ("routines",)}

    def export_data(self) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for table in ("facts", "procedures", "history", "reminders", "events", "tasks", "routines"):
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
