"""Responder perguntas e pesquisas direto (sem abrir o navegador): LLM, Wikipedia e outras fontes à sua escolha."""
from __future__ import annotations

import re

from ..nlu.text import fold
from ..web.fetch import best_paragraphs, html_to_paragraphs, http_get
from ..web.sources import Source, gather
from .base import Result, skill, confirm

_SYSTEM = ("Você é o James, um assistente pessoal. Responda direto e curto (até 4 frases), no idioma da pergunta. "
           "Não invente informações: diga claramente quando não tiver certeza.")
_PAGE_SYSTEM = "Responda à pergunta usando SOMENTE o texto da página fornecida. Seja breve, no idioma da pergunta. Se o texto não responder, diga isso."
_CANCEL = {"cancelar", "cancela", "nenhum", "nenhuma", "deixa", "deixa pra la", "cancel", "none", "nao", "no", "esquece"}
_ORD = {"primeiro": 1, "primeira": 1, "first": 1, "segundo": 2, "segunda": 2, "second": 2, "terceiro": 3, "terceira": 3,
        "third": 3, "quarto": 4, "quarta": 4, "fourth": 4, "quinto": 5, "quinta": 5, "fifth": 5}


def _http(ctx):
    return ctx.state.get("_http") or http_get  # gancho para testes


def _clip(text: str, n: int = 700) -> str:
    text = text.strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def _pick(f: str, sources: list[Source]) -> int | None:
    m = re.search(r"\b(\d+)\b", f)
    if m and 1 <= int(m[1]) <= len(sources):
        return int(m[1]) - 1
    for word, n in _ORD.items():
        if re.search(rf"\b{word}\b", f) and n <= len(sources):
            return n - 1
    if re.search(r"\b(?:ultim[oa]|last)\b", f):
        return len(sources) - 1
    for i, s in enumerate(sources):
        base = fold(s.name).split(".")[0]
        if base and (base in f or fold(s.name) in f):
            return i
    return None


def read_source(ctx, query: str, src: Source) -> Result:
    text = src.text
    if not text:
        try:
            page = _http(ctx)(src.url)[0]
        except Exception as e:
            return Result.error(ctx.t(f"Não consegui abrir {src.name}: {e}. Diga 'abrir' para ver no navegador.",
                                      f"Couldn't open {src.name}: {e}."))
        paras = html_to_paragraphs(page)
        if not paras:
            return Result.error(ctx.t(f"Não achei texto legível em {src.name}.", f"No readable text on {src.name}."))
        text = best_paragraphs(paras, query, n=2)
        if ctx.llm is not None:
            try:
                text = ctx.llm.ask(_PAGE_SYSTEM, f"Pergunta: {query}\n\nTexto da página:\n{' '.join(paras)[:6000]}").text
            except Exception as e:
                ctx.log.warning("llm falhou ao resumir página: %s", type(e).__name__)
    text = _clip(text)
    ctx.state["last_answer"] = f"{text}\n{ctx.t('Fonte', 'Source')}: {src.name} — {src.url}"
    return Result.success(f"{text}\n{ctx.t('Fonte', 'Source')}: {src.name} — {src.url}", speak=_clip(text, 400), source=src.url)


def _menu(ctx, query: str, sources: list[Source]) -> Result:
    lines = [ctx.t(f"Encontrei {len(sources)} fontes para '{query}':", f"Found {len(sources)} sources for '{query}':")]
    for i, s in enumerate(sources, 1):
        lines.append(f"  {i}) {s.name} — {s.title or s.snippet[:70]}")
    lines.append(ctx.t("De qual você quer a resposta? (número, nome do site, 'abrir 2' para o navegador, ou 'cancelar')",
                       "Which one do you want? (number, site name, 'open 2' for the browser, or 'cancel')"))
    names = ", ".join(s.name for s in sources[:4])

    def choose(answer: str) -> Result:
        f = fold(answer).strip(" .!?")
        if f in _CANCEL:
            return Result.error(ctx.t("Ok, cancelado.", "Okay, cancelled."))
        open_it = bool(re.match(r"(?:abrir|abra|abre|open)\b", f))
        idx = _pick(re.sub(r"^(?:abrir|abra|abre|open)\s*", "", f), sources)
        if idx is None:
            return Result(False, ctx.t("Não entendi qual fonte. Diga o número, o nome do site ou 'cancelar'.",
                                       "I didn't get which source. Say the number, the site name or 'cancel'."), followup=choose)
        if open_it:
            ctx.adapter.open_target(sources[idx].url)
            return Result.success(ctx.t(f"Abrindo {sources[idx].name} no navegador.", f"Opening {sources[idx].name} in your browser."))
        return read_source(ctx, query, sources[idx])

    spoken = ctx.t(f"Encontrei {len(sources)} fontes: {names}. Qual você quer?", f"I found {len(sources)} sources: {names}. Which one?")
    res = Result.ask("\n".join(lines), choose)
    res.data["speak"] = spoken
    return res


