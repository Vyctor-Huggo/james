"""Agendador em segundo plano: dispara lembretes/timers e avisa de eventos próximos."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Callable

from ..agenda.ics import occurrences

log = logging.getLogger("james.scheduler")
EVENT_EVERY = 30


class Scheduler:
    def __init__(self, ctx, clock: Callable[[], datetime] = datetime.now, interval: float = 1.0):
        self.ctx, self.clock, self.interval = ctx, clock, interval
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.running = False

    # ---- uma passada (testável sem thread) ----
    def tick(self, now: datetime | None = None, events: bool = True) -> list[dict]:
        now = now or self.clock()
        ctx, fired = self.ctx, []
        for r in ctx.memory.due_reminders(now):
            ctx.memory.mark_reminder_done(r["id"])
            late = (now - r["due"]).total_seconds() > 120
            if r["kind"] == "timer":
                msg = ctx.t(f"⏰ Seu timer de {r['text']} terminou!", f"⏰ Your {r['text']} timer is done!")
            elif r["kind"] == "alarm":
                msg = ctx.t(f"⏰ Alarme! {r['text']}".strip(), f"⏰ Alarm! {r['text']}".strip())
            else:
                msg = ctx.t(f"⏰ Lembrete: {r['text']}", f"⏰ Reminder: {r['text']}")
            if late:
                msg += ctx.t(f" (era para {r['due']:%d/%m %H:%M})", f" (was due {r['due']:%m/%d %H:%M})")
            self._emit("reminder.due", msg, r["kind"], r["text"])
            fired.append({"id": r["id"], "message": msg})
        self._routines(now)
        minutes = int(ctx.config.get("calendar.notify_minutes", 10) or 0)
        if events and minutes > 0:
            for ev in ctx.memory.all_events():
                if ev["all_day"]:
                    continue
                for start, _ in occurrences(ev, now, now + timedelta(minutes=minutes)):
                    key = start.isoformat(timespec="seconds")
                    if start >= now and ev["notified_for"] != key:
                        ctx.memory.mark_event_notified(ev["id"], key)
                        mins = max(1, round((start - now).total_seconds() / 60))
                        msg = ctx.t(f"📅 Daqui a {mins} min: {ev['title']}", f"📅 In {mins} min: {ev['title']}")
                        self._emit("event.soon", msg, "event", ev["title"])
                        fired.append({"event": ev["id"], "message": msg})
        return fired

    def _routines(self, now: datetime) -> None:
        """Na hora marcada (com 10 min de tolerância: rotina perdida não roda horas depois)."""
        today = now.date().isoformat()
        for r in self.ctx.memory.routines():
            if r["last_run"] == today or str(now.weekday()) not in r["days"]:
                continue
            due = now.replace(hour=int(r["at"][:2]), minute=int(r["at"][3:]), second=0, microsecond=0)
            if due <= now < due + timedelta(minutes=10):
                self.ctx.bus.emit("routine.due", routine=r, day=today)

    def _emit(self, topic: str, message: str, kind: str, text: str) -> None:
        self.ctx.bus.emit(topic, message=message, kind=kind, text=text)
        try:
            self.ctx.adapter.notify("James", message)
        except Exception:
            log.exception("falha ao notificar")

    # ---- thread ----
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.running = True
        self.ctx.state["scheduler_running"] = True

        def loop() -> None:
            passes = 0
            while not self._stop.wait(self.interval):
                passes += 1
                try:  # lembretes a cada passada; a agenda (mais cara) a cada 30
                    self.tick(events=passes % EVENT_EVERY == 0)
                except Exception:
                    log.exception("scheduler.tick falhou")

        self._thread = threading.Thread(target=loop, daemon=True, name="james-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.running = False
        self.ctx.state["scheduler_running"] = False
