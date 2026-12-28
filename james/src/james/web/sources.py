"""Fontes para responder perguntas sem abrir o navegador: Wikipedia (API oficial) e DuckDuckGo (HTML)."""
from __future__ import annotations

import html as htmllib
import json
import re
import urllib.error
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlparse

from .fetch import http_get


@dataclass
class Source:
    name: str  # "Wikipedia", "g1.globo.com"
    title: str
    url: str
    snippet: str = ""
    text: str = ""  # já preenchido para a Wikipedia (extrato)


Http = Callable[[str], tuple[str, str]]


class SearchUnavailable(RuntimeError):
    """A fonte respondeu, mas sem resultados utilizáveis (ex.: desafio anti-robô do DuckDuckGo)."""


_STOP = {"o", "a", "os", "as", "um", "uma", "de", "do", "da", "dos", "das", "em", "no", "na", "nos", "nas", "que", "e", "ou",
         "para", "pra", "por", "com", "sobre", "qual", "quais", "quem", "quando", "onde", "como", "foi", "era", "eh", "sao",
         "the", "a", "an", "of", "to", "in", "on", "is", "are", "was", "what", "who", "when", "where", "how", "why", "about"}
_MIN_COVERAGE = 0.6  # fração das palavras da pergunta que o candidato precisa cobrir (título + trecho)
_CANDIDATES = 5


def _tokens(text: str) -> list[str]:
    from ..nlu.text import fold

    return [t for t in re.findall(r"\w+(?:[.\-]\w+)*", fold(text)) if t not in _STOP and len(t) > 1]


def _stem(token: str) -> str:
    return token if len(token) <= 5 else token[:5]  # "buracos"/"buraco" casam; "3.14" fica inteiro


def _relevance(query_tokens: list[str], title: str, snippet: str) -> tuple[bool, float]:
    """(alguma palavra da pergunta aparece no título?, fração das palavras cobertas por título + trecho)."""
    from ..nlu.text import fold

    t = fold(title)
    hay = t + " " + fold(re.sub(r"<[^>]+>", " ", htmllib.unescape(snippet or "")))
    stems = [_stem(q) for q in query_tokens]
    return any(x in t for x in stems), sum(1 for x in stems if x in hay) / len(stems)


