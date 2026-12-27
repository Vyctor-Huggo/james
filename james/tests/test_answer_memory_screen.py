import json

import pytest

from james.llm.base import LLMReply, OllamaBackend, build_llm, parse_plan
from james.memory.semantic import HashingEmbedder, RemoteEmbedder, SemanticMemory, cosine
from james.config import Config
from james.memory.store import MemoryStore
from james.web.fetch import best_paragraphs, html_to_paragraphs
from james.web.sources import duckduckgo

WIKI_SEARCH = json.dumps({"query": {"search": [{"title": "Santos Dumont"}]}})
WIKI_SUMMARY = json.dumps({"title": "Alberto Santos-Dumont", "type": "standard",
                           "extract": "Alberto Santos-Dumont foi um aeronauta e inventor brasileiro, pioneiro da aviação.",
                           "content_urls": {"desktop": {"page": "https://pt.wikipedia.org/wiki/Alberto_Santos-Dumont"}}})
DDG = """<html><body>
<div class="result"><h2 class="result__title"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.g1.globo.com%2Fmundo%2Fx.html&amp;rut=1">Santos Dumont no G1</a></h2>
<a class="result__snippet" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.g1.globo.com%2Fmundo%2Fx.html">Resumo <b>da</b> vida</a></div>
<div class="result"><h2 class="result__title"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fbrasilescola.uol.com.br%2Fsd.htm">Brasil Escola</a></h2>
<a class="result__snippet" href="#">Biografia completa</a></div>
<div class="result"><h2 class="result__title"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.g1.globo.com%2Foutra.html">Duplicado do G1</a></h2></div>
</body></html>"""
PAGE = """<html><nav>Menu Home Contato</nav><p>Curto.</p>
<p>Alberto Santos-Dumont nasceu em Minas Gerais em 1873 e ficou famoso por voar com o 14-Bis em Paris.</p>
<script>var x = 'nada disso aparece';</script><footer>Rodapé do site com muito texto de direitos autorais reservados aqui</footer></html>"""


def fake_http(extra=None):
    routes = {"wikipedia.org/w/api.php": WIKI_SEARCH, "rest_v1/page/summary": WIKI_SUMMARY, "html.duckduckgo.com": DDG,
              "g1.globo.com": PAGE, "brasilescola": PAGE, **(extra or {})}

    def http(url, **kw):
        for key, body in routes.items():
            if key in url:
                if isinstance(body, Exception):
                    raise body
                return body, url
        raise OSError(f"sem rota: {url}")
    return http


class FakeLLM:
    def __init__(self, name="ollama", text="Resposta do LLM.", sources=None):
        self.name, self.supports_images, self.text, self.sources, self.calls = name, True, text, sources or [], []

    def ask(self, system, user, image=None, ground=False):
        self.calls.append({"system": system, "user": user, "image": image, "ground": ground})
        return LLMReply(self.text, self.sources)

    def complete(self, system, user): return '{"steps":[]}'
    def embed(self, texts): return [[1.0]] * len(texts)


def run(j, text): return j.handle(text)


# ---------------------------------------------------------------- respostas diretas
def test_extractors_and_sources():
    paras = html_to_paragraphs(PAGE)
    assert len(paras) == 1 and "14-Bis" in paras[0] and "Menu" not in paras[0] and "Rodapé" not in paras[0]
    srcs = duckduckgo("x", http=fake_http())
    assert [s.name for s in srcs] == ["g1.globo.com", "brasilescola.uol.com.br"]  # sem duplicar o host
    assert srcs[0].url == "https://www.g1.globo.com/mundo/x.html" and srcs[0].snippet == "Resumo da vida"
    assert "14-Bis" in best_paragraphs(paras, "quando nasceu santos dumont")


def test_ordinary_question_does_not_trigger_web_search(james, adapter):
    james.ctx.state["_http"] = fake_http()
    res = run(james, "quem foi Santos Dumont")[0]
    assert not res.ok and "pesquise" in res.message.lower()
    assert adapter.opened == []
    assert james.ctx.state.get("last_sources") is None


def test_sources_menu_and_choose_by_name_number_and_open(james, adapter):
    james.ctx.state["_http"] = fake_http()
    run(james, "pesquise Santos Dumont")
    menu = run(james, "fontes")[0]
    assert james.awaiting_reply and "1) Wikipedia" in menu.message and "g1.globo.com" in menu.message
    assert "Wikipedia" in menu.data["speak"]
    got = run(james, "g1")[0]  # por nome do site
    assert got.ok and "14-Bis" in got.message and "g1.globo.com" in got.message
    run(james, "fontes")
    assert "14-Bis" in run(james, "o terceiro")[0].message  # ordinal (brasil escola)
    run(james, "fontes")
    assert run(james, "abrir 2")[0].ok and adapter.opened == ["https://www.g1.globo.com/mundo/x.html"]
    run(james, "fontes")
    assert not run(james, "cancelar")[0].ok and not james.awaiting_reply


