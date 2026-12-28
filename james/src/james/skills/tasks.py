"""Tarefas (listar, cancelar, retomar) e rotinas agendadas."""
from __future__ import annotations

import re

from ..nlu.text import norm_key
from .base import Result, confirm, skill

_DAYS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]


@skill(
    "list_tasks",
    description="Lista as tarefas (planos de vários passos) e o estado de cada uma",
    category="tarefas",
    priority=95,
    atomic=True,
    llm=False,
    patterns=[r"(?:tasks|tarefas|minhas\s+tarefas|liste\s+(?:as\s+)?(?:minhas\s+)?tarefas|list\s+(?:my\s+)?tasks)"],
    examples=["minhas tarefas"],
)
def list_tasks(ctx):
    items = ctx.memory.tasks()[-10:]
    if not items:
        return Result.success(ctx.t("Nenhuma tarefa registrada.", "No tasks yet."))
    return Result.success("\n".join(f"#{t['id']} [{t['state']}] {t['done']}/{t['total']} — {t['title']}" for t in items))


def _open_task(ctx, number: str):
    return next((t for t in ctx.memory.tasks() if t["id"] == int(number) and t["state"] not in ("concluida", "cancelada")), None)


@skill(
    "cancel_task",
    description="Cancela uma tarefa pendente",
    category="tarefas",
    params={"number": "número da tarefa"},
    priority=95,
    atomic=True,
    llm=False,
    patterns=[r"(?:cancele|cancelar|cancel)\s+(?:a\s+)?(?:tarefa|task)\s+#?(?P<number>\d+)"],
    examples=["cancele a tarefa 2"],
)
def cancel_task(ctx, number):
    if _open_task(ctx, number) is None:
        return Result.error(ctx.t("Não há tarefa pendente com esse número.", "No pending task with that number."))
    ctx.memory.update_task(int(number), "cancelada")
    return Result.success(ctx.t(f"Tarefa {number} cancelada.", f"Task {number} cancelled."))


@skill(
    "resume_task",
    description="Retoma uma tarefa que falhou ou foi interrompida, a partir do passo pendente",
    category="tarefas",
    params={"number": "número da tarefa"},
    priority=95,
    atomic=True,
    llm=False,
    patterns=[r"(?:retome|retomar|continue|continuar|resume)\s+(?:a\s+)?(?:tarefa|task)\s+#?(?P<number>\d+)"],
    examples=["retome a tarefa 2"],
)
def resume_task(ctx, number):
    task = _open_task(ctx, number)
    if task is None:
        return Result.error(ctx.t("Não há tarefa pendente com esse número.", "No pending task with that number."))
    return Result.success(ctx.t(f"Retomando '{task['title']}' no passo {task['done'] + 1}.",
                                f"Resuming '{task['title']}' at step {task['done'] + 1}."), resume=task["id"])


@skill(
    "add_routine",
    description="Agenda um procedimento ensinado para rodar sozinho em um horário",
    category="tarefas",
    params={"trigger": "nome do procedimento", "days": "quando", "hour": "hora", "minute": "minutos"},
    priority=92,
    atomic=True,
    llm=False,
    patterns=[r"(?:agende|agendar|crie)\s+(?:a\s+|uma\s+)?rotina\s+(?P<trigger>.+?)\s+"
              r"(?P<days>todo\s+dia|todos\s+os\s+dias|diariamente|(?:nos\s+)?dias\s+uteis|tod[ao]\s+(?:segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-feira)?)"
              r"\s+(?:as|a)\s+(?P<hour>\d{1,2})(?:(?::|h)(?P<minute>\d{2}))?(?:\s*h(?:oras?)?)?"],
    examples=["agende a rotina modo foco todo dia às 8h"],
)
def add_routine(ctx, trigger, days, hour, minute=None):
    if ctx.memory.get_procedure(norm_key(trigger)) is None:
        return Result.error(ctx.t(f"Não conheço o procedimento '{trigger}'. Ensine antes com 'ensine {trigger}'.",
                                  f"Unknown procedure '{trigger}'. Teach it first."))
    h, m = int(hour), int(minute or 0)
    if h > 23 or m > 59:
        return Result.error(ctx.t("Horário inválido.", "Invalid time."))
    if "uteis" in days:
        week = "01234"
    else:
        week = "".join(str(i) for i, d in enumerate(_DAYS) if re.search(rf"\b{d}\b", days)) or "0123456"

    def do() -> Result:
        rid = ctx.memory.add_routine(trigger, f"{h:02d}:{m:02d}", week)
        return Result.success(ctx.t(f"Rotina {rid} criada: '{trigger}', {days}, às {h:02d}:{m:02d}. Só roda com o James aberto.",
                                    f"Routine {rid} created at {h:02d}:{m:02d}. James must be running."))

    return confirm(ctx, ctx.t(f"Autorizar '{trigger}' a rodar sozinho {days} às {h:02d}:{m:02d}? "
                              "Passos sensíveis (terminal, apagar) serão pulados.",
                              f"Allow '{trigger}' to run by itself? Sensitive steps are skipped."), do)


@skill(
    "list_routines",
    description="Lista as rotinas agendadas",
    category="tarefas",
    priority=95,
    atomic=True,
    llm=False,
    patterns=[r"(?:rotinas|minhas\s+rotinas|liste\s+(?:as\s+)?(?:minhas\s+)?rotinas|routines)"],
    examples=["minhas rotinas"],
)
def list_routines(ctx):
    items = ctx.memory.routines()
    if not items:
        return Result.success(ctx.t("Nenhuma rotina agendada.", "No routines."))
    return Result.success("\n".join(
        f"#{r['id']} {r['at']} [{', '.join(_DAYS[int(d)][:3] for d in r['days'])}] — {r['trigger']}" for r in items))


@skill(
    "delete_routine",
    description="Apaga uma rotina agendada",
    category="tarefas",
    params={"number": "número da rotina"},
    priority=95,
    atomic=True,
    llm=False,
    patterns=[r"(?:apague|apagar|remova|cancele|delete)\s+(?:a\s+)?(?:rotina|routine)\s+#?(?P<number>\d+)"],
    examples=["apague a rotina 1"],
)
def delete_routine(ctx, number):
    if not ctx.memory.delete_routine(int(number)):
        return Result.error(ctx.t("Não achei essa rotina.", "No such routine."))
    return Result.success(ctx.t("Rotina apagada.", "Routine deleted."))
