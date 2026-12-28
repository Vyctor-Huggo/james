"""CLI: REPL interativo ou modo one-shot (james "abra o firefox")."""
from __future__ import annotations

import argparse
import sys
import time

from . import __version__
from .bootstrap import build_assistant
from .config import Config, init_config
from .logging_setup import setup_logging
from .paths import state_dir

try:
    import readline
except ImportError:  # sem readline, sem histórico, mas funciona
    readline = None


def _c(code: str, text: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def _show_plan(assistant, text: str) -> None:
    plan = assistant.plan(text)
    if not plan:
        print("(sem plano: não entendi)")
        return
    for i, intent in enumerate(plan, 1):
        print(f"{i}. {intent.skill} {intent.params}  [{intent.source}]")


def _print(results, color: bool, tts, lang: str) -> None:
    for res in results:
        if not res.message:
            continue
        mark = _c("32", "✓", color) if res.ok else _c("31", "✗", color)
        print(f"{mark} {res.message}")
        if tts and res.ok:
            tts.speak(res.data.get("speak") or res.message.splitlines()[0], lang)


_VALUE_OPTIONS = {"--lang", "--config"}  # opções que consomem o argumento seguinte


def _split_command(argv: list[str]) -> tuple[list[str], list[str]]:
    """Separa as opções do James do texto do comando.

    A partir da primeira palavra que não é opção, tudo é o comando, inclusive tokens como `-la`
    (senão `james execute o comando ls -la` era lido como opção). `--` marca o início do comando.
    """
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            return argv[:i], argv[i + 1:]
        if tok.startswith("-") and tok != "-":
            i += 2 if tok in _VALUE_OPTIONS else 1
            continue
        break
    return argv[:i], argv[i:]


def _arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="james", description="James, seu assistente de terminal", allow_abbrev=False,
        usage="james [opções] [comando ...]",
        epilog="Tudo o que vier depois das opções é o comando (ex.: james --dry-run execute o comando ls -la). "
               "Use '--' para separar explicitamente.")
    ap.add_argument("command", nargs="*", help="comando único (sem isso, abre o modo interativo)")
    ap.add_argument("--lang", choices=["auto", "pt", "en"], help="idioma das respostas")
    ap.add_argument("--speak", action="store_true", help="fala as respostas (precisa de espeak-ng)")
    ap.add_argument("--dry-run", action="store_true", help="mostra o plano sem executar")
    ap.add_argument("--config", help="caminho do config.toml")
    ap.add_argument("--debug", action="store_true", help="logs também no terminal")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--init-config", action="store_true", help="cria o config.toml com um modelo comentado e mostra onde ele fica")
    ap.add_argument("--daemon", action="store_true", help="roda só o agendador (lembretes/timers/agenda) em segundo plano")
    ap.add_argument("--version", action="version", version=f"james {__version__}")
    return ap


def _make_tts():
    from .voice.tts import EspeakTTS

    tts = EspeakTTS()
    if tts.available:
        return tts
    print("(espeak-ng não encontrado: seguindo sem voz)", file=sys.stderr)
    return None


def _run_daemon(assistant, alert) -> int:
    assistant.start_background(alert)
    print("James em segundo plano (lembretes, timers e agenda). Ctrl+C encerra.")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0


def _run_once(assistant, text: str, color: bool, tts) -> int:
    results = assistant.handle(text)
    _print(results, color, tts, assistant.ctx.lang)
    while assistant.awaiting_reply and sys.stdin.isatty():  # confirmações também no comando único
        try:
            answer = input(_c("36", "> ", color)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            answer = ""
        if not answer:  # sair sempre é possível, inclusive do modo de ensino
            assistant.cancel_pending()
            print("Cancelado.")
            break
        results = assistant.handle(answer)
        _print(results, color, tts, assistant.ctx.lang)
    return 0 if all(r.ok for r in results) else 1


def _load_history(lines: int):
    """Arquivo do histórico da seta para cima, ou None se desligado (e então apagado)."""
    hist = state_dir() / "history"
    if lines <= 0:
        hist.unlink(missing_ok=True)
        return None
    if not readline:
        return None
    hist.parent.mkdir(parents=True, exist_ok=True)
    try:
        readline.read_history_file(hist)
    except OSError:
        pass
    return hist


def _save_history(hist, lines: int) -> None:
    if hist is None:
        return
    try:
        readline.set_history_length(lines)
        readline.write_history_file(hist)
        hist.chmod(0o600)
    except OSError:
        pass


def _repl(assistant, alert, color: bool, tts) -> int:
    lines = int(assistant.ctx.config.get("privacy.input_history_lines", 1000))
    hist = _load_history(lines)
    assistant.start_background(alert)
    print(f"James {__version__} — diga 'ajuda'. /plan <frase> mostra o plano, /quit sai.")
    while True:
        try:
            line = input(_c("36", "james> ", color)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("/quit", "/exit", "sair", "exit", "quit", "tchau", "bye"):
            break
        if line.startswith("/plan "):
            _show_plan(assistant, line[6:])
            continue
        _print(assistant.handle(line), color, tts, assistant.ctx.lang)
    _save_history(hist, lines)
    return 0


def main(argv: list[str] | None = None) -> int:
    opts, command = _split_command(list(sys.argv[1:] if argv is None else argv))
    args = _arg_parser().parse_args(opts)

    if args.init_config:
        path, created = init_config(args.config)
        print(("Criei " if created else "Já existe: ") + str(path))
        return 0
    cfg = Config.load(args.config)
    if args.lang:
        cfg.set("language", args.lang)
    setup_logging("DEBUG" if args.debug else cfg.get("logging.level", "INFO"),
                  state_dir() / "james.log", console=args.debug)
    color = sys.stdout.isatty() and not args.no_color
    try:
        assistant = build_assistant(cfg)
    except NotImplementedError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    tts = _make_tts() if args.speak or cfg.get("speech.speak") else None

    def alert(text: str) -> None:
        print(f"\n{_c('33', text, color)}")
        if tts:
            tts.speak(text.lstrip("⏰📅 "), assistant.ctx.lang)

    if args.daemon:
        return _run_daemon(assistant, alert)
    if not command:
        return _repl(assistant, alert, color, tts)
    if args.dry_run:
        _show_plan(assistant, " ".join(command))
        return 0
    return _run_once(assistant, " ".join(command), color, tts)


if __name__ == "__main__":
    raise SystemExit(main())
