from __future__ import annotations

from ..nlu.patterns import V_COPY
from .base import Result, skill

_SELECTED = (
    r"(?:o\s+|the\s+)?(?:texto\s+)?(?:selecionado|marcado|que\s+(?:eu\s+)?(?:selecionei|marquei)|selected(?:\s+text)?|"
    r"this|isso|esse\s+texto|este\s+texto|that|(?:the\s+)?text\s+i\s+selected)"
)


def _preview(text: str, n: int = 80) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1] + "…"


@skill(
    "copy_selection",
    description="Copia para a área de transferência o texto que você selecionou na tela",
    category="área de transferência",
    priority=70,
    patterns=[rf"{V_COPY}\s+{_SELECTED}"],
    examples=["copie esse texto", "copy the selected text"],
)
def copy_selection(ctx):
    text = ctx.adapter.selection_get()
    if not text.strip():
        return Result.error(ctx.t("Não há nenhum texto selecionado.", "There is no selected text."))
    ctx.adapter.clipboard_set(text)
    return Result.success(ctx.t(f"Copiado: {_preview(text)}", f"Copied: {_preview(text)}"), text=text)


@skill(
    "copy_text",
    description="Copia um texto ditado para a área de transferência",
    category="área de transferência",
    params={"text": "texto a copiar"},
    priority=30,
    patterns=[rf"{V_COPY}\s+(?P<text>.+)"],
    examples=["copie olá mundo"],
)
def copy_text(ctx, text):
    ctx.adapter.clipboard_set(text)
    return Result.success(ctx.t(f"Copiado: {_preview(text)}", f"Copied: {_preview(text)}"))


@skill(
    "read_clipboard",
    description="Mostra o conteúdo da área de transferência",
    category="área de transferência",
    priority=60,
    patterns=[
        r"(?:o\s+que\s+(?:tem|esta)\s+(?:na\s+)?area\s+de\s+transferencia|(?:leia|mostre)\s+(?:a\s+)?area\s+de\s+transferencia)",
        r"(?:what.?s\s+(?:in\s+)?(?:the\s+)?clipboard|show\s+(?:the\s+)?clipboard|read\s+(?:the\s+)?clipboard)",
    ],
    examples=["o que tem na área de transferência"],
)
def read_clipboard(ctx):
    text = ctx.adapter.clipboard_get()
    if not text.strip():
        return Result.success(ctx.t("A área de transferência está vazia.", "The clipboard is empty."))
    return Result.success(ctx.t(f"Na área de transferência: {_preview(text, 300)}", f"Clipboard: {_preview(text, 300)}"), text=text)
