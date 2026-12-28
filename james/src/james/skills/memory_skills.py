"""Memória de longo prazo com busca semântica + respostas sobre você + escrita com base no que o James sabe."""
from __future__ import annotations

import re

from ..memory.classify import category_of, is_sensitive, split_expiry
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
    from datetime import datetime

    fact, expires = split_expiry(fact, datetime.now())
    return _store(ctx, fact, expires=expires)


def _store(ctx, fact: str, *, expires=None, project: str | None = None) -> Result:
    sensitive = is_sensitive(fact)
    ctx.semantic.add(fact, category="projeto" if project else category_of(fact), sensitive=sensitive,
                     expires=expires, project=project)
    until = ctx.t(f" (vale até {expires:%d/%m %H:%M})", f" (until {expires:%m/%d %H:%M})") if expires else ""
    warn = ctx.t(" Marquei como sensível: não vai para textos que eu escrever nem para a conversa.",
                 " Marked as sensitive: it is kept out of chat and drafts.") if sensitive else ""
    return Result.success(ctx.t(f"Anotado: {fact}", f"Noted: {fact}") + until + warn)


@skill(
    "project_note",
    description="Anota algo na memória de um projeto",
    category="memória",
    params={"project": "nome do projeto", "note": "o que anotar"},
    priority=85,
    atomic=True,
    patterns=[r"(?:anote|anota|lembre|guarde|note)\s+(?:no|na|para\s+o|in)\s+(?:meu\s+)?(?:projeto|project)\s+"
              r"(?P<project>.+?)(?:\s+(?:que|that)\s+|\s*:\s*)(?P<note>.+)"],
    examples=["anote no projeto James que falta testar o microfone"],
)
def project_note(ctx, project, note):
    return _store(ctx, note, project=project.strip())


@skill(
    "project_recall",
    description="Mostra o que está anotado sobre um projeto, ou lista os projetos",
    category="memória",
    params={"project": "nome do projeto (opcional)"},
    priority=85,
    patterns=[r"(?:quais\s+(?:sao\s+)?(?:os\s+)?meus\s+projetos|liste\s+(?:os\s+)?(?:meus\s+)?projetos|my\s+projects)",
              r"(?:o\s+que\s+(?:voce\s+)?(?:sabe|lembra|tem)\s+(?:do|no|sobre\s+o)|(?:qual\s+(?:e\s+)?o\s+)?status\s+do|resumo\s+do)\s+projeto\s+(?P<project>.+)",
              r"what\s+do\s+you\s+(?:know|have)\s+(?:about|on)\s+project\s+(?P<project>.+)"],
    examples=["o que você sabe do projeto James"],
)
def project_recall(ctx, project=None):
    records = [r for r in ctx.memory.fact_records() if r["project"]]
    if not project:
        names = sorted({r["project"] for r in records}, key=fold)
        return Result.success("\n".join(f"• {n}" for n in names) if names else
                              ctx.t("Nenhum projeto anotado ainda.", "No projects yet."))
    wanted = fold(project).strip(" ?.!")
    notes = [r["text"] for r in records if fold(r["project"]) == wanted]
    if not notes:
        return Result.success(ctx.t(f"Não tenho nada do projeto {project}.", f"Nothing about project {project}."))
    return Result.success("\n".join(f"• {n}" for n in notes))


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
    hits = ctx.semantic.matching(topic)
    if not hits:
        return Result.error(ctx.t("Não achei nada para esquecer.", "I found nothing to forget."))

    def do() -> Result:
        ctx.semantic.delete(hits)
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
              r"(?P<query>(?:what|when|where|who|which)\s+(?:is|are|was)\s+my\s+.+)",
              r"(?P<query>(?:que\s+dia|em\s+que\s+dia)\s+(?:e|eh|sera|cai)\s+(?:o\s+)?(?:meu|minha)\s+.+)",
              r"(?P<query>qual\s+(?:e\s+)?o\s+nome\s+d[oae]\s+(?:meu|minha)\s+.+)",
              r"(?P<query>onde\s+(?:eu\s+)?(?:moro|trabalho|estudo|nasci)\b.*)",
              r"(?P<query>(?:o\s+que|do\s+que)\s+eu\s+(?:mais\s+)?(?:gosto|prefiro|adoro|odeio)\b.*)",
              r"(?P<query>(?:voce\s+)?(?:sabe|lembra)\s+(?:qual\s+e\s+|quando\s+e\s+|onde\s+esta\s+)?(?:o\s+|a\s+)?(?:meu|minha)\s+.+)",
              r"(?P<query>where\s+do\s+i\s+(?:live|work|study)\b.*)"],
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
    private = {r["text"] for r in ctx.memory.fact_records() if r["sensitive"]}
    hits = [t for _, t in ctx.semantic.search(request, k=8, min_score=0.15) if t not in private]
    context = ("Memórias do usuário:\n" + "\n".join(f"- {f}" for f in hits) + "\n\n") if hits else ""
    try:
        reply = ctx.llm.ask(_WRITE_SYSTEM, context + request)
    except Exception as e:
        return Result.error(ctx.t(f"O LLM falhou: {e}", f"The LLM failed: {e}"))
    return Result.success(reply.text, speak=ctx.t("Escrevi o texto; está na tela.", "I wrote the text; it's on screen."))
