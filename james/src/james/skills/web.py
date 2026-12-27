from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote_plus

from ..nlu.patterns import V_SEARCH
from ..nlu.text import fold
from .base import Result, skill


@dataclass(frozen=True)
class Site:
    key: str
    title: str
    home: str
    search: str | None
    aliases: tuple[str, ...]


SITES = [
    Site("youtube", "YouTube", "https://www.youtube.com", "https://www.youtube.com/results?search_query={q}", ("youtube", "you tube")),
    Site("google", "Google", "https://www.google.com", "https://www.google.com/search?q={q}", ("google",)),
    Site("gmail", "Gmail", "https://mail.google.com", None, ("gmail", "email", "e-mail")),
    Site("github", "GitHub", "https://github.com", "https://github.com/search?q={q}", ("github", "git hub")),
    Site("wikipedia", "Wikipedia", "https://{lang}.wikipedia.org", "https://{lang}.wikipedia.org/w/index.php?search={q}", ("wikipedia", "wiki")),
    Site("maps", "Google Maps", "https://maps.google.com", "https://www.google.com/maps/search/{q}", ("maps", "google maps", "mapas")),
    Site("spotify", "Spotify", "https://open.spotify.com", "https://open.spotify.com/search/{q}", ("spotify",)),
    Site("whatsapp", "WhatsApp Web", "https://web.whatsapp.com", None, ("whatsapp", "zap", "whatsapp web")),
    Site("calendar", "Google Agenda", "https://calendar.google.com", None, ("agenda", "calendar", "google agenda", "google calendar")),
    Site("drive", "Google Drive", "https://drive.google.com", None, ("drive", "google drive")),
]

_URL = re.compile(
    r"^(?:https?://\S+|(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|dev|br|gov|edu|app|ai|me|co|uk|pt)(?:/\S*)?)$",
    re.I,
)


def resolve_site(query: str) -> Site | None:
    q = fold(query).strip().removeprefix("site ").removeprefix("o site ").strip()
    return next((s for s in SITES if q in s.aliases), None)


def is_url(text: str) -> bool:
    return bool(_URL.match(text.strip()))


def normalize_url(text: str) -> str:
    text = text.strip()
    return text if re.match(r"https?://", text, re.I) else "https://" + text


def open_site(ctx, site: Site, query: str | None = None) -> Result:
    fmt = {"lang": ctx.lang, "q": quote_plus(query or "")}
    url = (site.search if query and site.search else site.home).format(**fmt)
    ctx.adapter.open_target(url)
    ctx.state["last_site"] = site.key
    if query:
        return Result.success(ctx.t(f"Pesquisando '{query}' no {site.title}.", f"Searching '{query}' on {site.title}."), url=url)
    return Result.success(ctx.t(f"Abrindo o {site.title} no navegador.", f"Opening {site.title} in your browser."), url=url)


@skill(
    "search_web",
    description="Pesquisa na web (Google, YouTube, Wikipedia, Maps, GitHub...)",
    category="web",
    params={"query": "o que pesquisar", "site": "site onde pesquisar (opcional)", "conn": "palavra de ligação (interno)"},
    priority=45,
    patterns=[
        rf"{V_SEARCH}\s+(?:por\s+|for\s+)?(?P<query>.+)\s+(?P<conn>no|na|on|in)\s+(?P<site>[a-z ]+)",
        rf"{V_SEARCH}\s+(?:por\s+|for\s+)?(?P<query>.+)",
    ],
    examples=["pesquise gatos engraçados no youtube", "search for python tutorials"],
)
def search_web(ctx, query, site=None, conn=None):
    chosen = resolve_site(site) if site else None
    if site and not chosen:  # "no" fazia parte da busca: "pesquise lugares no brasil"
        query, chosen = f"{query} {conn} {site}", None
    if chosen is None:
        last = next((s for s in SITES if s.key == ctx.state.get("last_site")), None)
        if last and last.search:
            chosen = last
        elif ctx.config.get("answer.mode", "auto") != "browser":
            from .answer import answer_query  # pesquisa explícita: consulta fontes da web sem abrir o navegador

            return answer_query(ctx, query, research=True)
        else:
            chosen = resolve_site("google")
    if not chosen.search:
        chosen = resolve_site("google")
    return open_site(ctx, chosen, query)
