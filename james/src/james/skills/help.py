from __future__ import annotations

from .base import REGISTRY, Result, skill


@skill(
    "help",
    description="Mostra o que o James sabe fazer",
    category="ajuda",
    priority=90,
    llm=False,
    patterns=[r"(?:ajuda|help|o\s+que\s+voce\s+(?:sabe\s+)?faz|what\s+can\s+you\s+do)"],
    examples=["ajuda"],
)
def help_(ctx):
    by_cat: dict[str, list] = {}
    for sk in REGISTRY.values():
        if sk.examples:
            by_cat.setdefault(sk.category, []).append(sk)
    lines = [ctx.t("Posso fazer isto (exemplos):", "Here's what I can do (examples):")]
    for cat in sorted(by_cat):
        lines.append(f"\n{cat.upper()}")
        for sk in by_cat[cat]:
            lines.append(f"  • {sk.description}: \"{sk.examples[0]}\"")
    return Result.success("\n".join(lines))
