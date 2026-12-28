"""Configuração em TOML (~/.config/james/config.toml) mesclada com padrões."""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path
from typing import Any

from .paths import config_dir

DEFAULTS: dict[str, Any] = {
    "language": "auto",  # auto | pt | en
    "paths": {"workspace": ""},  # onde criar arquivos/pastas; vazio = pasta Documentos
    "aliases": {},  # {"vscode": "visual studio code"}
    "shell": {"safe": ["ls", "pwd", "date", "uptime", "whoami"], "timeout": 30, "cwd": "", "env_pass": []},
    "security": {"llm_confirm_from": 1, "confirm_ttl": 120, "grant_ttl": 0, "blocked_skills": [], "confirm_level2": "never"},
    "privacy": {"history_days": 90, "reminders_days": 30, "voice_commands_days": 30, "input_history_lines": 1000},
    "llm": {
        "enabled": False,
        "backend": "ollama",  # único backend disponível: Ollama local
        "host": "http://localhost:11434",
        "model": "llama3.1",
        "embed_model": "nomic-embed-text",
        "plan_retries": 1,
        "chat": True,  # conversar quando nenhum comando for reconhecido
    },
    "answer": {"mode": "auto", "sources": 4, "provider": "duckduckgo", "searxng_url": ""},  # pesquisa explícita: auto | ask (lista fontes) | browser
    "memory": {"embedder": "hash"},  # hash (local) | ollama (embeddings locais)
    "spotify": {"client_id": "", "redirect_port": 8888},
    "calendar": {"ics_urls": [], "notify_minutes": 10, "default_minutes": 60, "sync_minutes": 60},
    "screen": {"ocr_langs": "por+eng"},
    "speech": {"speak": False},
    "voice": {
        "device": "",  # microfone (vazio = padrão do sistema)
        "beep": True,
        "barge_in": True,  # "Hey James" interrompe a fala
        "end_silence_ms": 1500,  # pausa que encerra a sua frase
        "max_command_s": 30,
        "stt": {"model": "small", "language": "pt", "compute_type": "int8", "cpu_threads": 0, "beam_size": 1,
                "chunk_length": 0},
        "tts": {"engine": "auto"},  # auto | piper | espeak
    },
    "logging": {"level": "INFO"},
}


def _merge(base: dict, over: dict) -> dict:
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


class Config:
    def __init__(self, data: dict | None = None):
        self.data = _merge(copy.deepcopy(DEFAULTS), data or {})

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        p = Path(path) if path else config_dir() / "config.toml"
        data: dict = {}
        if p.is_file():
            with p.open("rb") as f:
                data = tomllib.load(f)
        return cls(data)

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        cur = self.data
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = value


TEMPLATE = """# Configuração do James. Tudo é opcional: apague o '#' da linha para ativar.
# Onde este arquivo mora: Linux ~/.config/james/config.toml

# language = "auto"            # auto | pt | en

# [paths]
# workspace = "~/Documentos"   # onde criar pastas e arquivos

# [aliases]                    # apelidos de apps
# vscode = "visual studio code"

# [shell]
# safe = ["ls", "pwd", "date"] # nomes simples que rodam sem confirmação, só se resolverem para um executável de sistema
# trusted_dirs = ["/bin", "/usr/bin", "/sbin", "/usr/sbin"]  # onde ficam os executáveis confiáveis (Nix/Homebrew: ajuste)

# cwd = "~/Documentos"         # pasta onde os comandos rodam (vazio = a pasta atual do James)
# env_pass = ["MINHA_VAR"]     # variáveis extras repassadas aos comandos (o restante é filtrado)

# ---------------------------------------------------------------- segurança e privacidade
# [security]
# llm_confirm_from = 1         # ações do LLM com este risco ou maior pedem confirmação (1 a 3)
# confirm_ttl = 120            # segundos até uma confirmação pendente expirar
# grant_ttl = 0                # segundos em que uma autorização de risco <= 2 vale de novo (0 = nunca)
# blocked_skills = []          # ex.: ["run_shell"]
# confirm_level2 = "never"     # seus comandos que criam/alteram algo: never | once (1x por sessão) | always
# [privacy]
# history_days = 90            # retenção do histórico de execuções (0 = sem limite)
# reminders_days = 30          # lembretes concluídos (0 = sem limite)
# voice_commands_days = 30     # áudios de comandos não entendidos (0 = sem limite)
# input_history_lines = 1000   # frases guardadas para a seta para cima (0 = não guardar)

# ---------------------------------------------------------------- voz
# [voice]
# device = ""                  # nome do microfone (veja: james-voice devices)
# barge_in = true              # dizer "Hey James" durante a resposta interrompe a fala
# end_silence_ms = 1500        # quanto de pausa encerra a sua frase (aumente se ele cortar você)
# max_command_s = 30           # duração máxima de uma fala
# [voice.stt]
# model = "small"              # tiny | base | small  (base é ~3x mais rápido; meça com: james-voice bench-stt)
# language = "pt"              # pt | en | auto

# ---------------------------------------------------------------- cérebro (LLM)
# Local e privado: instale o Ollama e rode `ollama pull llama3.1`
# [llm]
# enabled = true
# backend = "ollama"           # único backend suportado; processamento local

# ---------------------------------------------------------------- perguntas e pesquisas
# [answer]
# mode = "auto"                # pesquisa explícita: auto responde com fonte | ask lista fontes | browser abre o navegador
# provider = "duckduckgo"     # duckduckgo (costuma bloquear robôs) | searxng (recomendado: instância própria; veja docs/RECURSOS.md)
# searxng_url = "http://127.0.0.1:8080"   # rode `james-setup searxng init` para criar e `james-setup searxng check` para testar

# ---------------------------------------------------------------- memória
# [memory]
# embedder = "hash"            # hash (local) | ollama (embeddings locais, entende melhor o sentido)

# ---------------------------------------------------------------- agenda
# [calendar]
# ics_urls = ["https://calendar.google.com/calendar/ical/.../basic.ics"]   # endereço secreto em formato iCal
# notify_minutes = 10

# ---------------------------------------------------------------- spotify (veja docs/RECURSOS.md)
# [spotify]
# client_id = "seu_client_id"

# ---------------------------------------------------------------- tela
# [screen]
# ocr_langs = "por+eng"
"""


def init_config(path: str | Path | None = None) -> tuple[Path, bool]:
    """Cria o config.toml com um modelo comentado, se ainda não existir. Devolve (caminho, criado?)."""
    p = Path(path) if path else config_dir() / "config.toml"
    if p.exists():
        return p, False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(TEMPLATE, encoding="utf-8")
    return p, True
