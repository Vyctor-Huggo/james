"""Inicializador (james-up): orquestração testada com um ambiente falso (sem Docker, Ollama ou sudo reais)."""
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from james import launcher as L
from james import searxng_setup
from james.config import Config

ROOT = Path(__file__).resolve().parents[1]


class FakeProc:
    def __init__(self):
        self.terminated = self.killed = False

    def terminate(self): self.terminated = True
    def wait(self, timeout=None): return 0
    def kill(self): self.killed = True


class FakeEnv:
    """Ollama, Docker, systemctl e sudo simulados; o relógio é falso (sleep só avança o tempo)."""

    def __init__(self, *, ollama_up=False, models=("llama3.1:latest",), systemd=False, binaries=("ollama", "docker", "systemctl"),
                 searx_up=False, compose_v2=True, perm_denied=False, compose_fail=None, searx_never_ready=False, answers=()):
        self.t = 0.0
        self.lines, self.runs, self.popens, self.posts, self.prompts, self.procs = [], [], [], [], [], []
        self.ollama_up, self.models, self.systemd, self.binaries = ollama_up, list(models), systemd, set(binaries)
        self.searx_up, self.compose_v2, self.perm_denied = searx_up, compose_v2, perm_denied
        self.compose_fail, self.searx_never_ready, self.answers = compose_fail, searx_never_ready, list(answers)
        self.env = L.Env(run=self.run, popen=self.popen, which=self.which, sleep=self.sleep, clock=self.clock,
                         out=self.lines.append, ask=self.ask, http=self.http, post=self.post)

    # --- o "mundo"
    def http(self, url, **kw):
        if url.endswith("/api/tags"):
            if not self.ollama_up:
                raise ConnectionRefusedError(111, "recusada")
            return json.dumps({"models": [{"name": n} for n in self.models]}), url
        if "/search?" in url:
            if not self.searx_up:
                raise ConnectionRefusedError(111, "recusada")
            return json.dumps({"results": [{"title": "T", "url": "https://a.com/x", "content": "c"}]}), url
        raise OSError(f"sem rota: {url}")

    def run(self, argv, **kw):
        assert isinstance(argv, list), "argv tem de ser lista"
        assert not kw.get("shell"), "shell=True é proibido"
        self.runs.append(list(argv))
        cp = lambda rc=0, err="": subprocess.CompletedProcess(argv, rc, stdout="", stderr=err)
        if argv[:3] == ["systemctl", "cat", "ollama"]:
            return cp(0 if self.systemd else 1)
        if argv[:4] == ["sudo", "systemctl", "start", "ollama"]:
            self.ollama_up = True
            return cp()
        if argv[:2] == ["ollama", "pull"]:
            self.models.append(argv[2] if ":" in argv[2] else argv[2] + ":latest")
            return cp()
        if argv[:3] == ["docker", "compose", "version"]:
            return cp(0 if self.compose_v2 else 1)
        sudo = argv[0] == "sudo"
        core = argv[1:] if sudo else argv
        if core[:2] == ["docker", "compose"] or core[:1] == ["docker-compose"]:
            if "stop" in core:
                self.searx_up = False
                return cp()
            if "up" in core:
                if self.perm_denied and not sudo:
                    return cp(1, "permission denied while trying to connect to the Docker daemon socket")
                if self.compose_fail:
                    return cp(1, self.compose_fail)
                self.searx_up = not self.searx_never_ready
                return cp()
        return cp()

    def popen(self, argv, **kw):
        self.popens.append(list(argv))
        if argv == ["ollama", "serve"]:
            self.ollama_up = True
        proc = FakeProc()
        self.procs.append(proc)
        return proc

    def which(self, name): return f"/usr/bin/{name}" if name in self.binaries else None
    def sleep(self, s): self.t += s
    def clock(self): return self.t

    def ask(self, prompt):
        self.prompts.append(prompt)
        return self.answers.pop(0) if self.answers else False

    def post(self, url, body, **kw):
        self.posts.append((url, body))
        return {}

    @property
    def text(self): return "\n".join(self.lines)


