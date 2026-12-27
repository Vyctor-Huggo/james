from __future__ import annotations

import mimetypes
from pathlib import Path

from ..nlu.patterns import ART, PREP_WITH, V_OPEN
from ..nlu.text import fold
from .base import Result, skill
from .web import is_url, normalize_url, open_site, resolve_site

PRONOUNS = {"ele", "ela", "isso", "esse", "essa", "este", "esta", "it", "this", "that"}
BROWSER_WORDS = {"navegador", "browser", "web browser", "internet", "navegador web"}
FILES_WORDS = {"gerenciador de arquivos", "explorador de arquivos", "explorador", "file manager", "files", "arquivos"}
BUILTIN_ALIASES = {
    "vscode": "visual studio code", "vs code": "visual studio code", "code": "visual studio code",
    "word": "libreoffice writer", "excel": "libreoffice calc", "powerpoint": "libreoffice impress",
}


def _alias(ctx, q: str) -> str:
    aliases = {fold(k): fold(v) for k, v in {**BUILTIN_ALIASES, **ctx.config.get("aliases", {})}.items()}
    return aliases.get(q, q)


def _launch(ctx, app, args=()) -> Result:
    ctx.adapter.launch_app(app, args)
    ctx.state["last_app"] = app.name
    return Result.success(ctx.t(f"Abrindo {app.name}.", f"Opening {app.name}."), app=app.name)


def launch_with(ctx, app_query: str, path: Path) -> Result:
    """Abre `path` em um app específico, preferindo o que declara suporte ao tipo do arquivo."""
    found = [a for s, a in ctx.adapter.find_apps(_alias(ctx, fold(app_query))) if s >= 70]
    if not found:
        return Result.error(ctx.t(f"Não encontrei o app '{app_query}'.", f"I couldn't find the app '{app_query}'."))
    mime = mimetypes.guess_type(str(path))[0] or ("inode/directory" if path.is_dir() else None)
    preferred = [a for a in found if mime and mime in a.mimetypes]
    app = (preferred or found)[0]
    ctx.adapter.launch_app(app, [str(path)])
    return Result.success(ctx.t(f"Abrindo {path.name} no {app.name}.", f"Opening {path.name} in {app.name}."))


def _open_last(ctx) -> Result:
    last = ctx.state.get("last_created")
    if not last:
        return Result.error(ctx.t("Não sei a que você se refere.", "I don't know what you're referring to."))
    ctx.adapter.open_target(str(last))
    return Result.success(ctx.t(f"Abrindo {Path(last).name}.", f"Opening {Path(last).name}."))


@skill(
    "open_app",
    description="Abre um aplicativo, site ou o navegador",
    category="sistema",
    params={"target": "nome do aplicativo ou site"},
    priority=10,
    patterns=[rf"{V_OPEN}\s+{ART}(?P<target>.+)"],
    examples=["abra o firefox", "abra o youtube", "open the browser"],
)
def open_app(ctx, target):
    raw = target.strip()
    q = _alias(ctx, fold(raw))
    if q in PRONOUNS:
        return _open_last(ctx)
    adapter = ctx.adapter
    if q in BROWSER_WORDS:
        app = adapter.default_browser()
        if app:
            return _launch(ctx, app)
        adapter.open_target("about:blank")
        return Result.success(ctx.t("Abrindo o navegador.", "Opening the browser."))
    if q in FILES_WORDS:
        adapter.open_target(str(Path.home()))
        return Result.success(ctx.t("Abrindo o gerenciador de arquivos.", "Opening the file manager."))
    found = adapter.find_apps(q)
    if found and found[0][0] >= 85:  # app instalado vence site (ex.: Spotify)
        return _launch(ctx, found[0][1])
    site = resolve_site(q)
    if site:
        # "abra o youtube" => precisa do navegador: o programa padrão cuida disso
        return open_site(ctx, site)
    if is_url(raw):
        adapter.open_target(normalize_url(raw))
        return Result.success(ctx.t(f"Abrindo {raw} no navegador.", f"Opening {raw} in your browser."))
    if found:
        return _launch(ctx, found[0][1])
    return Result.error(ctx.t(f"Não encontrei nenhum app ou site chamado '{raw}'.",
                              f"I couldn't find any app or site called '{raw}'."))


@skill(
    "open_with",
    description="Abre o item recém-criado em um aplicativo específico",
    category="sistema",
    params={"app": "aplicativo a usar"},
    priority=60,
    patterns=[rf"{V_OPEN}\s+(?:(?:ele|ela|it|isso|this|that)\s+)?{PREP_WITH}\s+{ART}(?P<app>.+)"],
    examples=["crie um arquivo de texto e abra no libreoffice"],
)
def open_with(ctx, app):
    last = ctx.state.get("last_created")
    if not last:  # sem item de contexto, "abra no X" vira "abra o X"
        if "open_app" in (ctx.config.get("security.blocked_skills") or []):
            return Result.error(ctx.t("Essa ação está bloqueada pela política de segurança.",
                                      "This action is blocked by the security policy."))
        return open_app(ctx, app)
    return launch_with(ctx, app, Path(last))
