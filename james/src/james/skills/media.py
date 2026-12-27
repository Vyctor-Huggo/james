from __future__ import annotations

from urllib.parse import quote

from ..nlu.text import fold
from .base import Result, skill
from .web import SITES, open_site, resolve_site

_THING = r"(?:\s+(?:a\s+)?(?:musica|music|song|track|midia|media))?"


@skill(
    "media_control",
    description="Controla o player de mídia (pausar, continuar, próxima, anterior)",
    category="mídia",
    params={"action": "pause | play | next | previous"},
    priority=60,
    choices={"action": ("pause", "play", "next", "previous")},
    patterns=[
        (rf"(?:pause|pausar|pausa|pare){_THING}", {"action": "pause"}),
        (rf"(?:continue|continuar|retome|resume|play|toque|toca){_THING}", {"action": "play"}),
        (rf"(?:proxima|next|pule|skip){_THING}", {"action": "next"}),
        (rf"(?:anterior|previous|volte){_THING}", {"action": "previous"}),
    ],
    examples=["pausa", "próxima música", "continue"],
)
def media_control(ctx, action):
    from ..system.base import AdapterError

    try:
        ctx.adapter.media(action)
    except AdapterError:
        if ctx.spotify is None:
            raise
        {"pause": ctx.spotify.pause, "play": ctx.spotify.resume, "next": ctx.spotify.next, "previous": ctx.spotify.previous}[action]()
    labels = {"pause": ("Pausado.", "Paused."), "play": ("Tocando.", "Playing."),
              "next": ("Próxima faixa.", "Next track."), "previous": ("Faixa anterior.", "Previous track.")}
    return Result.success(ctx.t(*labels[action]))


_PLAY_VERB = (
    r"(?:toque|toca|tocar|play|ouvir|quero\s+ouvir|i\s+want\s+to\s+(?:listen\s+to|hear)|listen\s+to)\s+"
    r"(?:(?:a|o|as|os|uma|um|some)\s+)?(?:(?:musica|musicas|song|songs|music|banda|artista|artist|band)\s+(?:d[aeo]s?\s+|by\s+)?)?"
)
_PUT_VERB = r"(?:coloque|coloca|ponha|put\s+on)\s+(?:uma\s+|a\s+|some\s+)?(?:musica|musicas|song|music)\s+(?:d[aeo]s?\s+|by\s+)?"
_ON_SITE = r"\s+(?P<conn>no|na|on|in|pelo|pela|via|usando|using)\s+(?P<site>[a-z ]+)"


@skill(
    "play_music",
    description="Procura uma música/artista no Spotify ou em outro site (ex.: 'no youtube')",
    category="mídia",
    params={"query": "artista, música ou playlist", "site": "site/app onde tocar (opcional)", "conn": "palavra de ligação (interno)"},
    priority=40,
    patterns=[
        # query gananciosa: o ÚLTIMO "no/on/..." separa o site ("living on a prayer no youtube")
        rf"{_PLAY_VERB}(?P<query>.+){_ON_SITE}",
        rf"{_PLAY_VERB}(?P<query>.+)",
        rf"{_PUT_VERB}(?P<query>.+){_ON_SITE}",
        rf"{_PUT_VERB}(?P<query>.+)",
    ],
    examples=["quero ouvir Linkin Park", "toque Living on a Prayer no youtube"],
)
def play_music(ctx, query, site=None, conn=None):
    chosen = resolve_site(site) if site else None
    if site and not chosen:  # "no/on" fazia parte do título: "toque Livin on a Prayer"
        query, site = f"{query} {conn} {site}", None
    if chosen is not None and chosen.key != "spotify":
        if chosen.search is None:
            return Result.error(ctx.t(f"Não sei pesquisar músicas no {chosen.title}.", f"I can't search music on {chosen.title}."))
        # TODO(autoplay): tocar de verdade pede mpv+yt-dlp (YouTube) ou a Spotify Web API (OAuth)
        return open_site(ctx, chosen, query)
    if ctx.spotify is not None and (chosen is None or chosen.key == "spotify"):
        from ..spotify import SpotifyError

        def launch() -> None:
            apps = [a for s, a in ctx.adapter.find_apps("spotify") if s >= 85]
            if apps:
                ctx.adapter.launch_app(apps[0])

        try:
            name = ctx.spotify.play_best(query, launch=launch)
            return Result.success(ctx.t(f"Tocando {name} no Spotify.", f"Playing {name} on Spotify."), autoplay=True)
        except SpotifyError as e:  # sem Premium, sem dispositivo...: avisa e cai na busca
            ctx.log.warning("spotify api: %s", type(e).__name__)
            ctx.state["spotify_note"] = str(e)
    note = ctx.state.pop("spotify_note", None)
    if any(s >= 85 for s, _ in ctx.adapter.find_apps("spotify")):
        ctx.adapter.open_target("spotify:search:" + quote(query))
        res = Result.success(ctx.t(f"Abri a busca por '{query}' no Spotify.", f"Opened a Spotify search for '{query}'."), autoplay=False)
    else:
        res = open_site(ctx, resolve_site("spotify"), query)
    if note:
        res.message += f"\n({note})"
    return res