def cfg(provider="searxng", llm=True, url="http://127.0.0.1:8080", model="llama3.1"):
    return Config({"llm": {"enabled": llm, "backend": "ollama", "host": "http://localhost:11434", "model": model},
                   "answer": {"provider": provider, "searxng_url": url}})


@pytest.fixture(autouse=True)
def data_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))  # os arquivos do SearXNG nunca vão para a pasta real
    return tmp_path


def launcher(fake, config=None, **opts):
    return L.Launcher(config or cfg(), fake.env, L.Options(**opts))


def join_warmup():
    for t in threading.enumerate():
        if t.name == "james-ollama-warmup":
            t.join(2)


def compose_runs(fake, word):
    return [r for r in fake.runs if word in r and ("compose" in r or "docker-compose" in r)]


# ---------------------------------------------------------------- estado e serviços já rodando
def test_status_reports_without_starting_anything():
    fake = FakeEnv(ollama_up=True, searx_up=False)
    assert launcher(fake).status() is False  # SearXNG parado
    assert "✓ Ollama" in fake.text and "✗ SearXNG" in fake.text and "llama3.1 instalado" in fake.text
    assert fake.popens == [] and not any("up" in r or r[:2] == ["sudo", "systemctl"] for r in fake.runs)


def test_everything_running_means_nothing_is_started_or_stopped():
    searxng_setup.init_dir(searxng_setup.default_dir(), 8080)
    fake = FakeEnv(ollama_up=True, searx_up=True)
    lch = launcher(fake)
    assert lch.up() is True
    join_warmup()
    lch.cleanup()
    assert fake.popens == [] and compose_runs(fake, "up") == [] and compose_runs(fake, "stop") == []
    assert fake.posts and fake.posts[0][1]["keep_alive"] == "30m" and fake.posts[0][1]["model"] == "llama3.1"


def test_status_shows_the_cause_not_only_the_hint():
    fake = FakeEnv(ollama_up=True, searx_up=False)
    launcher(fake).status()
    assert "Não consegui conectar" in fake.text  # a causa, não só "O contêiner está rodando?"


def test_banner_does_not_claim_everything_is_ready_when_a_service_failed(conf, monkeypatch):
    monkeypatch.setattr(L, "run_james", lambda *a: 0)
    ok = FakeEnv(ollama_up=True, searx_up=True)
    L.main(["--config", conf], env=ok.env)
    assert "tudo pronto" in ok.text and "limitações" not in ok.text
    bad = FakeEnv(ollama_up=True, binaries=("ollama",))  # sem docker
    L.main(["--config", conf], env=bad.env)
    assert "tudo pronto" not in bad.text and "abrindo com limitações" in bad.text


def test_unused_services_are_listed_as_not_used():
    fake = FakeEnv()
    lch = launcher(fake, cfg(provider="duckduckgo", llm=False))
    assert lch.services == [] and lch.up() is True
    assert "não usado" in (lch.status() and fake.text)


def test_flags_no_llm_and_no_search():
    fake = FakeEnv()
    lch = launcher(fake, llm=False, search=False)
    assert lch.services == []


# ---------------------------------------------------------------- Ollama
def test_systemd_ollama_asks_before_sudo_and_never_spawns_a_second_server():
    fake = FakeEnv(systemd=True, answers=[True])
    lch = launcher(fake, cfg(provider="duckduckgo"))
    assert lch.up() is True
    assert ["sudo", "systemctl", "start", "ollama"] in fake.runs and fake.popens == []
    assert len(fake.prompts) == 1 and "systemctl start ollama" in fake.prompts[0]
    lch.cleanup()
    assert not any(p.terminated for p in fake.procs) and not any("stop" in r for r in fake.runs)  # serviço do sistema: não é parado


def test_declined_sudo_is_a_soft_failure_and_strict_aborts_before_next_service():
    fake = FakeEnv(systemd=True, answers=[False])
    soft = launcher(fake)
    assert soft.up() is False and "serviço parado" in fake.text and fake.runs.count(["sudo", "systemctl", "start", "ollama"]) == 0
    assert compose_runs(fake, "up") != [] or fake.searx_up  # o SearXNG ainda foi tentado (modo suave)
    fake2 = FakeEnv(systemd=True, answers=[False])
    assert launcher(fake2, strict=True).up() is False
    assert compose_runs(fake2, "up") == []  # strict: parou no primeiro problema