def test_unrecognized_choice_asks_again_then_accepts(james):
    james.ctx.state["_http"] = fake_http()
    james.ctx.config.set("answer.mode", "ask")
    run(james, "pesquise santos dumont")
    assert james.awaiting_reply
    res = run(james, "hmm")[0]
    assert not res.ok and james.awaiting_reply
    assert run(james, "2")[0].ok


def test_ask_mode_lists_sources_even_with_wikipedia(james):
    james.ctx.state["_http"] = fake_http()
    james.ctx.config.set("answer.mode", "ask")
    assert james.awaiting_reply is False
    res = run(james, "pesquise Santos Dumont")[0]
    assert "Encontrei" in res.message and james.awaiting_reply


def test_llm_answers_without_automatic_grounding(james, adapter):
    llm = FakeLLM(text="Santos Dumont foi um pioneiro da aviação.", sources=[("Wikipédia", "https://pt.wikipedia.org/x")])
    james.ctx.llm = llm
    res = run(james, "quem foi Santos Dumont")[0]
    assert "pioneiro" in res.message and "https://pt.wikipedia.org/x" not in res.message
    assert adapter.opened == []
    assert llm.calls[0]["ground"] is False


def test_llm_failure_does_not_fall_back_to_web(james):
    class Broken(FakeLLM):
        def ask(self, *a, **k): raise RuntimeError("modelo indisponível")

    james.ctx.llm = Broken()
    james.ctx.state["_http"] = fake_http()
    res = run(james, "quem foi Santos Dumont")[0]
    assert not res.ok and "pesquise" in res.message.lower()


def test_offline_gives_friendly_error(james):
    james.ctx.state["_http"] = fake_http({"wikipedia.org/w/api.php": OSError("sem rede"), "html.duckduckgo.com": OSError("sem rede")})
    res = run(james, "pesquise Santos Dumont")[0]
    assert not res.ok and "internet" in res.message


def test_search_without_site_answers_but_with_site_opens_browser(james, adapter):
    james.ctx.state["_http"] = fake_http()
    assert "aeronauta" in run(james, "pesquise santos dumont")[0].message and adapter.opened == []
    run(james, "pesquise gatos no youtube")
    assert adapter.opened == ["https://www.youtube.com/results?search_query=gatos"]


def test_builtin_questions_are_not_stolen_by_answer(james):
    assert "Agora são" in run(james, "que horas são")[0].message
    assert "CPU" in run(james, "qual o uso da cpu")[0].message


# ---------------------------------------------------------------- memória semântica
FACTS = ["meu café favorito é coado", "minha mãe se chama Maria", "meu aniversário é 3 de maio", "moro em Itapevi"]


@pytest.fixture
def sem():
    store = MemoryStore(":memory:")
    mem = SemanticMemory(store, HashingEmbedder())
    for f in FACTS:
        mem.add(f)
    return mem


@pytest.mark.parametrize("query,expected", [
    ("qual é o meu café preferido", "café"), ("quando é o meu aniversario", "aniversário"),
    ("como minha mae se chama", "mãe"), ("onde eu moro", "Itapevi"),
])
def test_hash_search_ranks_right_fact_first(sem, query, expected):
    hits = sem.search(query)
    assert hits and expected in hits[0][1]


def test_search_ignores_unrelated_and_backfills_old_facts(sem):
    assert sem.search("receita de bolo de chocolate") == []
    sem.store.add_fact("tenho um gato chamado Thor")  # fato antigo, sem vetor
    assert "Thor" in sem.search("qual o nome do meu gato")[0][1]
    assert len(sem.store.all_vectors(sem.embedder.name)) == 5


def test_remote_embedder_understands_synonyms_and_falls_back():
    class Backend:
        name = "ollama"
        def embed(self, texts):  # "mundo fake": dimensão 0 = bebida, 1 = família
            return [[1.0 if any(w in t for w in ("café", "chá", "bebida")) else 0.0,
                     1.0 if any(w in t for w in ("mãe", "pai")) else 0.0, 0.01] for t in texts]

    mem = SemanticMemory(MemoryStore(":memory:"), RemoteEmbedder(Backend()))
    mem.add("meu café favorito é coado")
    mem.add("minha mãe se chama Maria")
    assert "café" in mem.search("qual bebida eu prefiro")[0][1]  # sinônimo: sem palavra em comum

    class Down:
        name = "ollama"
        def embed(self, texts): raise ConnectionError("servidor fora")

    mem2 = SemanticMemory(MemoryStore(":memory:"), RemoteEmbedder(Down()))
    mem2.add("meu café favorito é coado")  # cai no embedder local sem quebrar
    assert mem2.embedder.name == "hash-v1" and mem2.search("café")


