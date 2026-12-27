from __future__ import annotations

from datetime import datetime

from ..nlu.patterns import PQ
from .base import Result, skill

_WEEKDAYS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
           "setembro", "outubro", "novembro", "dezembro"]


def _gb(n: float) -> str:
    return f"{n / 1024 ** 3:.1f} GB"


@skill(
    "system_info",
    description="Hora, data e informações do sistema (CPU, memória, disco, bateria)",
    category="informação",
    params={"what": "time | date | cpu | memory | disk | battery | summary"},
    priority=70,
    choices={"what": ("time", "date", "cpu", "memory", "disk", "battery", "summary")},
    patterns=[
        (r"(?:que\s+horas?\s+(?:sao|e)(?:\s+agora)?|qual\s+(?:e\s+)?a\s+hora(?:\s+atual)?|hora\s+atual|horas|"
         r"what\s+time\s+is\s+it(?:\s+now)?|what.?s\s+the\s+time|current\s+time|time)", {"what": "time"}),
        (r"(?:que\s+dia\s+(?:e\s+)?hoje|qual\s+(?:e\s+)?a\s+data(?:\s+de\s+hoje)?|data(?:\s+de\s+hoje)?|"
         r"what\s+(?:day|date)\s+is\s+(?:it|today)|what.?s\s+(?:the\s+)?date|today.?s\s+date|date)", {"what": "date"}),
        (rf"{PQ}(?:uso\s+d[ea]\s+)?(?:cpu|processador|processor)(?:\s+usage)?", {"what": "cpu"}),
        (rf"{PQ}(?:uso\s+d[ea]\s+)?(?:memoria(?:\s+ram)?|ram|memory)(?:\s+usage|\s+usada|\s+livre|\s+free)?", {"what": "memory"}),
        (rf"{PQ}(?:espaco\s+(?:livre\s+)?(?:em\s+|no\s+)?disco|uso\s+do\s+disco|disco|disk(?:\s+space|\s+usage)?|storage)", {"what": "disk"}),
        (rf"{PQ}(?:nivel\s+da\s+)?(?:bateria|battery)(?:\s+level)?", {"what": "battery"}),
        (r"(?:status(?:\s+do\s+sistema)?|informacoes\s+do\s+sistema|system\s+(?:status|info(?:rmation)?))", {"what": "summary"}),
    ],
    examples=["que horas são", "qual o uso da cpu", "quanto de memória livre", "status do sistema"],
)
def system_info(ctx, what):
    now = datetime.now()
    if what == "time":
        return Result.success(ctx.t(f"Agora são {now:%H:%M}.", f"It's {now:%I:%M %p}."))
    if what == "date":
        pt = f"Hoje é {_WEEKDAYS[now.weekday()]}, {now.day} de {_MONTHS[now.month - 1]} de {now.year}."
        return Result.success(ctx.t(pt, f"Today is {now:%A, %B} {now.day}, {now.year}."))
    s = ctx.adapter.stats()
    parts: dict[str, tuple[str, str]] = {}
    if "cpu_percent" in s:
        parts["cpu"] = (f"CPU em {s['cpu_percent']}% ({s.get('cpu_count')} núcleos)", f"CPU at {s['cpu_percent']}% ({s.get('cpu_count')} cores)")
    if "mem_total" in s:
        used = s["mem_total"] - s["mem_available"]
        parts["memory"] = (f"Memória: {_gb(used)} em uso de {_gb(s['mem_total'])}", f"Memory: {_gb(used)} used of {_gb(s['mem_total'])}")
    if "disk_total" in s:
        parts["disk"] = (f"Disco: {_gb(s['disk_free'])} livres de {_gb(s['disk_total'])}", f"Disk: {_gb(s['disk_free'])} free of {_gb(s['disk_total'])}")
    if "battery" in s:
        b = s["battery"]
        parts["battery"] = (f"Bateria: {b['percent']}% ({b['status']})", f"Battery: {b['percent']}% ({b['status']})")
    if what == "summary":
        if not parts:
            return Result.error(ctx.t("Não consegui ler o estado do sistema.", "Couldn't read system status."))
        return Result.success("\n".join(ctx.t(*v) for v in parts.values()), stats=s)
    if what not in parts:
        return Result.error(ctx.t("Essa informação não está disponível aqui.", "That information isn't available here."))
    return Result.success(ctx.t(*parts[what]) + ".", stats=s)