def test_assume_yes_skips_the_prompt_but_says_so():
    fake = FakeEnv(systemd=True)
    assert launcher(fake, cfg(provider="duckduckgo"), assume_yes=True).up() is True
    assert fake.prompts == [] and "--yes" in fake.text


def test_without_systemd_a_child_server_is_started_and_terminated_on_exit():
    fake = FakeEnv(systemd=False)
    lch = launcher(fake, cfg(provider="duckduckgo"))
    assert lch.up() is True
    assert fake.popens == [["ollama", "serve"]] and not fake.procs[0].terminated
    lch.cleanup()
    assert fake.procs[0].terminated


def test_keep_leaves_everything_running():
    fake = FakeEnv(systemd=False)
    lch = launcher(fake, keep=True)
    lch.up()
    lch.cleanup()
    assert not fake.procs[0].terminated and compose_runs(fake, "stop") == []


def test_ollama_not_installed_points_to_the_download_page():
    fake = FakeEnv(binaries=("docker",))
    lch = launcher(fake, cfg(provider="duckduckgo"))
    assert lch.up() is False and "ollama.com/download" in fake.text and fake.popens == []


def test_missing_model_is_downloaded_only_with_consent():
    fake = FakeEnv(ollama_up=True, models=(), answers=[True])
    assert launcher(fake, cfg(provider="duckduckgo")).up() is True
    assert ["ollama", "pull", "llama3.1"] in fake.runs and "baixado" in fake.text
    fake = FakeEnv(ollama_up=True, models=(), answers=[False])
    assert launcher(fake, cfg(provider="duckduckgo")).up() is False
    assert not any(r[:2] == ["ollama", "pull"] for r in fake.runs) and "ollama pull llama3.1" in fake.text


@pytest.mark.parametrize("model,installed,expected", [
    ("llama3.1", "llama3.1:latest", True), ("llama3.1:8b", "llama3.1:8b", True), ("llama3.1:8b", "llama3.1:latest", False),
    ("llama3", "llama3.1:latest", False), ("llama3.1", "llama3.1:8b", False)])
def test_model_name_matching(model, installed, expected):
    svc = L.OllamaService(FakeEnv(ollama_up=True, models=(installed,)).env, cfg(model=model), L.Options())
    assert svc.has_model() is expected


def test_warm_up_swallows_errors():
    fake = FakeEnv(ollama_up=True)
    fake.env.post = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("lento"))
    L.OllamaService(fake.env, cfg(), L.Options()).warm_up()  # não levanta


def test_model_name_never_reaches_a_shell():
    fake = FakeEnv(ollama_up=True, models=(), answers=[True])
    launcher(fake, cfg(provider="duckduckgo", model="x; rm -rf /")).up()
    assert ["ollama", "pull", "x; rm -rf /"] in fake.runs  # um único argumento, sem shell (o FakeEnv.run recusa shell=True)


# ---------------------------------------------------------------- SearXNG
def test_searxng_is_created_started_waited_and_stopped_at_exit(data_home):
    fake = FakeEnv(ollama_up=True)
    lch = launcher(fake)
    assert lch.up() is True
    compose = searxng_setup.default_dir() / "docker-compose.yml"
    assert compose.exists() and "127.0.0.1:8080:8080" in compose.read_text()
    assert ["docker", "compose", "-f", str(compose), "up", "-d"] in fake.runs and "pronto" in fake.text
    lch.cleanup()
    assert ["docker", "compose", "-f", str(compose), "stop"] in fake.runs and fake.searx_up is False


def test_searxng_port_comes_from_the_configured_url(data_home):
    fake = FakeEnv(ollama_up=True)
    launcher(fake, cfg(url="http://127.0.0.1:8099")).up()
    assert "127.0.0.1:8099:8080" in (searxng_setup.default_dir() / "docker-compose.yml").read_text()


