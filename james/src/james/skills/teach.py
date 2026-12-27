"""Ensinar procedimentos: 'quando eu disser X, faça: A; B; C' ou modo interativo."""
from __future__ import annotations

from ..nlu.parser import split_steps
from ..nlu.text import fold
from .base import Result, skill

END = {"fim", "pronto", "terminei", "terminar", "salvar", "salve", "done", "end", "finish", "save"}
CANCEL = {"cancelar", "cancela", "cancel", "abort"}
_Q = r"[\"'“”‘’]?"


def _save(ctx, trigger: str, steps: list[str]) -> Result:
    if not steps:
        return Result.error(ctx.t("Nenhum passo informado.", "No steps given."))
    if ctx.parser and ctx.parser.parse(trigger, use_procedures=False):
        return Result.error(ctx.t(f"'{trigger}' já é um comando nativo; escolha outro gatilho.",
                                  f"'{trigger}' is already a built-in command; pick another trigger."))
    unknown = [s for s in steps if ctx.parser and not ctx.parser.parse(s)]
    if unknown:
        return Result.error(ctx.t(f"Não entendi estes passos: {'; '.join(unknown)}",
                                  f"I didn't understand these steps: {'; '.join(unknown)}"))
    ctx.memory.save_procedure(trigger, steps)
    return Result.success(ctx.t(f"Aprendido! Quando você disser '{trigger}', farei {len(steps)} passo(s).",
                                f"Learned! When you say '{trigger}', I'll do {len(steps)} step(s)."))


@skill(
    "teach_inline",
    description="Ensina um procedimento em uma frase",
    category="aprendizado",
    params={"trigger": "frase que ativa", "steps": "passos separados por ; ou 'e'"},
    priority=90,
    atomic=True,
    llm=False,
    patterns=[
        rf"(?:quando\s+eu\s+(?:disser|falar|digitar|pedir)|when\s+i\s+(?:say|type|ask\s+for))\s+{_Q}(?P<trigger>.+?){_Q}"
        r"\s*[,:]?\s*(?:voce\s+(?:deve\s+)?|you\s+(?:should\s+)?)?\b(?:faca|fazer|do|run)\b\s*:?\s+(?P<steps>.+)"
    ],
    examples=["quando eu disser modo foco, faça: abra o spotify; abra o vscode"],
)
def teach_inline(ctx, trigger, steps):
    return _save(ctx, trigger, split_steps(steps))


@skill(
    "teach_start",
    description="Ensina um procedimento passo a passo (termine com 'fim')",
    category="aprendizado",
    params={"trigger": "nome do procedimento"},
    priority=85,
    atomic=True,
    llm=False,
    patterns=[r"(?:aprend[ae]r?|ensin[ae]r?|learn|teach)\s+(?:(?:a|como|to|how\s+to)\s+)?(?:fazer\s+|do\s+)?(?P<trigger>.+)"],
    examples=["ensine modo foco"],
)
def teach_start(ctx, trigger):
    steps: list[str] = []

    def collect(line: str) -> Result:
        word = fold(line).strip(" .!")
        if word in CANCEL:
            return Result.error(ctx.t("Ensino cancelado.", "Teaching cancelled."))
        if word in END:
            return _save(ctx, trigger, steps)
        if not ctx.parser.parse(line):
            return Result(False, ctx.t("Não entendi esse passo. Repita de outro jeito ou diga 'cancelar'.",
                                       "I didn't get that step. Rephrase it or say 'cancel'."), followup=collect)
        steps.append(line.strip())
        return Result(True, ctx.t(f"Passo {len(steps)} anotado. Próximo (ou 'fim').",
                                  f"Step {len(steps)} noted. Next (or 'done')."), followup=collect)

    return Result.ask(ctx.t(f"Ok, vou aprender '{trigger}'. Diga os passos, um por vez, e 'fim' para terminar.",
                            f"Okay, learning '{trigger}'. Give me the steps one at a time, then say 'done'."), collect)


@skill(
    "list_procedures",
    description="Lista os procedimentos que você ensinou",
    category="aprendizado",
    priority=70,
    llm=False,
    patterns=[r"(?:liste|lista|listar|mostre|mostrar|list|show)\s+(?:os\s+|as\s+|meus\s+|minhas\s+|my\s+|the\s+)?(?:procedimentos|rotinas|procedures|routines)"],
    examples=["liste meus procedimentos"],
)
def list_procedures(ctx):
    procs = ctx.memory.list_procedures()
    if not procs:
        return Result.success(ctx.t("Você ainda não me ensinou nada.", "You haven't taught me anything yet."))
    return Result.success("\n".join(f"• {name} → {'; '.join(steps)}" for name, steps in procs))


@skill(
    "forget_procedure",
    description="Apaga um procedimento",
    category="aprendizado",
    params={"trigger": "nome do procedimento"},
    priority=75,
    llm=False,
    patterns=[r"(?:esqueca|esquece|apague|delete|forget)\s+(?:o\s+|a\s+|the\s+)?(?:procedimento|rotina|procedure|routine)\s+(?P<trigger>.+)"],
    examples=["esqueça o procedimento modo foco"],
)
def forget_procedure(ctx, trigger):
    if ctx.memory.delete_procedure(trigger):
        return Result.success(ctx.t(f"Esqueci '{trigger}'.", f"Forgot '{trigger}'."))
    return Result.error(ctx.t(f"Não conheço '{trigger}'.", f"I don't know '{trigger}'."))
