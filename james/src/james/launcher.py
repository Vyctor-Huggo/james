"""james-up: inicializador do James.

Verifica e, quando necessário, sobe o que o James usa (Ollama, SearXNG) e abre o James (texto ou voz). Tudo que toca o
mundo externo entra por `Env`, então o orquestrador é testável sem Docker, Ollama ou sudo.

Regras (veja docs/INICIALIZADOR.md): só comandos fixos com `shell=False`; `sudo` apenas com a sua confirmação (ou --yes) e
somente para `systemctl start ollama` e `docker compose`; nada aqui passa pelo LLM; só é parado o que o próprio
inicializador iniciou (e só se não houver --keep).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from . import searxng_setup
from .config import Config

OLLAMA_URL = "https://ollama.com/download"


@dataclass
class Env:
    """Tudo o que o inicializador faz no mundo externo (injetável nos testes)."""

    run: Callable = subprocess.run
    popen: Callable = subprocess.Popen
    which: Callable = shutil.which
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    out: Callable[[str], None] = print
    ask: Callable[[str], bool] | None = None
    http: Callable | None = None  # GET -> (texto, url)
    post: Callable | None = None  # POST JSON -> dict

    def __post_init__(self) -> None:
        if self.http is None:
            from .web.fetch import http_get
            self.http = http_get
        if self.post is None:
            from .llm.base import _post_json
            self.post = _post_json
        if self.ask is None:
            self.ask = _ask_terminal


def _ask_terminal(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False  # sem terminal interativo, nada de confirmar por conta própria
    try:
        return input(f"{prompt} (s/n) ").strip().lower() in ("s", "sim", "y", "yes")
    except EOFError:
        return False


@dataclass
class Outcome:
    ok: bool
    detail: str = ""
    started: bool = False  # foi este inicializador que ligou? (só isso será parado no fim)


@dataclass
class Options:
    llm: bool = True
    search: bool = True
    voice: bool = False
    assume_yes: bool = False
    keep: bool = False
    strict: bool = False
    timeout: float = 90.0
    james_args: list[str] = field(default_factory=list)


def wait_until(env: Env, predicate: Callable[[], bool], timeout: float, interval: float = 1.0) -> bool:
    deadline = env.clock() + timeout
    while True:
        if predicate():
            return True
        if env.clock() >= deadline:
            return False
        env.sleep(interval)


def _tail(text: str | None, n: int = 3) -> str:
    return " | ".join((text or "").strip().splitlines()[-n:])


def _confirm(env: Env, opts: Options, prompt: str) -> bool:
    if opts.assume_yes:
        env.out(f"    {prompt} → sim (--yes)")
        return True
    return bool(env.ask(prompt))


# ---------------------------------------------------------------- Ollama
class OllamaService:
    name = "Ollama"

    def __init__(self, env: Env, cfg: Config, opts: Options):
        self.env, self.opts = env, opts
        self.host = str(cfg.get("llm.host", "http://localhost:11434")).rstrip("/")
        self.model = str(cfg.get("llm.model", "llama3.1"))
        self._child = None

    # -- consultas
    def _tags(self) -> list[str] | None:
        try:
            data = json.loads(self.env.http(f"{self.host}/api/tags")[0])
        except Exception:
            return None
        return [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)] if isinstance(data, dict) else None

    def api_ready(self) -> bool:
        return self._tags() is not None

    def has_model(self) -> bool:
        names = self._tags() or []
        base = self.model if ":" in self.model else f"{self.model}:latest"
        return any(n in (self.model, base) for n in names)

    def managed_by_systemd(self) -> bool:
        if not self.env.which("systemctl"):
            return False
        try:
            return self.env.run(["systemctl", "cat", "ollama"], capture_output=True, text=True).returncode == 0
        except OSError:
            return False

    def status(self) -> Outcome:
        if not self.api_ready():
            return Outcome(False, f"não responde em {self.host}")
        return Outcome(True, f"rodando; modelo {self.model} " + ("instalado" if self.has_model() else "NÃO instalado"))

    # -- ações
    def start(self) -> Outcome:
        env, opts = self.env, self.opts
        if self.api_ready():
            return self._ensure_model(Outcome(True, "já estava rodando"))
        if not env.which("ollama"):
            return Outcome(False, f"o Ollama não está instalado ({OLLAMA_URL})")
        if self.managed_by_systemd():
            # O serviço do sistema guarda os modelos em outro diretório que um `ollama serve` avulso: subir um segundo
            # servidor não enxergaria o modelo e tentaria baixá-lo de novo. Por isso só o `systemctl` é usado.
            if wait_until(env, self.api_ready, 3):
                return self._ensure_model(Outcome(True, "já estava rodando"))
            if not _confirm(env, opts, "O Ollama é um serviço do sistema e está parado. Iniciar com `sudo systemctl start ollama`?"):
                return Outcome(False, "serviço parado (inicie com: sudo systemctl start ollama)")
            res = env.run(["sudo", "systemctl", "start", "ollama"])
            if res.returncode != 0:
                return Outcome(False, f"`sudo systemctl start ollama` falhou (código {res.returncode})")
            started = False  # serviço do sistema: nunca é parado por aqui
        else:
            self._child = env.popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            started = True
        if not wait_until(env, self.api_ready, min(opts.timeout, 60)):
            return Outcome(False, "iniciado, mas a API não respondeu a tempo", started)
        return self._ensure_model(Outcome(True, "iniciado agora", started))

    def _ensure_model(self, outcome: Outcome) -> Outcome:
        if self.has_model():
            outcome.detail += f"; modelo {self.model} pronto"
            return outcome
        env = self.env
        if not _confirm(env, self.opts, f"O modelo {self.model} não está instalado. Baixar agora (pode levar vários GB)?"):
            outcome.ok = False
            outcome.detail += f"; modelo {self.model} ausente (ollama pull {self.model})"
            return outcome
        res = env.run(["ollama", "pull", self.model])
        if res.returncode != 0 or not self.has_model():
            outcome.ok = False
            outcome.detail += f"; falha ao baixar {self.model}"
        else:
            outcome.detail += f"; modelo {self.model} baixado"
        return outcome

    def warm_up(self) -> None:
        """Carrega o modelo na memória (sem isso, o 1º pedido paga o carregamento). Falhas são ignoradas."""
        try:
            self.env.post(f"{self.host}/api/generate", {"model": self.model, "prompt": "", "keep_alive": "30m", "stream": False},
                          timeout=300)
        except Exception:
            pass

    def stop(self) -> None:
        if self._child is not None:
            self._child.terminate()
            try:
                self._child.wait(timeout=5)
            except Exception:
                self._child.kill()
            self._child = None


# ---------------------------------------------------------------- SearXNG
class SearxngService:
    name = "SearXNG"

    def __init__(self, env: Env, cfg: Config, opts: Options, directory: Path | None = None):
        self.env, self.opts = env, opts
        self.url = str(cfg.get("answer.searxng_url") or "http://127.0.0.1:8080")
        self.dir = directory or searxng_setup.default_dir()
        self._sudo = False
        self._started = False

    @property
    def compose_file(self) -> Path:
        return self.dir / "docker-compose.yml"

    def ready(self) -> bool:
        return searxng_setup.check(self.url, http=self.env.http)[0]

    def status(self) -> Outcome:
        ok, lines = searxng_setup.check(self.url, http=self.env.http)
        verdict = next((l for l in lines if l.startswith(("✓", "✗"))), "")  # a causa vem na 1ª linha; as seguintes são dicas
        return Outcome(ok, verdict.removeprefix("✓ ").removeprefix("✗ "))

    def _compose_base(self) -> list[str] | None:
        if self.env.which("docker"):
            try:
                if self.env.run(["docker", "compose", "version"], capture_output=True, text=True).returncode == 0:
                    return ["docker", "compose"]
            except OSError:
                pass
        if self.env.which("docker-compose"):
            return ["docker-compose"]
        return None

    def _compose(self, base: list[str], *args: str, sudo: bool = False):
        argv = [*base, "-f", str(self.compose_file), *args]
        if sudo:
            return self.env.run(["sudo", *argv])  # interativo: a senha do sudo é pedida no seu terminal
        return self.env.run(argv, capture_output=True, text=True)

    def start(self) -> Outcome:
        env = self.env
        if self.ready():
            return Outcome(True, f"já estava respondendo em {self.url}")
        base = self._compose_base()
        if base is None:
            return Outcome(False, "Docker não encontrado (Ubuntu: sudo apt install docker.io docker-compose-v2)")
        if not self.compose_file.exists():
            port = urlparse(self.url).port or searxng_setup.DEFAULT_PORT
            searxng_setup.init_dir(self.dir, port)
            env.out(f"    arquivos do SearXNG criados em {self.dir}")
        res = self._compose(base, "up", "-d")
        err = (res.stderr or "") if hasattr(res, "stderr") else ""
        if res.returncode != 0 and "permission denied" in err.lower():
            if not _confirm(env, self.opts, "O Docker negou permissão. Repetir com `sudo`?"):
                return Outcome(False, "sem permissão no Docker (use sudo ou adicione seu usuário ao grupo docker)")
            self._sudo = True
            res = self._compose(base, "up", "-d", sudo=True)
            err = ""
        if res.returncode != 0:
            low = err.lower()
            if "cannot connect to the docker daemon" in low or "is the docker daemon running" in low:
                return Outcome(False, "o serviço do Docker está parado (sudo systemctl start docker)")
            return Outcome(False, f"`docker compose up -d` falhou: {_tail(err) or 'sem detalhes'}")
        self._started = True
        if not wait_until(env, self.ready, self.opts.timeout, interval=2.0):
            return Outcome(False, f"subiu, mas não respondeu em {self.opts.timeout:.0f}s (veja: docker compose logs)", True)
        return Outcome(True, f"pronto em {self.url}", True)

    def stop(self, force: bool = False) -> None:
        if not (self._started or force):
            return
        base = self._compose_base()
        if base and self.compose_file.exists():
            self._compose(base, "stop", sudo=self._sudo)
        self._started = False


# ---------------------------------------------------------------- orquestrador
class Launcher:
    def __init__(self, cfg: Config, env: Env, opts: Options):
        self.cfg, self.env, self.opts = cfg, env, opts
        self.ollama = OllamaService(env, cfg, opts) if opts.llm and cfg.get("llm.enabled") and cfg.get("llm.backend") == "ollama" else None
        self.searx = SearxngService(env, cfg, opts) if opts.search and cfg.get("answer.provider") == "searxng" else None
        self.problems: list[str] = []

    @property
    def services(self) -> list:
        return [s for s in (self.ollama, self.searx) if s is not None]

    def _line(self, mark: str, name: str, detail: str) -> None:
        self.env.out(f"  {mark} {name:<8} {detail}")

    def environment(self) -> list[str]:
        notes = []
        if sys.version_info < (3, 11):
            notes.append("Python 3.11+ é exigido")
        if sys.prefix == sys.base_prefix:
            notes.append("fora de uma .venv (use ./james-up, que ativa a .venv do projeto)")
        return notes

    def status(self) -> bool:
        env = self.env
        env.out("James: estado do ambiente")
        for note in self.environment():
            env.out(f"  ⚠ {note}")
        if self.ollama is None:
            self._line("–", "Ollama", "não usado (llm.enabled/backend no config)")
        if self.searx is None:
            self._line("–", "SearXNG", "não usado (answer.provider != searxng)")
        all_ok = True
        for svc in self.services:
            st = svc.status()
            self._line("✓" if st.ok else "✗", svc.name, st.detail)
            all_ok &= st.ok
        return all_ok

    def up(self) -> bool:
        env = self.env
        env.out("James: iniciando serviços")
        for note in self.environment():
            env.out(f"  ⚠ {note}")
        for svc in self.services:
            t0 = env.clock()
            env.out(f"  … {svc.name}: verificando")
            out = svc.start()
            self._line("✓" if out.ok else "✗", svc.name, f"{out.detail} ({env.clock() - t0:.0f}s)" if out.started else out.detail)
            if not out.ok:
                self.problems.append(f"{svc.name}: {out.detail}")
                if self.opts.strict:
                    return False
            if svc is self.ollama and out.ok:
                threading.Thread(target=svc.warm_up, daemon=True, name="james-ollama-warmup").start()
                self._line("…", "Modelo", "pré-carregando na memória em segundo plano")
        if self.problems:
            env.out("  ⚠ O James inicia assim mesmo; o que falhou fica indisponível (use --strict para abortar).")
        return not self.problems

    def cleanup(self) -> None:
        if self.opts.keep:
            return
        for svc in reversed(self.services):
            try:
                svc.stop()
            except Exception as e:  # nunca esconder o resultado do James por causa de uma falha ao desligar
                self.env.out(f"  ⚠ não consegui parar {svc.name}: {e}")

    def down(self) -> None:
        if self.searx is not None:
            self.searx.stop(force=True)
            self.env.out("  ✓ SearXNG parado (docker compose stop).")
        if self.ollama is not None:
            self.env.out("  – Ollama não é parado por aqui (se for serviço do sistema: sudo systemctl stop ollama).")


def voice_missing() -> list[str]:
    """O que falta para o modo de voz (sem tocar no microfone)."""
    missing = []
    try:
        from .voice.dataset import VoiceDataset
        if not VoiceDataset().model_path.exists():
            missing.append("modelo da wake word (james-voice record wake && james-voice train)")
    except Exception:
        missing.append("módulo de voz (pip install -e \".[voice,stt,tts]\")")
    for mod, hint in (("faster_whisper", "faster-whisper"), ("numpy", "numpy")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(f"{hint} (pip install -e \".[voice,stt,tts]\")")
    return missing


def run_james(opts: Options, config_path: str | None) -> int:
    args = list(opts.james_args)
    if config_path and "--config" not in args:
        args = ["--config", config_path, *args]
    if opts.voice:
        from .voice.cli import main as voice_main
        return voice_main(["--config", config_path, "run"] if config_path else ["run"])
    from .cli import main as james_main
    return james_main(args)


def _parse(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    if "--" in argv:
        i = argv.index("--")
        argv, rest = argv[:i], argv[i + 1:]
    else:
        rest = []
    ap = argparse.ArgumentParser(
        prog="james-up", description="Inicia o que o James precisa (Ollama, SearXNG) e abre o James.",
        epilog="Argumentos para o James vão depois de `--` (ex.: james-up -- --speak).")
    ap.add_argument("--status", action="store_true", help="só mostra o estado dos serviços (não inicia nada)")
    ap.add_argument("--down", action="store_true", help="para o SearXNG (docker compose stop) e sai")
    ap.add_argument("--voice", action="store_true", help="abre o assistente por voz (james-voice run) em vez do terminal")
    ap.add_argument("--no-llm", action="store_true", help="não inicia o Ollama")
    ap.add_argument("--no-search", action="store_true", help="não inicia o SearXNG")
    ap.add_argument("--yes", action="store_true", help="aceita as confirmações (sudo do Ollama/Docker e download do modelo)")
    ap.add_argument("--keep", action="store_true", help="não para, ao sair, o que o inicializador iniciou")
    ap.add_argument("--strict", action="store_true", help="aborta se algum serviço falhar")
    ap.add_argument("--timeout", type=float, default=90.0, help="segundos para esperar cada serviço")
    ap.add_argument("--config", help="caminho do config.toml")
    return ap.parse_args(argv), rest


def main(argv: list[str] | None = None, env: Env | None = None) -> int:
    args, rest = _parse(list(sys.argv[1:] if argv is None else argv))
    env = env or Env()
    cfg = Config.load(args.config)
    opts = Options(llm=not args.no_llm, search=not args.no_search, voice=args.voice, assume_yes=args.yes, keep=args.keep,
                   strict=args.strict, timeout=args.timeout, james_args=rest)
    launcher = Launcher(cfg, env, opts)
    if args.status:
        return 0 if launcher.status() else 1
    if args.down:
        launcher.down()
        return 0
    if opts.voice:
        missing = voice_missing()
        if missing:
            env.out("✗ O modo de voz precisa de:\n  - " + "\n  - ".join(missing) + "\n  (veja: james-voice doctor)")
            return 1
    try:
        if not launcher.up() and opts.strict:
            env.out("✗ Abortado (--strict).")
            return 1
        env.out("\nJames: tudo pronto. Abrindo…\n" if not launcher.problems
                else "\nJames: abrindo com limitações (veja os ✗ acima)…\n")
        return run_james(opts, args.config)
    finally:
        launcher.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