def test_already_running_searxng_is_left_alone():
    searxng_setup.init_dir(searxng_setup.default_dir(), 8080)  # o compose existe: só a regra "não fui eu que subi" impede o stop
    fake = FakeEnv(ollama_up=True, searx_up=True)
    lch = launcher(fake)
    lch.up()
    lch.cleanup()
    assert compose_runs(fake, "up") == [] and compose_runs(fake, "stop") == [] and "já estava respondendo" in fake.text


def test_docker_missing_gives_the_install_hint():
    fake = FakeEnv(ollama_up=True, binaries=("ollama",))
    assert launcher(fake).up() is False and "docker.io docker-compose-v2" in fake.text


def test_old_docker_compose_v1_binary_is_used_when_the_plugin_is_missing():
    fake = FakeEnv(ollama_up=True, compose_v2=False, binaries=("ollama", "docker", "docker-compose"))
    assert launcher(fake).up() is True
    assert compose_runs(fake, "up")[0][0] == "docker-compose"


def test_docker_permission_denied_asks_for_sudo_and_stops_with_sudo(data_home):
    fake = FakeEnv(ollama_up=True, perm_denied=True, answers=[True])
    lch = launcher(fake)
    assert lch.up() is True and "negou permissão" in fake.prompts[0]
    assert any(r[0] == "sudo" and "up" in r for r in fake.runs)
    lch.cleanup()
    assert any(r[0] == "sudo" and "stop" in r for r in fake.runs)
    fake = FakeEnv(ollama_up=True, perm_denied=True, answers=[False])
    assert launcher(fake).up() is False and "sem permissão no Docker" in fake.text
    assert not any(r[0] == "sudo" for r in fake.runs)


def test_docker_daemon_stopped_and_generic_compose_failure_are_explained():
    fake = FakeEnv(ollama_up=True, compose_fail="Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?")
    assert launcher(fake).up() is False and "sudo systemctl start docker" in fake.text
    fake = FakeEnv(ollama_up=True, compose_fail="linha1\nlinha2\nerro: porta 8080 em uso")
    assert launcher(fake).up() is False and "porta 8080 em uso" in fake.text


def test_searxng_that_never_answers_times_out_instead_of_hanging():
    fake = FakeEnv(ollama_up=True, searx_never_ready=True)
    lch = launcher(fake, timeout=10)
    assert lch.up() is False and "não respondeu em 10s" in fake.text
    assert fake.t < 30  # o relógio falso prova que o laço termina
    lch.cleanup()
    assert compose_runs(fake, "stop")  # subiu (foi ele que ligou), então é ele que desliga


# ---------------------------------------------------------------- main(), argumentos e ciclo de vida
TOML = '[llm]\nenabled = true\nbackend = "ollama"\nmodel = "llama3.1"\n[answer]\nprovider = "searxng"\nsearxng_url = "http://127.0.0.1:8080"\n'


