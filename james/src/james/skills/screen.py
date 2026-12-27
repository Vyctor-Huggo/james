"""Ver a tela: captura + OCR (tesseract) e, se houver LLM, perguntas sobre o que aparece."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .base import Result, skill

_SYSTEM = ("Você vê uma captura da tela do usuário. Responda ao pedido dele de forma direta e útil, no idioma do pedido. "
           "O texto extraído por OCR abaixo pode conter erros; use a imagem quando houver.")


def capture(ctx) -> Path:
    path = Path(tempfile.gettempdir()) / "james_screen.png"
    path.unlink(missing_ok=True)
    return ctx.adapter.screenshot(path)


def read_screen_text(ctx) -> str:
    return ctx.adapter.ocr(capture(ctx), ctx.config.get("screen.ocr_langs", "por+eng"))


@skill(
    "screen_read",
    description="Lê em voz alta/na tela o texto que aparece na sua tela (OCR)",
    category="tela",
    priority=72,
    patterns=[r"(?:leia|ler|read)\s+(?:a\s+|minha\s+|my\s+|the\s+)?(?:minha\s+)?(?:tela|screen)",
              r"o\s+que\s+(?:esta|ta)\s+escrito\s+na\s+(?:minha\s+)?tela",
              r"what.?s\s+written\s+on\s+(?:my\s+)?screen"],
    examples=["leia minha tela"],
)
def screen_read(ctx):
    text = " ".join(read_screen_text(ctx).split())
    if not text:
        return Result.error(ctx.t("Não encontrei texto na tela.", "I found no text on the screen."))
    return Result.success(text[:1500], speak=text[:300])


@skill(
    "screen_copy",
    description="Copia para a área de transferência o texto que aparece na tela (OCR)",
    category="tela",
    priority=72,
    patterns=[r"copie\s+(?:o\s+)?texto\s+da\s+(?:minha\s+)?tela", r"copy\s+(?:the\s+)?(?:text\s+)?(?:from\s+)?(?:my\s+)?screen(?:\s+text)?"],
    examples=["copie o texto da tela"],
)
def screen_copy(ctx):
    text = read_screen_text(ctx).strip()
    if not text:
        return Result.error(ctx.t("Não encontrei texto na tela.", "I found no text on the screen."))
    ctx.adapter.clipboard_set(text)
    return Result.success(ctx.t(f"Copiei {len(text)} caracteres da tela.", f"Copied {len(text)} characters from the screen."))


@skill(
    "screen_ask",
    description="Responde sobre o que está na tela (descrever, explicar um erro, resumir, traduzir)",
    category="tela",
    params={"question": "o pedido"},
    priority=73,
    patterns=[
        r"(?P<question>(?:o\s+que\s+(?:tem|esta|ha)\s+na\s+(?:minha\s+)?tela|descreva\s+(?:a\s+|minha\s+)?tela|"
        r"explique\s+(?:o\s+que\s+(?:esta|tem)\s+na\s+)?(?:a\s+|minha\s+)?tela|resuma\s+(?:a\s+|minha\s+)?tela|"
        r"traduza\s+(?:a\s+|minha\s+)?tela|o\s+que\s+(?:significa|quer\s+dizer)\s+(?:esse|este|isso)\s+(?:erro|aviso|texto).*|"
        r"what.?s\s+on\s+my\s+screen|describe\s+(?:my\s+)?screen|summari[sz]e\s+(?:my\s+)?screen|explain\s+(?:my\s+)?screen|"
        r"what\s+does\s+this\s+(?:error|message)\s+mean.*))",
    ],
    examples=["o que tem na minha tela", "o que significa esse erro"],
)
def screen_ask(ctx, question):
    llm = ctx.llm
    return _ask(ctx, question)


def _ask(ctx, question: str) -> Result:
    path = capture(ctx)
    ocr_text = ""
    try:
        ocr_text = " ".join(ctx.adapter.ocr(path, ctx.config.get("screen.ocr_langs", "por+eng")).split())
    except Exception as e:  # sem tesseract ainda dá para usar a imagem com um LLM multimodal
        ctx.log.warning("ocr indisponível: %s", type(e).__name__)
    if ctx.llm is None:
        if not ocr_text:
            return Result.error(ctx.t("Para entender a tela preciso do tesseract (OCR) ou de um LLM local com visão (Ollama).",
                                      "To understand the screen I need tesseract (OCR) or a local vision LLM (Ollama)."))
        return Result.success(ctx.t("Sem LLM ativo, só consigo ler o texto da tela:\n", "No LLM active; I can only read the text:\n") + ocr_text[:1200],
                              speak=ocr_text[:300])
    try:
        image = path.read_bytes() if llm_sees(ctx) else None
        reply = ctx.llm.ask(_SYSTEM, f"Pedido: {question}\n\nTexto por OCR:\n{ocr_text[:4000]}", image=image)
    except Exception as e:
        return Result.error(ctx.t(f"O LLM falhou: {e}", f"The LLM failed: {e}"))
    return Result.success(reply.text, speak=reply.text[:400])


def llm_sees(ctx) -> bool:
    return bool(getattr(ctx.llm, "supports_images", False))
