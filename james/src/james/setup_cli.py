"""james-setup: configuração guiada (config, Spotify, tela e agenda)."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import Config, init_config

SPOTIFY_GUIDE = """\
Spotify — passo a passo (3 minutos):
  1. Você precisa de conta Spotify Premium (a API só controla o player de contas Premium).
  2. Abra https://developer.spotify.com/dashboard e entre com a sua conta; crie um app (nome livre).
  3. No app, em "Redirect URIs", adicione EXATAMENTE:  http://127.0.0.1:{port}/callback
     (use 127.0.0.1, não 'localhost'; o Spotify não aceita mais localhost).
  4. Marque "Web API", salve e copie o "Client ID" (você NÃO precisa do Client Secret).
  5. Rode:  james-setup spotify --client-id SEU_CLIENT_ID
     O navegador abre, você autoriza, e pronto: o login fica salvo e renova sozinho.
  6. Deixe o aplicativo do Spotify aberto (ou o James o abre por você) e peça: "quero ouvir Linkin Park".
Limites do modo pessoal do Spotify: 1 app por desenvolvedor e até 5 usuários autorizados; tudo para uso próprio.
"""


def cmd_config(args, cfg) -> int:
    path, created = init_config(args.config)
    print(("Criei " if created else "Já existe: ") + str(path))
    print("Edite o arquivo, tire o '#' das linhas que quiser ativar e salve.")
    if args.edit:
        opener = shutil.which("xdg-open") or shutil.which("open")
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif opener:
            subprocess.Popen([opener, str(path)])
    return 0


def cmd_spotify(args, cfg) -> int:
    from .spotify import SpotifyClient, SpotifyError, login

    port = int(cfg.get("spotify.redirect_port", 8888))
    client_id = args.client_id or cfg.get("spotify.client_id")
    if not client_id:
        print(SPOTIFY_GUIDE.format(port=port))
        return 1
    try:
        login(client_id, port)
        print("✓ Login salvo.")
        devices = SpotifyClient().devices()
        print("  dispositivos:", ", ".join(d["name"] for d in devices) or "nenhum aberto agora (abra o Spotify)")
    except SpotifyError as e:
        print(f"✗ {e}")
        return 2
    return 0


def cmd_screen(args, cfg) -> int:
    from .system import get_adapter

    adapter = get_adapter()
    path = Path(tempfile.gettempdir()) / "james_screen_test.png"
    try:
        adapter.screenshot(path)
        print(f"✓ captura ok: {path}")
        text = " ".join(adapter.ocr(path, cfg.get("screen.ocr_langs", "por+eng")).split())
        print(f"✓ OCR ok ({len(text)} caracteres): {text[:200]}")
    except Exception as e:
        print(f"✗ {e}")
        return 2
    return 0


def cmd_searxng(args, cfg) -> int:
    from . import searxng_setup as S

    if args.action == "init":
        directory = Path(args.dir).expanduser() if args.dir else S.default_dir()
        try:
            res = S.init_dir(directory, args.port, args.force)
        except ValueError as e:
            print(f"✗ {e}")
            return 2
        for p in res["created"]:
            print(f"✓ criado: {p}")
        for p in res["kept"]:
            print(f"= mantido (use --force para recriar; isso troca o secret_key): {p}")
        if not shutil.which("docker"):
            print("\n⚠ Docker não encontrado. Ubuntu 24.04: `sudo apt install docker.io docker-compose-v2` (os dois pacotes existem no "
                  "repositório do Ubuntu). Prefira o apt à versão snap, que pode não enxergar a pasta oculta ~/.local/share; e não misture "
                  "com o docker-ce oficial (conflitam). Outras distros: https://docs.docker.com/engine/install/ . "
                  "Confira depois com `docker compose version`.")
        print(f"\nPróximos passos:\n  1. cd {res['dir']} && docker compose up -d     (ou com sudo)\n"
              f"  2. james-setup searxng check --url {res['url']}\n"
              f"  3. Em james-setup config --edit, ative:\n       [answer]\n       provider = \"searxng\"\n"
              f"       searxng_url = \"{res['url']}\"")
        return 0
    url = args.url or cfg.get("answer.searxng_url") or f"http://127.0.0.1:{args.port}"
    ok, lines = S.check(url)
    print("\n".join(lines))
    return 0 if ok else 1


def cmd_calendar(args, cfg) -> int:
    from .bootstrap import build_assistant
    from .skills.agenda import import_ics_text, sync_sources
    from .agenda.ics import to_ics

    ctx = build_assistant(cfg).ctx
    if args.action == "sync":
        urls = cfg.get("calendar.ics_urls") or []
        if not urls:
            print("Nenhum calendário configurado. No Google Agenda: Configurações → Integrar agenda → "
                  "'Endereço secreto no formato iCal' e coloque em [calendar] ics_urls no config.toml.")
            return 1
        print("\n".join(sync_sources(ctx)))
    elif args.action == "import":
        n = import_ics_text(ctx, Path(args.file).read_text(encoding="utf-8", errors="replace"), "import")
        print(f"{n} eventos importados.")
    elif args.action == "export":
        events = [e for e in ctx.memory.all_events() if e["source"] == "local"]
        Path(args.file).write_text(to_ics(events), encoding="utf-8")
        print(f"{len(events)} eventos exportados para {args.file} (importe no Google Agenda).")
    return 0


def _delete_voice_commands(root: Path) -> int:
    """Áudios e transcrições dos comandos não entendidos (o treino da wake word fica)."""
    files = list((root / "cmd").glob("*.wav"))
    for f in files:
        f.unlink(missing_ok=True)
    index = root / "index.jsonl"
    if index.is_file():
        kept = [line for line in index.read_text(encoding="utf-8").splitlines(True) if '"kind": "cmd"' not in line]
        index.write_text("".join(kept), encoding="utf-8")
    return len(files)


def cmd_data(args, cfg) -> int:
    """Exporta ou apaga os dados pessoais guardados pelo James."""
    import json

    from .memory.store import MemoryStore
    from .paths import data_dir, state_dir

    store = MemoryStore(data_dir() / "memory.db")
    if args.action == "export":
        if not args.target:
            print("Informe o arquivo: james-setup data export dados.json")
            return 1
        out = Path(args.target).expanduser()
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600) if not out.exists() else None
        if fd is None:
            print(f"✗ {out} já existe; escolha outro nome.")
            return 1
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(store.export_data(), f, ensure_ascii=False, indent=2)
        print(f"Dados exportados para {out}.")
        return 0
    targets = [*store.TABLES, "voice-commands", "all"]
    if args.target not in targets:
        print("Escolha o que apagar: " + " | ".join(targets))
        return 1
    if not args.yes:
        print(f"Isso apaga '{args.target}' em definitivo. Repita com --yes para confirmar.")
        return 1
    n = 0 if args.target == "voice-commands" else store.delete_data(args.target)
    if args.target in ("voice-commands", "all"):
        n += _delete_voice_commands(data_dir() / "voice")
    if args.target in ("history", "all"):  # o histórico do terminal guarda as frases digitadas
        (state_dir() / "history").unlink(missing_ok=True)
    if args.target == "all":
        for log_file in state_dir().glob("james.log*"):
            log_file.unlink(missing_ok=True)
    print(f"{n} registro(s) apagado(s).")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="james-setup", description="Configuração guiada do James")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("config", help="cria o config.toml e mostra onde ele fica")
    c.add_argument("--edit", action="store_true", help="abre o arquivo no editor padrão")
    c.set_defaults(fn=cmd_config)
    sp = sub.add_parser("spotify", help="login do Spotify (PKCE)")
    sp.add_argument("--client-id")
    sp.set_defaults(fn=cmd_spotify)
    sub.add_parser("screen", help="testa captura de tela e OCR").set_defaults(fn=cmd_screen)
    sx = sub.add_parser("searxng", help="cria e testa uma instância SearXNG privada para pesquisas")
    sx.add_argument("action", choices=["init", "check"])
    sx.add_argument("--dir", help="pasta dos arquivos (padrão: dados do James)")
    sx.add_argument("--port", type=int, default=8080)
    sx.add_argument("--force", action="store_true", help="recria os arquivos (gera outro secret_key)")
    sx.add_argument("--url", help="URL a testar (padrão: answer.searxng_url ou http://127.0.0.1:PORTA)")
    sx.set_defaults(fn=cmd_searxng)
    cal = sub.add_parser("calendar", help="sincroniza/importa/exporta a agenda")
    cal.add_argument("action", choices=["sync", "import", "export"])
    cal.add_argument("file", nargs="?")
    cal.set_defaults(fn=cmd_calendar)
    data = sub.add_parser("data", help="exporta ou apaga os seus dados")
    data.add_argument("action", choices=["export", "delete"])
    data.add_argument("target", nargs="?", help="arquivo (export) ou history|facts|procedures|reminders|events|voice-commands|all (delete)")
    data.add_argument("--yes", action="store_true", help="confirma a exclusão")
    data.set_defaults(fn=cmd_data)
    args = ap.parse_args(argv)
    return args.fn(args, Config.load(args.config))


if __name__ == "__main__":
    raise SystemExit(main())