@pytest.fixture
def conf(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(TOML)
    return str(p)


def test_main_forwards_arguments_after_double_dash_and_returns_jamess_exit_code(conf, monkeypatch):
    fake = FakeEnv(ollama_up=True, searx_up=True)
    seen = {}
    monkeypatch.setattr(L, "run_james", lambda opts, cfg_path: seen.update(args=opts.james_args, cfg=cfg_path) or 7)
    assert L.main(["--config", conf, "--keep", "--", "--speak", "--lang", "en"], env=fake.env) == 7
    assert seen == {"args": ["--speak", "--lang", "en"], "cfg": conf}
    assert "tudo pronto" in fake.text


def test_main_cleans_up_even_when_james_crashes(conf, monkeypatch):
    fake = FakeEnv(ollama_up=True)
    def boom(opts, cfg_path):
        raise RuntimeError("falha no James")
    monkeypatch.setattr(L, "run_james", boom)
    with pytest.raises(RuntimeError):
        L.main(["--config", conf], env=fake.env)
    assert compose_runs(fake, "stop")  # o SearXNG que ele subiu é parado mesmo assim


def test_main_strict_aborts_without_opening_james(conf, monkeypatch):
    fake = FakeEnv(ollama_up=True, binaries=("ollama",))  # sem docker
    called = []
    monkeypatch.setattr(L, "run_james", lambda *a: called.append(1) or 0)
    assert L.main(["--config", conf, "--strict"], env=fake.env) == 1 and called == []
    assert L.main(["--config", conf], env=fake.env) == 0 and called == [1]  # modo suave: abre o James com aviso
    assert "inicia assim mesmo" in fake.text


def test_main_status_never_starts_or_opens(conf, monkeypatch):
    fake = FakeEnv(ollama_up=True, searx_up=True)
    monkeypatch.setattr(L, "run_james", lambda *a: pytest.fail("não deve abrir o James"))
    assert L.main(["--config", conf, "--status"], env=fake.env) == 0
    fake = FakeEnv(ollama_up=True, searx_up=False)
    assert L.main(["--config", conf, "--status"], env=fake.env) == 1
    assert fake.popens == [] and compose_runs(fake, "up") == []


def test_main_down_stops_searxng_even_if_started_by_someone_else(conf, data_home):
    searxng_setup.init_dir(searxng_setup.default_dir(), 8080)
    fake = FakeEnv(searx_up=True)
    assert L.main(["--config", conf, "--down"], env=fake.env) == 0
    assert compose_runs(fake, "stop") and fake.searx_up is False and "não é parado por aqui" in fake.text


def test_main_voice_requires_its_prerequisites(conf, monkeypatch):
    fake = FakeEnv(ollama_up=True, searx_up=True)
    monkeypatch.setattr(L, "voice_missing", lambda: ["modelo da wake word"])
    monkeypatch.setattr(L, "run_james", lambda *a: pytest.fail("sem pré-requisitos não abre a voz"))
    assert L.main(["--config", conf, "--voice"], env=fake.env) == 1 and "wake word" in fake.text
    monkeypatch.setattr(L, "voice_missing", lambda: [])
    monkeypatch.setattr(L, "run_james", lambda opts, cfg_path: 0 if opts.voice else 9)
    assert L.main(["--config", conf, "--voice"], env=fake.env) == 0


def test_run_james_forwards_config_and_uses_the_right_entry_point(monkeypatch):
    import james.cli
    import james.voice.cli
    got = {}
    monkeypatch.setattr(james.cli, "main", lambda a: got.update(text=a) or 0)
    monkeypatch.setattr(james.voice.cli, "main", lambda a: got.update(voice=a) or 0)
    L.run_james(L.Options(james_args=["--speak"]), "/tmp/c.toml")
    L.run_james(L.Options(voice=True), "/tmp/c.toml")
    assert got["text"] == ["--config", "/tmp/c.toml", "--speak"] and got["voice"] == ["--config", "/tmp/c.toml", "run"]
    L.run_james(L.Options(james_args=["--config", "/x.toml"]), "/tmp/c.toml")
    assert got["text"] == ["--config", "/x.toml"]  # não duplica --config


def test_environment_warnings(monkeypatch):
    fake = FakeEnv(ollama_up=True, searx_up=True)
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    launcher(fake).status()
    assert "fora de uma .venv" in fake.text


def test_default_env_is_wired_to_the_real_world():
    e = L.Env()
    assert e.run is subprocess.run and e.which is shutil.which and callable(e.http) and callable(e.post) and callable(e.ask)


# ---------------------------------------------------------------- wrapper e registro
def test_wrapper_script_is_executable_valid_bash_and_uses_the_project_venv():
    script = ROOT / "james-up"
    assert script.exists() and os.access(script, os.X_OK) and stat.S_IMODE(script.stat().st_mode) & 0o111
    text = script.read_text()
    assert text.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in text
    assert '.venv/bin/python' in text and "-m james.launcher" in text and 'exec "$PY"' in text
    if shutil.which("bash"):
        assert subprocess.run(["bash", "-n", str(script)]).returncode == 0


def test_console_script_is_registered():
    assert 'james-up = "james.launcher:main"' in (ROOT / "pyproject.toml").read_text()
