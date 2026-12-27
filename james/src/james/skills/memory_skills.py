"""Memória de longo prazo com busca semântica + respostas sobre você + escrita com base no que o James sabe."""
from __future__ import annotations

import re

from ..nlu.text import fold
from ..nlu.timeparse import split_what_when
from .base import Result, confirm, skill

_MEM_SYSTEM = ("Você é o James. Responda à pergunta do usuário usando APENAS as memórias fornecidas. "
               "Se elas não tiverem a informação, diga que não sabe. Seja breve, no idioma da pergunta.")
_WRITE_SYSTEM = ("Você é o James, assistente pessoal. Escreva o texto pedido no idioma do pedido, usando as memórias do usuário "
                 "quando forem relevantes e sem inventar fatos pessoais que não estejam nelas.")


@skill(
    "remember",
    description="Guarda um fato na memória de longo prazo",
    category="memória",
    params={"fact": "o que lembrar"},
    priority=80,
    atomic=True,
    patterns=[r"(?:lembre(?:-se)?|memorize|guarde|anote|remember|note)\s+(?:que\s+|that\s+|isso:?\s+|this:?\s+)?(?P<fact>.+)"],
    examples=["lembre que meu café favorito é coado", "remember that I prefer dark mode"],
)
def remember(ctx, fact):
    if re.match(r"(?:de|para|to)\s", fold(fact)):  # "lembre de ligar amanhã às 9" é lembrete, não fato
        from datetime import datetime
        from .reminders import set_reminder

        if split_what_when(re.sub(r"^(?:de|para|to)\s+", "", fact, flags=re.I), datetime.now()):
            if "set_reminder" in (ctx.config.get("security.blocked_skills") or []):
                return Result.error(ctx.t("Essa ação está bloqueada pela política de segurança.",
                                          "This action is blocked by the security policy."))
            return set_reminder(ctx, re.sub(r"^(?:de|para|to)\s+", "", fact, flags=re.I))
    ctx.semantic.add(fact)
    return Result.success(ctx.t(f"Anotado: {fact}", f"Noted: {fact}"))


@skill(
    "recall",
    description="Consulta o que o James lembra (busca por sentido)",
    category="memória",
    params={"topic": "assunto (opcional)"},
    priority=80,
    patterns=[r"(?:o\s+que\s+voce\s+(?:sabe|lembra)|what\s+do\s+you\s+(?:know|remember))(?:\s+(?:sobre|de|about)\s+(?P<topic>.+))?"],
    examples=["o que você lembra sobre café"],
)
def recall(ctx, topic=None):
    if topic:
        facts = [t for _, t in ctx.semantic.search(topic, k=6)]
    else:
        facts = [t for _, t in ctx.memory.facts()]
    if not facts:
        return Result.success(ctx.t("Não tenho nada guardado sobre isso.", "I don't have anything saved about that."))
    return Result.success("\n".join(f"• {f}" for f in facts), facts=facts)


@skill(
    "forget",
    description="Apaga fatos da memória",
    category="memória",
    params={"topic": "assunto a esquecer"},
    priority=60,
    patterns=[r"(?:esqueca|esquece|forget)\s+(?:que\s+|sobre\s+|about\s+)?(?P<topic>.+)"],
    examples=["esqueça o aniversário"],
)
def forget(ctx, topic):
    hits = [t for _, t in ctx.semantic.search(topic, k=10, min_score=0.35)]
    if not hits:
        return Result.error(ctx.t("Não achei nada para esquecer.", "I found nothing to forget."))

    def do() -> Result:
        for t in hits:
            ctx.memory.delete_fact_text(t)
        return Result.success(ctx.t(f"Esqueci {len(hits)} item(ns).", f"Forgot {len(hits)} item(s)."))

    if len(hits) == 1:
        return do()
    return confirm(ctx, ctx.t(f"Apagar {len(hits)} itens ({'; '.join(hits[:3])}…)?", f"Delete {len(hits)} items?"), do)


@skill(
    "ask_personal",
    description="Responde perguntas sobre você usando a memória ('qual é o meu café favorito')",
    category="memória",
    params={"query": "a pergunta"},
    priority=8,
    patterns=[r"(?P<query>(?:qual|quais|quando|onde|quem|o\s+que|como)\s+(?:e|era|sao|foi|esta|ficava)?\s*(?:o|a|os|as)?\s*(?:meu|minha|meus|minhas)\s+.+)",
              r"(?P<query>(?:what|when|where|who|which)\s+(?:is|are|was)\s+my\s+.+)"],
    examples=["qual é o meu café favorito"],
)
def ask_personal(ctx, query):
    hits = ctx.semantic.search(query, k=4, min_score=0.25)
    if not hits:
        return Result.success(ctx.t("Não tenho isso guardado. Diga 'lembre que ...' para eu anotar.",
                                    "I don't have that saved. Say 'remember that ...' and I'll note it."))
    facts = [t for _, t in hits]
    if ctx.llm is not None:
        try:
            reply = ctx.llm.ask(_MEM_SYSTEM, "Memórias:\n" + "\n".join(f"- {f}" for f in facts) + f"\n\nPergunta: {query}")
            return Result.success(reply.text, facts=facts)
        except Exception as e:
            ctx.log.warning("llm falhou em ask_personal: %s", type(e).__name__)
    return Result.success(ctx.t("Pelo que você me contou:\n", "From what you told me:\n") + "\n".join(f"• {f}" for f in facts[:3]), facts=facts)


@skill(
    "write_from_memory",
    description="Escreve textos (e-mail, mensagem, resumo) usando o que o James sabe sobre você; requer LLM",
    category="memória",
    params={"request": "o que escrever"},
    priority=40,
    patterns=[r"(?P<request>(?:escreva|redija|rascunhe|write|draft|compose)\s+.+)"],
    examples=["escreva um e-mail pedindo férias para o meu chefe"],
)
def write_from_memory(ctx, request):
    if ctx.llm is None:
        return Result.error(ctx.t("Para escrever textos preciso de um LLM: ative [llm] no config e configure o Ollama. Veja docs/RECURSOS.md.",
                                  "To write texts I need a local LLM: enable [llm] and configure Ollama."))
    hits = [t for _, t in ctx.semantic.search(request, k=8, min_score=0.15)]
    context = ("Memórias do usuário:\n" + "\n".join(f"- {f}" for f in hits) + "\n\n") if hits else ""
    try:
        reply = ctx.llm.ask(_WRITE_SYSTEM, context + request)
    except Exception as e:
        return Result.error(ctx.t(f"O LLM falhou: {e}", f"The LLM failed: {e}"))
    return Result.success(reply.text, speak=ctx.t("Escrevi o texto; está na tela.", "I wrote the text; it's on screen."))