def _no_sources(ctx, query: str, issues: list[tuple[str, str]]) -> Result:
    """Explica por que a pesquisa não deu fontes e, quando faz sentido, oferece abrir o navegador (só com 'sim')."""
    kinds = {k for k, _ in issues}
    detail = "; ".join(t for _, t in issues)
    if issues and kinds == {"network"}:  # nenhuma fonte respondeu: abrir o navegador também não ajudaria
        return Result.error(ctx.t(f"Não consegui acessar a internet agora ({detail}). Confira a conexão.",
                                  f"I couldn't reach the internet right now ({detail}). Check your connection."))
    if kinds & {"blocked", "provider"} and "network" not in kinds:  # a Wikipédia respondeu; o provedor é que falhou
        why = ctx.t(f"Não achei uma fonte relevante para '{query}': a Wikipédia não tem um artigo que combine e {detail}.",
                    f"I found no relevant source for '{query}': Wikipedia has no matching article and {detail}.")
    elif issues:
        why = ctx.t(f"Não consegui pesquisar '{query}' direito ({detail}).", f"I couldn't search '{query}' properly ({detail}).")
    else:
        why = ctx.t(f"Não encontrei fontes relevantes para '{query}'.", f"I found no relevant sources for '{query}'.")

    def open_browser() -> Result:
        from .web import open_site, resolve_site
        return open_site(ctx, resolve_site("google"), query)

    return confirm(ctx, why + ctx.t(" Quer que eu abra a busca no navegador?", " Open the search in your browser?"), open_browser)


def answer_query(ctx, query: str, *, research: bool = False) -> Result:
    """Responde com conhecimento disponível; só acessa a web quando research=True."""
    ctx.state["last_question"] = query
    ctx.state.pop("last_answer", None)  # uma pesquisa que falha não deixa o texto anterior para salvar

    if not research:
        if ctx.llm is None:
            return Result.error(ctx.t(
                "Não tenho informação suficiente para responder com segurança. Se quiser, peça explicitamente: 'pesquise ...'.",
                "I don't have enough information to answer confidently. If you want, explicitly ask: 'search for ...'.",
            ))
        try:
            reply = ctx.llm.ask(_SYSTEM, ctx.with_context(query), ground=False)
            note = ctx.t("\n(Resposta do modelo local, sem fonte; pode conter erros. Para verificar, peça: 'pesquise ...'.)",
                         "\n(Answer from the local model, no source; it may contain errors. To verify, ask: 'search for ...'.)")
            ctx.state["last_answer"] = reply.text + note
            return Result.success(reply.text + note, speak=_clip(reply.text, 400))
        except Exception as e:
            ctx.log.warning("llm falhou ao responder sem pesquisa: %s", type(e).__name__)
            return Result.error(ctx.t(
                "Não consegui formular uma resposta com o modelo local. Se quiser consultar a internet, peça 'pesquise ...'.",
                "I couldn't produce an answer with the local model. To consult the web, explicitly ask 'search for ...'.",
            ))

    mode = ctx.config.get("answer.mode", "auto")
    if mode == "browser":
        from .web import open_site, resolve_site
        return open_site(ctx, resolve_site("google"), query)

    n = int(ctx.config.get("answer.sources", 4))
    sources, issues = gather(query, "en" if ctx.lang == "en" else "pt", n, _http(ctx),
                             provider=str(ctx.config.get("answer.provider", "duckduckgo")),
                             searxng_url=ctx.config.get("answer.searxng_url") or None)
    if not sources:
        return _no_sources(ctx, query, issues)
    ctx.state["last_sources"] = (query, sources)
    wiki = next((s for s in sources if s.name == "Wikipedia" and s.text), None)
    if mode == "auto" and wiki:
        res = read_source(ctx, query, wiki)
        res.message += ctx.t("\n(Diga 'fontes' para ver outras opções.)", "\n(Say 'sources' to see other options.)")
        return res
    return _menu(ctx, query, sources)


@skill(
    "show_sources",
    description="Lista outras fontes para a última pergunta",
    category="pesquisa",
    priority=70,
    llm=False,
    patterns=[r"(?:fontes|outras\s+fontes|mostre\s+as\s+fontes|mostrar\s+fontes|sources|other\s+sources|show\s+(?:the\s+)?sources)"],
    examples=["fontes"],
)
def show_sources(ctx):
    last = ctx.state.get("last_sources")
    if not last:
        return Result.error(ctx.t("Ainda não pesquisei nada para listar fontes.", "I haven't searched anything yet."))
    return _menu(ctx, *last)


@skill(
    "answer",
    description="Responde sem pesquisar automaticamente; pesquisa na web somente quando solicitada",
    category="pesquisa",
    params={"query": "a pergunta"},
    priority=5,
    patterns=[
        r"(?P<query>(?:quem|o\s+que|qual|quais|quando|onde|como|por\s*que|porque|quanto|quantos|quantas|que\s+dia|existe|e\s+verdade\s+que)\s+.+)",
        r"(?:explique|explica|me\s+explique|defina|resuma|fale\s+sobre|me\s+fale\s+sobre|me\s+diga)\s+(?P<query>.+)",
        r"(?P<query>(?:who|what|which|when|where|why|how)\s+.+)",
        r"(?:explain|define|tell\s+me\s+about)\s+(?P<query>.+)",
    ],
    examples=["quem foi Santos Dumont", "explique o que é um buraco negro", "how does a heat pump work"],
)
def answer(ctx, query):
    return answer_query(ctx, query, research=False)
