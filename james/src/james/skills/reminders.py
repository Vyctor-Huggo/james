"""Timers, alarmes e lembretes. Persistem no SQLite; o agendador (processo aberto) avisa na hora."""
from __future__ import annotations

from datetime import datetime

from ..nlu.text import fold
from ..nlu.timeparse import extract_when, format_duration, format_when, split_what_when
from .base import Result, skill

_NOTE_OFF = ("\n(Atenção: o James precisa ficar aberto — `james`, `james-voice run` ou `james --daemon` — para avisar.)",
             "\n(Note: James must stay running — `james`, `james-voice run` or `james --daemon` — to alert you.)")


def _note(ctx) -> str:
    return "" if ctx.state.get("scheduler_running") else ctx.t(*_NOTE_OFF)


@skill(
    "set_timer",
    description="Cria um timer de contagem regressiva",
    category="tempo",
    params={"when": "duração, ex.: 5 minutos"},
    priority=86,
    atomic=True,
    patterns=[r"(?:(?:crie|defina|inicie|coloque|ponha|set|start|create)\s+)?(?:um\s+|uma\s+|a\s+)?(?:timer|cronometro|temporizador)"
              r"(?:\s+(?:de|for|com))?\s+(?P<when>.+)"],
    examples=["timer de 10 minutos", "set a timer for 5 minutes"],
)
def set_timer(ctx, when):
    now = datetime.now()
    r = extract_when(when, now)
    if not r or "duration" not in r[2]:
        return Result.error(ctx.t("Quanto tempo? Diga algo como 'timer de 10 minutos'.", "For how long? Try 'timer for 10 minutes'."))
    label = format_duration(r[2]["duration"], ctx.lang)
    ctx.memory.add_reminder(r[0], label, "timer")
    return Result.success(ctx.t(f"Timer de {label} ligado (toca às {r[0]:%H:%M}).", f"{label} timer started (rings at {r[0]:%H:%M}).") + _note(ctx))


@skill(
    "set_reminder",
    description="Cria lembretes e alarmes ('me lembre amanhã às 9 de ligar para o João')",
    category="tempo",
    params={"rest": "o quê e quando", "kind": "reminder | alarm"},
    choices={"kind": ("reminder", "alarm")},
    priority=86,
    atomic=True,
    patterns=[
        (r"me\s+(?:lembre|lembra|lembrar|avise|avisa|avisar)\s+(?P<rest>.+)", {"kind": "reminder"}),
        (r"(?:lembre|avise)-me\s+(?P<rest>.+)", {"kind": "reminder"}),
        (r"avise\s+(?P<rest>(?:em|daqui)\s+.+)", {"kind": "reminder"}),
        (r"(?:remind|alert|notify)\s+me\s+(?P<rest>.+)", {"kind": "reminder"}),
        (r"(?:crie|defina|coloque|ponha|set|create)\s+(?:um\s+|an?\s+)?(?:alarme|alarm)\s+(?:para|as|at|for)?\s*(?P<rest>.+)", {"kind": "alarm"}),
    ],
    examples=["me lembre em 20 minutos de tirar a roupa", "me lembre amanhã às 9 de ligar para o João", "defina um alarme para as 7h"],
)
def set_reminder(ctx, rest, kind="reminder"):
    now = datetime.now()
    r = split_what_when(rest, now)
    if r is None:
        return Result.error(ctx.t("Quando? Diga, por exemplo, 'em 10 minutos' ou 'amanhã às 9'.", "When? E.g. 'in 10 minutes' or 'tomorrow at 9'."))
    what, due, _ = r
    if due <= now:
        return Result.error(ctx.t("Esse horário já passou.", "That time has already passed."))
    ctx.memory.add_reminder(due, what, kind)
    when = format_when(due, now, ctx.lang)
    shown = f": {what}" if what else ""
    word = ctx.t("Alarme", "Alarm") if kind == "alarm" else ctx.t("Lembrete", "Reminder")
    return Result.success(ctx.t(f"{word} marcado para {when}{shown}.", f"{word} set for {when}{shown}.") + _note(ctx))


_LIST = (r"(?:quais\s+(?:sao\s+)?(?:os\s+)?meus\s+|liste\s+(?:os\s+)?(?:meus\s+)?|mostre\s+(?:os\s+)?(?:meus\s+)?|meus\s+|"
         r"what\s+are\s+my\s+|list\s+(?:my\s+)?|show\s+(?:my\s+)?)(?:lembretes|timers|alarmes|temporizadores|reminders|alarms|timers)")


@skill(
    "list_reminders",
    description="Lista timers e lembretes pendentes",
    category="tempo",
    priority=80,
    patterns=[_LIST, r"quanto\s+(?:tempo\s+)?falta(?:\s+(?:para|pro)\s+(?:o\s+)?(?:timer|lembrete))?",
              r"how\s+much\s+time\s+(?:is\s+)?left(?:\s+on\s+(?:the\s+)?timer)?"],
    examples=["quais são meus lembretes", "quanto falta para o timer"],
)
def list_reminders(ctx):
    now = datetime.now()
    items = ctx.memory.pending_reminders()
    if not items:
        return Result.success(ctx.t("Nenhum timer ou lembrete pendente.", "No pending timers or reminders."))
    lines = []
    for r in items:
        left = format_duration(r["due"] - now, ctx.lang) if r["due"] > now else ctx.t("agora", "now")
        what = ctx.t(f"timer de {r['text']}", f"{r['text']} timer") if r["kind"] == "timer" else (r["text"] or ctx.t("alarme", "alarm"))
        lines.append(f"• {what} — {format_when(r['due'], now, ctx.lang)} ({ctx.t('falta', 'in')} {left})")
    return Result.success("\n".join(lines), items=len(items))


@skill(
    "cancel_reminder",
    description="Cancela timers, alarmes ou lembretes",
    category="tempo",
    params={"kind": "timer | lembrete | alarme", "match": "texto do lembrete (opcional)"},
    choices={"kind": ("timer", "timers", "lembrete", "lembretes", "alarme", "alarmes", "reminder", "reminders",
                      "alarm", "alarms")},
    priority=80,
    patterns=[r"(?:cancele|cancelar|apague|apaga|remova|delete|cancel|stop)\s+(?:o\s+|os\s+|a\s+|as\s+|my\s+|the\s+|all\s+)?"
              r"(?P<kind>timers?|lembretes?|alarmes?|reminders?|alarms?)(?:\s+(?:de|sobre|about|of|for)\s+(?P<match>.+))?"],
    examples=["cancele o timer", "cancele o lembrete de ligar"],
)
def cancel_reminder(ctx, kind, match=None):
    k = fold(kind)
    wanted = "timer" if k.startswith("timer") else "alarm" if k.startswith(("alarm", "alarme")) else "reminder"
    n = ctx.memory.cancel_reminders(kind=wanted, match=match)
    if not n:
        return Result.error(ctx.t("Não achei nada para cancelar.", "I found nothing to cancel."))
    return Result.success(ctx.t(f"Cancelei {n} item(ns).", f"Cancelled {n} item(s)."))