def wikipedia(query: str, lang: str = "pt", http: Http = http_get) -> Source | None:
    """Artigo da Wikipédia só se for RELEVANTE para a pergunta; senão None (quem chama usa outras fontes)."""
    qt = _tokens(query)
    if not qt:
        return None
    search = (f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&srsearch={quote_plus(query)}"
              f"&srlimit={_CANDIDATES}&format=json")
    hits = json.loads(http(search)[0]).get("query", {}).get("search", [])
    scored = []
    for rank, hit in enumerate(hits):
        in_title, coverage = _relevance(qt, hit.get("title", ""), hit.get("snippet", ""))
        if in_title and coverage >= _MIN_COVERAGE:
            scored.append((-coverage, rank, hit["title"]))
    for _, _, title in sorted(scored):  # mais coberto primeiro; empate: ordem original da Wikipédia
        data = json.loads(http(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}")[0])
        extract = (data.get("extract") or "").strip()
        if not extract or data.get("type") == "disambiguation":
            continue  # página de desambiguação: tenta o próximo candidato
        url = data.get("content_urls", {}).get("desktop", {}).get("page") or f"https://{lang}.wikipedia.org/wiki/{quote(title)}"
        return Source("Wikipedia", data.get("title", title), url, extract[:200], extract)
    return None


class _DDG(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict] = []
        self._mode: str | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self.results.append({"url": a.get("href", ""), "title": "", "snippet": ""})
            self._mode = "title"
        elif tag == "a" and "result__snippet" in cls and self.results:
            self._mode = "snippet"

    def handle_endtag(self, tag):
        if tag == "a":
            self._mode = None

    def handle_data(self, data):
        if self._mode and self.results:
            self.results[-1][self._mode] += data


def _real_url(href: str) -> str:
    href = htmllib.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    q = parse_qs(urlparse(href).query)
    return unquote(q["uddg"][0]) if "uddg" in q else href


def duckduckgo(query: str, n: int = 4, http: Http = http_get) -> list[Source]:
    page = http(f"https://html.duckduckgo.com/html/?q={quote_plus(query)}")[0]
    parser = _DDG()
    parser.feed(page)
    if not parser.results and "no-results" not in page and "No results" not in page:
        # nem resultados nem a página de "nenhum resultado": quase certamente um desafio anti-robô (HTTP 202)
        raise SearchUnavailable("o DuckDuckGo não devolveu resultados (provável bloqueio de consultas automáticas)")
    out, seen = [], set()
    for r in parser.results:
        url = _real_url(r["url"])
        host = urlparse(url).netloc.removeprefix("www.")
        if not url.startswith("http") or "duckduckgo.com" in host or host in seen:
            continue
        seen.add(host)
        out.append(Source(host, re.sub(r"\s+", " ", r["title"]).strip(), url, re.sub(r"\s+", " ", r["snippet"]).strip()))
        if len(out) >= n:
            break
    return out


def is_local_url(url: str) -> bool:
    """True se a URL aponta para este computador (loopback)."""
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def _clean(text: object) -> str:
    return re.sub(r"\s+", " ", text).strip() if isinstance(text, str) else ""


def searxng(query: str, base_url: str, n: int = 4, lang: str = "pt", http: Http = http_get) -> list[Source]:
    """Resultados de uma instância SearXNG (API JSON). Cada falha típica vira uma mensagem que diz o que corrigir."""
    base = (base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise SearchUnavailable("o SearXNG está sem URL válida em answer.searxng_url (ex.: http://127.0.0.1:8080)")
    url = f"{base}/search?q={quote_plus(query)}&format=json&language={'en' if lang == 'en' else 'pt-BR'}"
    data = _searxng_json(url, http)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise SearchUnavailable("resposta inesperada do SearXNG")
    out = _searxng_sources(results, n)
    if not out:
        _check_engines(data)
    return out


def _searxng_json(url: str, http: Http):
    try:
        body = http(url)[0]
    except urllib.error.HTTPError as e:
        messages = {403: "o SearXNG recusou o formato JSON (403): habilite 'json' em search.formats no settings.yml "
                         "(veja `james-setup searxng init`)",
                    429: "o SearXNG limitou as consultas (429)"}
        raise SearchUnavailable(messages.get(e.code, f"o SearXNG respondeu HTTP {e.code}")) from e
    try:
        return json.loads(body)
    except ValueError as e:
        raise SearchUnavailable("o SearXNG não devolveu JSON (confira a URL e se 'json' está em search.formats)") from e


def _searxng_sources(results: list, n: int) -> list[Source]:
    """Conteúdo externo: só texto simples e links http(s); nada daqui vira instrução."""
    out, seen = [], set()
    for r in results:
        link = r.get("url") if isinstance(r, dict) else None
        if not isinstance(link, str) or not link.startswith(("http://", "https://")):
            continue
        host = urlparse(link).netloc.removeprefix("www.")
        if not host or host in seen:
            continue
        seen.add(host)
        out.append(Source(host, _clean(r.get("title")), link, _clean(r.get("content"))))
        if len(out) >= n:
            break
    return out


def _check_engines(data: dict) -> None:
    """Sem resultados porque os mecanismos não responderam (bloqueio/captcha), não porque não há nada."""
    down = [str(e[0] if isinstance(e, (list, tuple)) and e else e) for e in (data.get("unresponsive_engines") or [])]
    if down:
        raise SearchUnavailable("nenhum mecanismo de busca do SearXNG respondeu (" + ", ".join(down[:5]) + ")")


def _issue(source: str, e: Exception) -> tuple[str, str]:
    kind = "blocked" if isinstance(e, SearchUnavailable) else "network" if isinstance(e, OSError) else "other"
    return kind, f"{source}: {e}"


def gather(query: str, lang: str = "pt", n: int = 4, http: Http = http_get, *, provider: str = "duckduckgo",
           searxng_url: str | None = None) -> tuple[list[Source], list[tuple[str, str]]]:
    """Wikipédia primeiro (se houver artigo relevante), depois o provedor configurado (DuckDuckGo ou SearXNG).

    Devolve (fontes, problemas); cada problema é (tipo, texto) com tipo em {"network", "blocked", "provider", "other"}.
    """
    sources, issues = [], []
    try:
        wiki = wikipedia(query, lang, http)
        if wiki:
            sources.append(wiki)
    except Exception as e:
        issues.append(_issue("Wikipédia", e))
    if provider == "searxng":
        try:
            sources += searxng(query, searxng_url or "", n, lang, http)
        except SearchUnavailable as e:
            issues.append(("provider", str(e)))
        except OSError as e:  # instância fora do ar (não é "sem internet": o problema é o serviço local)
            issues.append(("provider", f"o SearXNG não respondeu em {searxng_url} ({e}); ele está rodando? (docker compose up -d)"))
        except Exception as e:
            issues.append(("provider", f"o SearXNG falhou ({e})"))
        return sources[: n + 1], issues
    try:
        sources += duckduckgo(query, n, http)
    except Exception as e:
        issues.append(_issue("DuckDuckGo", e))
    return sources[: n + 1], issues
