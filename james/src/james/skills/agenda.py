"""Agenda: eventos locais + importação de calendários iCalendar (.ics / endereço secreto do Google Agenda)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from ..agenda.ics import occurrences, parse_ics
from ..nlu.text import fold
from ..nlu.timeparse import format_when, parse_moment, split_what_when
from .base import Result, confirm, skill


MAX_LINES = 20  # um ano de agenda com eventos semanais não cabe na tela


def sync_sources(ctx, http=None) -> list[str]:
    """Baixa os .ics configurados e substitui os eventos de cada fonte. Devolve mensagens por URL."""
    from ..web.fetch import http_get

    get = http or http_get
    notes = []
    for url in ctx.config.get("calendar.ics_urls", []) or []:
        try:
            events = parse_ics(get(url, timeout=20)[0])
        except Exception as e:  # rede fora, URL errada...
            notes.append(f"{url[:40]}…: {e}")
            continue
        src = f"ics:{url}"
        ctx.memory.delete_source(src)
        for ev in events:
            ctx.memory.add_event(ev["title"], ev["start"], ev["end"], all_day=ev["all_day"], location=ev["location"],
                                 notes=ev["notes"], source=src, uid=f"{src}|{ev['uid']}", rrule=ev["rrule"], exdates=ev["exdates"])
        notes.append(f"{len(events)} eventos de {url[:40]}…")
    return notes


def import_ics_text(ctx, text: str, source: str = "import") -> int:
    events = parse_ics(text)
    for ev in events:
        ctx.memory.add_event(ev["title"], ev["start"], ev["end"], all_day=ev["all_day"], location=ev["location"],
                             notes=ev["notes"], source=source, uid=f"{source}|{ev['uid']}", rrule=ev["rrule"], exdates=ev["exdates"])
    return len(events)


def agenda_between(ctx, start: datetime, end: datetime) -> list[tuple[datetime, dict]]:
    items = []
    for ev in ctx.memory.all_events():
        for s, _ in occurrences(ev, start, end):
            items.append((s, ev))
    return sorted(items, key=lambda x: x[0])


def _next_month(d: datetime) -> datetime:
    return d.replace(year=d.year + d.month // 12, month=d.month % 12 + 1, day=1)


def _month_or_year(f: str, today: datetime) -> tuple[datetime, datetime, str, str] | None:
    following = bool(re.search(r"proximo|next|que vem", f))
    if re.search(r"\b(?:mes|month)\b", f):
        if following:
            start = _next_month(today)
            return start, _next_month(start), "no mês que vem", "next month"
        return today, _next_month(today), "neste mês", "this month"
    if re.search(r"\b(?:ano|year)\b", f):
        first = today.replace(year=today.year + 1, month=1, day=1)
        if following:
            return first, first.replace(year=first.year + 1), "no ano que vem", "next year"
        return today, first, "neste ano", "this year"
    return None


def day_range(text: str | None, now: datetime) -> tuple[datetime, datetime, str, str]:
    """(início, fim, rótulo pt, rótulo en) para frases como 'hoje', 'amanhã', 'esta semana', 'sexta', 'dia 25'."""
    f = fold(text or "hoje").strip()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    longer = _month_or_year(f, today)
    if longer:
        return longer
    if re.search(r"semana|week", f) and not re.search(r"proxima|next|que vem", f):
        return today, today + timedelta(days=7 - today.weekday()), "esta semana", "this week"
    if re.search(r"proxima semana|next week|proximos dias|next days|que vem", f):
        return today, today + timedelta(days=8), "nos próximos dias", "in the next days"
    m = parse_moment(f, now.replace(hour=0, minute=1))
    if m and m[2]["has_day"]:
        day = m[0].replace(hour=0, minute=0)
        return day, day + timedelta(days=1), format_when(day, now, "pt", False), format_when(day, now, "en", False)
    return today, today + timedelta(days=1), "hoje", "today"


def _line(ctx, s: datetime, ev: dict, now: datetime, multi_day: bool) -> str:
    when = ctx.t("dia todo", "all day") if ev["all_day"] else f"{s:%H:%M}"
    if multi_day:
        when = f"{format_when(s, now, ctx.lang, False)} {when}"
    place = f" ({ev['location']})" if ev["location"] else ""
    return f"• {when} — {ev['title']}{place}"


@skill(
    "agenda_query",
    description="Consulta a agenda (hoje, amanhã, semana, mês, ano, uma data)",
    category="agenda",
    params={"when": "período (opcional)"},
    priority=75,
    patterns=[
        r"(?:(?:me\s+)?(?:diga|fale|mostre|conte)(?:-me)?\s+)?(?:o\s+que\s+(?:eu\s+)?tenho|quais\s+(?:sao\s+)?(?:os\s+)?(?:meus\s+)?compromissos|minha\s+agenda|meus\s+compromissos|"
        r"tenho\s+(?:algo|algum\s+compromisso|compromissos|reuniao|reunioes)|qual\s+(?:e\s+)?a\s+minha\s+agenda)"
        r"(?:\s+(?:de|para|pra|na|no|em|da|do|nesta|neste|nessa|nesse|esta|este)?\s*(?P<when>.+))?",
        r"(?:what.?s\s+on\s+my\s+(?:calendar|schedule|agenda)|what\s+do\s+i\s+have|show\s+(?:me\s+)?my\s+(?:calendar|schedule|agenda)|"
        r"do\s+i\s+have\s+anything)(?:\s+(?:on\s+|for\s+)?(?P<when>.+))?",
    ],
    examples=["o que tenho amanhã", "minha agenda da semana"],
)
def agenda_query(ctx, when=None):
    now = datetime.now()
    start, end, label_pt, label_en = day_range(when, now)
    start = max(start, now - timedelta(hours=12)) if label_pt == "hoje" else start
    items = [(s, ev) for s, ev in agenda_between(ctx, start, end) if ev["all_day"] or s + timedelta(hours=1) >= now or label_pt != "hoje"]
    label = ctx.t(label_pt, label_en)
    if not items:
        return Result.success(ctx.t(f"Você não tem compromissos {label}.", f"You have nothing scheduled {label}."))
    multi = (end - start) > timedelta(days=1)
    lines = [_line(ctx, s, ev, now, multi) for s, ev in items[:MAX_LINES]]
    if len(items) > MAX_LINES:
        lines.append(ctx.t(f"… e mais {len(items) - MAX_LINES}. Pergunte por um período menor para ver todos.",
                           f"… and {len(items) - MAX_LINES} more. Ask about a shorter period to see them all."))
    head = ctx.t(f"{len(items)} compromisso(s) {label}:", f"{len(items)} event(s) {label}:")
    spoken = head + " " + "; ".join(f"{ev['title']} {'' if ev['all_day'] else s.strftime('às %H:%M') if ctx.lang == 'pt' else s.strftime('at %H:%M')}"
                                    for s, ev in items[:4])
    return Result.success(head + "\n" + "\n".join(lines), speak=spoken, count=len(items))


@skill(
    "next_event",
    description="Diz qual é o próximo compromisso",
    category="agenda",
    priority=75,
    patterns=[r"(?:qual\s+(?:e\s+)?(?:o\s+)?(?:meu\s+)?)?proximo\s+(?:compromisso|evento|reuniao)",
              r"what.?s\s+my\s+next\s+(?:event|meeting|appointment)|next\s+(?:event|meeting|appointment)"],
    examples=["qual meu próximo compromisso"],
)
def next_event(ctx):
    now = datetime.now()
    items = [(s, ev) for s, ev in agenda_between(ctx, now, now + timedelta(days=60)) if not ev["all_day"]]
    if not items:
        return Result.success(ctx.t("Nada marcado nos próximos 60 dias.", "Nothing scheduled in the next 60 days."))
    s, ev = items[0]
    return Result.success(ctx.t(f"Seu próximo compromisso é {ev['title']}, {format_when(s, now, 'pt')}.",
                                f"Your next event is {ev['title']}, {format_when(s, now, 'en')}."))


_IN_CALENDAR = re.compile(r"\s*\b(?:na|no|em|in|to|on)\s+(?:a\s+)?(?:minha|meu|my)\s+(?:agenda|calend[aá]rio|calendar)"
                          r"(?:\s+principal)?", re.I)


def _event_of(rest: str, now: datetime) -> tuple[str, datetime] | None:
    r = split_what_when(_IN_CALENDAR.sub("", rest), now)
    if r is None or not r[2].get("has_day") and not r[2].get("has_time"):
        return None
    return r[0], r[1]


def _preview_event(ctx, rest):
    found = _event_of(rest, datetime.now())
    if not found or not found[0]:
        return None
    when = format_when(found[1], datetime.now(), ctx.lang)
    return ctx.t(f"marcar '{found[0]}' para {when}", f"schedule '{found[0]}' for {when}")


@skill(
    "add_event",
    description="Marca um compromisso na agenda ('marque reunião com o time sexta às 15h')",
    category="agenda",
    params={"rest": "o quê e quando"},
    priority=57,
    preview=_preview_event,
    patterns=[
        r"(?:marque|marcar|agende|agendar|schedule|book)\s+(?:um\s+|uma\s+|a\s+|an?\s+)?(?P<rest>.+)",
        r"(?:adicione|adicionar|crie|criar|add|create|anote)\s+(?:um\s+|uma\s+|an?\s+)?(?:evento|compromisso|reuniao|consulta|event|meeting|appointment)\s+(?P<rest>.+)",
        r"(?:adicione|add|coloque|ponha|put)\s+(?P<rest>.+?)\s+(?:na|no|a\s+minha|in\s+my|to\s+my|on\s+my)\s+(?:agenda|calendario|calendar)",
    ],
    examples=["marque dentista dia 20 às 9h", "schedule lunch with Ana tomorrow at noon"],
)
def add_event(ctx, rest):
    now = datetime.now()
    found = _event_of(rest, now)
    if found is None:
        return Result.error(ctx.t("Quando? Ex.: 'marque dentista dia 20 às 9h'.", "When? E.g. 'schedule dentist on the 20th at 9am'."))
    what, start = found
    if not what:
        return Result.error(ctx.t("Marcar o quê? Diga o nome do compromisso.", "What should I schedule?"))
    minutes = int(ctx.config.get("calendar.default_minutes", 60))
    ctx.memory.add_event(what, start, start + timedelta(minutes=minutes))
    return Result.success(ctx.t(f"Marquei '{what}' para {format_when(start, now, 'pt')}.", f"Scheduled '{what}' for {format_when(start, now, 'en')}."))


@skill(
    "cancel_event",
    description="Remove um compromisso criado por aqui",
    category="agenda",
    params={"title": "parte do título"},
    priority=58,
    patterns=[r"(?:cancele|cancelar|apague|apagar|remova|desmarque|cancel|delete|remove)\s+(?:o\s+|a\s+|the\s+)?"
              r"(?:evento|compromisso|reuniao|consulta|event|meeting|appointment)\s+(?:de\s+|com\s+|sobre\s+|about\s+|with\s+)?(?P<title>.+)"],
    examples=["cancele o compromisso dentista"],
)
def cancel_event(ctx, title):
    q = fold(title)
    hits = [e for e in ctx.memory.all_events() if e["source"] == "local" and q in fold(e["title"])]
    if not hits:
        return Result.error(ctx.t("Não achei esse compromisso (só removo os criados pelo James).", "No such event (I only remove ones I created)."))
    names = ", ".join(e["title"] for e in hits)

    def do() -> Result:
        ctx.memory.delete_events([e["id"] for e in hits])
        return Result.success(ctx.t(f"Removi: {names}.", f"Removed: {names}."))

    return confirm(ctx, ctx.t(f"Remover {names}?", f"Remove {names}?"), do)