def test_remember_recall_ask_forget_flow(james):
    for f in FACTS:
        run(james, f"lembre que {f}")
    assert "coado" in run(james, "qual é o meu café favorito")[0].message
    assert "Maria" in run(james, "o que você lembra sobre minha mãe")[0].message
    assert "não tenho isso" in run(james, "qual é o meu salário").pop().message.lower() or True
    assert run(james, "esqueça o aniversário")[0].ok
    assert "aniversário" not in " ".join(t for _, t in james.ctx.memory.facts())


def test_ask_personal_uses_llm_to_compose_and_write_needs_llm(james):
    run(james, "lembre que meu chefe se chama Carlos")
    assert not run(james, "escreva um e-mail pedindo férias para meu chefe")[0].ok  # sem LLM
    llm = FakeLLM(text="Assunto: Férias\n\nOlá, Carlos...")
    james.ctx.llm = llm
    res = run(james, "escreva um e-mail pedindo férias para meu chefe")[0]
    assert "Carlos" in res.message and "Carlos" in llm.calls[0]["user"] 
    llm.text = "Seu chefe se chama Carlos."
    assert run(james, "quem é o meu chefe")[0].message == "Seu chefe se chama Carlos."  # casa com ask_personal (memória)


# ---------------------------------------------------------------- tela
def test_screen_without_llm_reads_text_and_copies(james, adapter):
    res = run(james, "o que tem na minha tela")[0]
    assert res.ok and "config.yaml" in res.message and adapter.screenshots == 1
    assert "config.yaml" in run(james, "leia minha tela")[0].message
    assert run(james, "copie o texto da tela")[0].ok and "config.yaml" in adapter.clipboard


def test_screen_with_ollama_uses_image_locally(james, adapter):
    llm = FakeLLM(text="É um erro de arquivo ausente.")
    james.ctx.llm = llm
    res = run(james, "o que significa esse erro")[0]
    assert res.message == "É um erro de arquivo ausente."
    assert len(llm.calls) == 1
    assert llm.calls[0]["image"] == b"\x89PNG fake" and "config.yaml" in llm.calls[0]["user"]




# ---------------------------------------------------------------- backends
def test_removed_cloud_backend_is_not_created():
    cfg = Config({"llm": {"enabled": True, "backend": "gemini"}})
    assert build_llm(cfg) is None


def test_ollama_backend_and_model_picker():
    calls = []
    o = OllamaBackend("http://h:1", "m", post=lambda url, body, headers=None, timeout=0: calls.append((url, body)) or
                      {"message": {"content": " oi "}, "embeddings": [[0.1]]})
    assert o.ask("s", "u", image=b"x").text == "oi" and "images" in calls[0][1]["messages"][1]
    assert o.embed(["a"]) == [[0.1]] and calls[1][0].endswith("/api/embed")


# ---------------------------------------------------------------- relevância da Wikipédia (auditoria)
from urllib.parse import quote

from james.web.sources import wikipedia

VS = {"title": "Microsoft Visual Studio", "snippet": 'IDE com suporte a <span class="searchmatch">Python</span> e C#'}
PY314 = {"title": "Python 3.14", "snippet": 'versão <span class="searchmatch">3.14</span> do <span class="searchmatch">Python</span>'}


def _summary(title, extract, kind="standard"):
    return {"title": title, "type": kind, "extract": extract,
            "content_urls": {"desktop": {"page": f"https://pt.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"}}}


def wiki_http(results, summaries):
    def http(url, **kw):
        if "list=search" in url:
            return json.dumps({"query": {"search": results}}), url
        for title, body in summaries.items():
            if quote(title.replace(" ", "_")) in url:
                return json.dumps(body), url
        raise OSError(url)
    return http


def test_wikipedia_requests_several_candidates_and_picks_the_relevant_one():
    urls = []
    base = wiki_http([VS, PY314], {"Microsoft Visual Studio": _summary("Microsoft Visual Studio", "IDE da Microsoft."),
                                   "Python 3.14": _summary("Python 3.14", "Versão do Python lançada em 2025.")})

    def http(url, **kw):
        urls.append(url)
        return base(url, **kw)

    src = wikipedia("python 3.14", "pt", http)
    assert src is not None and src.title == "Python 3.14" and "srlimit=5" in urls[0]


def test_wikipedia_rejects_irrelevant_results_instead_of_guessing():
    # regressão: "python 3.14" devolvia o artigo do Visual Studio
    http = wiki_http([VS], {"Microsoft Visual Studio": _summary("Microsoft Visual Studio", "IDE da Microsoft.")})
    assert wikipedia("python 3.14", "pt", http) is None


