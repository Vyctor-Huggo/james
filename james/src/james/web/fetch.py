"""Download educado de páginas + extração do texto principal (só biblioteca padrão)."""
from __future__ import annotations

import re
import urllib.request
from html.parser import HTMLParser

UA = "Mozilla/5.0 (X11; Linux x86_64) JamesAssistant/0.2 (+personal use)"


def http_get(url: str, headers: dict | None = None, timeout: float = 10.0, max_bytes: int = 1_500_000) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(max_bytes)
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace"), resp.geturl()


_SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg", "button", "select"}
_BLOCK = {"p", "li", "h1", "h2", "h3", "blockquote", "td", "div", "article", "section", "br"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth_skip = 0
        self.paragraphs: list[str] = []
        self._buf: list[str] = []

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        if text:
            self.paragraphs.append(text)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.depth_skip += 1
        elif tag in _BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag in _SKIP and self.depth_skip:
            self.depth_skip -= 1
        elif tag in _BLOCK:
            self._flush()

    def handle_data(self, data):
        if not self.depth_skip:
            self._buf.append(data)


def html_to_paragraphs(html: str, min_chars: int = 50) -> list[str]:
    p = _TextExtractor()
    p.feed(html)
    p._flush()
    return [t for t in p.paragraphs if len(t) >= min_chars]


def best_paragraphs(paragraphs: list[str], query: str, n: int = 2, max_chars: int = 700) -> str:
    """Escolhe os parágrafos que mais combinam com a pergunta (sem LLM)."""
    from ..nlu.text import fold

    words = {w for w in re.findall(r"\w+", fold(query)) if len(w) > 3}
    scored = []
    for i, para in enumerate(paragraphs[:60]):
        overlap = sum(1 for w in words if w in fold(para))
        scored.append((overlap * 2 - i * 0.05, i, para))
    chosen = sorted(sorted(scored, reverse=True)[:n], key=lambda x: x[1])
    text = " ".join(p for _, _, p in chosen)
    return text if len(text) <= max_chars else text[:max_chars].rsplit(" ", 1)[0] + "…"
