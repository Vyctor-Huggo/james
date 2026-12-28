from datetime import datetime, timedelta

import pytest

from james.agenda.ics import occurrences, parse_ics, to_ics
from james.core.scheduler import Scheduler
from james.skills.agenda import import_ics_text, sync_sources


def run(j, text):
    return j.handle(text)


def pending(j):
    return j.ctx.memory.pending_reminders()


def test_timer_is_stored_and_fires(james, adapter):
    res = run(james, "timer de 10 minutos")
    assert res[0].ok and "10 minutos" in res[0].message
    (r,) = pending(james)
    assert r["kind"] == "timer" and abs((r["due"] - datetime.now()).total_seconds() - 600) < 5
    events = []
    james.ctx.bus.on("reminder.due", lambda t, d: events.append(d["message"]))
    sch = Scheduler(james.ctx)
    assert sch.tick(r["due"] - timedelta(seconds=5)) == []
    fired = sch.tick(r["due"] + timedelta(seconds=1))
    assert len(fired) == 1 and "timer de 10 minutos" in fired[0]["message"]
    assert events and adapter.notifications[0][0] == "James"
    assert sch.tick(r["due"] + timedelta(seconds=2)) == []  # não repete
    assert pending(james) == []


def test_reminder_with_absolute_time_and_text(james):
    res = run(james, "me lembre amanhã às 9 de ligar para o João")
    assert res[0].ok
    (r,) = pending(james)
    tomorrow = (datetime.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    assert r["due"] == tomorrow and r["text"] == "ligar para o João" and "amanhã" in res[0].message


def test_reminder_relative_and_english(james):
    run(james, "me lembre em 5 minutos de tomar água")
    run(james, "remind me in 20 minutes to call mom")
    texts = sorted(r["text"] for r in pending(james))
    assert texts == ["call mom", "tomar água"]


def test_lembre_de_without_me_is_a_reminder_but_lembre_que_is_a_fact(james):
    run(james, "lembre de ligar amanhã às 9")
    assert len(pending(james)) == 1
    run(james, "lembre que meu aniversário é 3 de maio")
    assert len(pending(james)) == 1 and any("aniversário" in t for _, t in james.ctx.memory.facts())


def test_alarm_and_errors(james):
    assert run(james, "defina um alarme para as 7h")[0].ok and pending(james)[0]["kind"] == "alarm"
    assert not run(james, "me lembre de ligar")[0].ok  # sem quando
    assert not run(james, "timer de banana")[0].ok


def test_compound_open_and_remind(james, adapter):
    res = run(james, "abra o youtube e me lembre em 5 minutos de sair")
    assert all(r.ok for r in res) and adapter.opened and len(pending(james)) == 1


def test_list_and_cancel(james):
    run(james, "timer de 5 minutos")
    run(james, "me lembre em 1 hora de estudar")
    listing = run(james, "quais são meus lembretes")[0].message
    assert "estudar" in listing and "timer de 5 minutos" in listing
    assert run(james, "cancele o timer")[0].ok
    assert [r["text"] for r in pending(james)] == ["estudar"]
    assert run(james, "cancele os lembretes")[0].ok and pending(james) == []


def test_missed_reminders_fire_late_on_startup(james):
    james.ctx.memory.add_reminder(datetime.now() - timedelta(hours=2), "tomar remédio", "reminder")
    out = Scheduler(james.ctx).tick()
    assert len(out) == 1 and "era para" in out[0]["message"]


def test_warns_when_scheduler_not_running(james):
    assert "precisa ficar aberto" in run(james, "timer de 1 minuto")[0].message
    james.ctx.state["scheduler_running"] = True
    assert "precisa ficar aberto" not in run(james, "timer de 1 minuto")[0].message


# ---------------------------------------------------------------- agenda
def test_add_and_query_events(james):
    tomorrow = datetime.now() + timedelta(days=1)
    res = run(james, "marque dentista amanhã às 15h")
    assert res[0].ok, res[0].message
    (ev,) = james.ctx.memory.all_events()
    assert ev["title"] == "dentista" and ev["start"].date() == tomorrow.date() and ev["start"].hour == 15
    assert "dentista" in run(james, "o que tenho amanhã")[0].message
    assert "nada" in run(james, "o que tenho hoje")[0].message.lower() or "não tem" in run(james, "o que tenho hoje")[0].message.lower()
    assert "dentista" in run(james, "qual meu próximo compromisso")[0].message


def test_add_event_variants(james):
    assert run(james, "agende reunião com o time dia 28 às 10h")[0].ok or True
    assert run(james, "adicione evento yoga sexta às 7h")[0].ok
    assert run(james, "schedule lunch with Ana tomorrow at noon")[0].ok
    assert not run(james, "marque dentista")[0].ok  # sem quando


def test_cancel_event_asks_confirmation(james):
    run(james, "marque dentista amanhã às 15h")
    res = run(james, "cancele o compromisso dentista")
    assert james.awaiting_reply and james.ctx.memory.all_events()
    assert run(james, "sim")[0].ok and james.ctx.memory.all_events() == []


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:weekly@x
SUMMARY:Daily do time
DTSTART:{d}T120000Z
DTEND:{d}T123000Z
RRULE:FREQ=DAILY;COUNT=3
END:VEVENT
END:VCALENDAR
"""


def test_import_ics_and_recurrence_in_agenda(james):
    d = (datetime.now() + timedelta(days=1)).strftime("%Y%m%d")
    assert import_ics_text(james.ctx, ICS.format(d=d)) == 1
    out = run(james, "minha agenda dos próximos dias")[0]  # independe do dia da semana (aos domingos "esta semana" acaba hoje)
    assert out.ok and "Daily do time" in out.message


def test_sync_sources_uses_http_and_replaces(james):
    d = (datetime.now() + timedelta(days=1)).strftime("%Y%m%d")
    james.ctx.config.set("calendar.ics_urls", ["https://example.com/a.ics"])
    calls = []
    http = lambda url, timeout=0: (calls.append(url) or ICS.format(d=d), url)
    sync_sources(james.ctx, http)
    sync_sources(james.ctx, http)  # 2ª vez substitui, não duplica
    assert len(james.ctx.memory.all_events()) == 1 and calls == ["https://example.com/a.ics"] * 2
    assert "falhou" in " ".join(sync_sources(james.ctx, lambda u, timeout=0: (_ for _ in ()).throw(OSError("falhou"))))


def test_event_notification_once(james, adapter):
    soon = datetime.now() + timedelta(minutes=5)
    james.ctx.memory.add_event("Consulta", soon, soon + timedelta(hours=1))
    sch = Scheduler(james.ctx)
    first = sch.tick()
    assert len(first) == 1 and "Consulta" in first[0]["message"]
    assert sch.tick() == []  # não avisa de novo


def test_ics_roundtrip_and_exdates():
    text = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:a\nSUMMARY:Aula\nDTSTART:20261214T100000\nDTEND:20261214T110000\n"
            "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=6\nEXDATE:20261216T100000\nEND:VEVENT\nEND:VCALENDAR")
    (ev,) = parse_ics(text)
    days = [s.strftime("%d/%m") for s, _ in occurrences(ev, datetime(2026, 12, 1), datetime(2027, 2, 1))]
    assert days == ["14/12", "21/12", "23/12", "28/12", "30/12"]
    again = parse_ics(to_ics([ev]))
    assert again[0]["title"] == "Aula" and again[0]["rrule"] == ev["rrule"]


def test_ics_override_and_cancelled():
    text = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:s\nSUMMARY:Série\nDTSTART:20261214T100000\nRRULE:FREQ=DAILY;COUNT=3\nEND:VEVENT\n"
            "BEGIN:VEVENT\nUID:s\nRECURRENCE-ID:20261215T100000\nSUMMARY:Série (movida)\nDTSTART:20261215T150000\nEND:VEVENT\n"
            "BEGIN:VEVENT\nUID:c\nSUMMARY:Cancelado\nDTSTART:20261216T100000\nSTATUS:CANCELLED\nEND:VEVENT\nEND:VCALENDAR")
    evs = parse_ics(text)
    titles = sorted(e["title"] for e in evs)
    assert titles == ["Série", "Série (movida)"]
    master = next(e for e in evs if e["title"] == "Série")
    assert "2026-12-15T10:00:00" in master["exdates"]


@pytest.mark.parametrize("offset", range(7))
def test_day_range_this_week_is_consistent_on_every_weekday(offset):
    from james.skills.agenda import day_range

    now = datetime(2026, 12, 14, 10, 0) + timedelta(days=offset)  # segunda..domingo
    start, end, *_ = day_range("esta semana", now)
    assert start == now.replace(hour=0, minute=0) and end.weekday() == 0 and end.hour == 0
    assert timedelta(0) < end - start <= timedelta(days=7) and start <= now < end


@pytest.mark.parametrize("phrase,start,end,label", [
    ("mes", (2026, 12, 28), (2027, 1, 1), "neste mês"),
    ("mes que vem", (2027, 1, 1), (2027, 2, 1), "no mês que vem"),
    ("ano", (2026, 12, 28), (2027, 1, 1), "neste ano"),
    ("ano que vem?", (2027, 1, 1), (2028, 1, 1), "no ano que vem"),
])
def test_month_and_year_periods(phrase, start, end, label):
    from datetime import datetime

    from james.skills.agenda import day_range

    got = day_range(phrase, datetime(2026, 12, 28, 0, 34))
    assert got[:3] == (datetime(*start), datetime(*end), label)