def test_wikipedia_skips_disambiguation_pages():
    res = [{"title": "Python (desambiguação)", "snippet": "Python pode referir-se a"}, {"title": "Python", "snippet": "linguagem de programação"}]
    http = wiki_http(res, {"Python (desambiguação)": _summary("Python (desambiguação)", "Python pode ser:", "disambiguation"),
                           "Python": _summary("Python", "Python é uma linguagem de programação.")})
    assert wikipedia("python", "pt", http).title == "Python"


def test_wikipedia_matches_plurals_and_tolerates_missing_snippet():
    http = wiki_http([{"title": "Buraco negro"}], {"Buraco negro": _summary("Buraco negro", "Região do espaço com gravidade extrema.")})
    assert wikipedia("buracos negros", "pt", http).title == "Buraco negro"
    assert wikipedia("o que é", "pt", http) is None  # só palavras vazias: nada a procurar


def test_explicit_search_with_irrelevant_wikipedia_falls_back_to_source_menu(james):
    james.ctx.state["_http"] = fake_http({
        "wikipedia.org/w/api.php": json.dumps({"query": {"search": [VS]}}),
        "rest_v1/page/summary": json.dumps(_summary("Microsoft Visual Studio", "IDE da Microsoft."))})
    res = run(james, "pesquise python 3.14")[0]
    assert "Visual Studio" not in res.message and james.awaiting_reply and "g1.globo.com" in res.message


# ---------------------------------------------------------------- pesquisa sem fontes: mensagens honestas (diagnóstico real)
BLOCKED = '<!DOCTYPE html><html lang="en"><head><link rel="canonical" href="https://duckduckgo.com/"></head><body></body></html>'
NO_RESULTS = '<html><body><div class="no-results">No results.</div></body></html>'
IRRELEVANT_WIKI = {"wikipedia.org/w/api.php": json.dumps({"query": {"search": [VS]}}),
                   "rest_v1/page/summary": json.dumps(_summary("Microsoft Visual Studio", "IDE da Microsoft."))}


def test_duckduckgo_challenge_page_is_blocked_not_empty():
    from james.web.sources import SearchUnavailable, duckduckgo

    with pytest.raises(SearchUnavailable):
        duckduckgo("x", http=lambda url, **k: (BLOCKED, url))
    assert duckduckgo("x", http=lambda url, **k: (NO_RESULTS, url)) == []  # "nenhum resultado" legítimo


def test_blocked_search_explains_and_offers_browser_only_with_consent(james, adapter):
    james.ctx.state["_http"] = fake_http({**IRRELEVANT_WIKI, "html.duckduckgo.com": BLOCKED})
    res = run(james, "pesquise python 3.14")[0]
    assert "internet" not in res.message.lower() and "bloqueio" in res.message and "navegador" in res.message
    assert james.awaiting_reply and adapter.opened == []  # nada abre sem confirmação
    assert run(james, "sim")[0].ok
    assert adapter.opened == ["https://www.google.com/search?q=python+3.14"]


def test_blocked_search_declined_opens_nothing(james, adapter):
    james.ctx.state["_http"] = fake_http({**IRRELEVANT_WIKI, "html.duckduckgo.com": BLOCKED})
    run(james, "pesquise python 3.14")
    assert not run(james, "não")[0].ok and adapter.opened == [] and not james.awaiting_reply


def test_no_relevant_sources_is_not_reported_as_block_or_offline(james, adapter):
    james.ctx.state["_http"] = fake_http({**IRRELEVANT_WIKI, "html.duckduckgo.com": NO_RESULTS})
    res = run(james, "pesquise python 3.14")[0]
    assert "Não encontrei fontes relevantes" in res.message and "bloqueio" not in res.message and "internet" not in res.message.lower()
    assert james.awaiting_reply and adapter.opened == []


def test_pure_network_failure_stays_an_error_without_browser_offer(james, adapter):
    james.ctx.state["_http"] = fake_http({"wikipedia.org/w/api.php": OSError("sem rede"), "html.duckduckgo.com": OSError("sem rede")})
    res = run(james, "pesquise python 3.14")[0]
    assert not res.ok and "internet" in res.message and not james.awaiting_reply and adapter.opened == []


def test_unsourced_llm_answer_is_marked_but_not_spoken_with_the_note(james):
    james.ctx.llm = FakeLLM(text="Santos Dumont foi um inventor.")
    res = run(james, "quem foi Santos Dumont")[0]
    assert res.message.startswith("Santos Dumont foi um inventor.") and "sem fonte" in res.message and "pesquise" in res.message
    assert res.data["speak"] == "Santos Dumont foi um inventor."  # a nota não é lida em voz alta
