"""Instância SearXNG privada para o James: gera os arquivos do Docker e verifica se a API JSON responde.

Fatos usados (conferidos na documentação e em guias de uso em dez/2026): a API JSON vem DESLIGADA e devolve 403 até que
`json` esteja em `search.formats`; numa instância de uso pessoal o limitador de requisições deve ficar desligado
(`server.limiter: false`) e a porta presa ao loopback; o `secret_key` deve ser aleatório.
"""
from __future__ import annotations

import secrets
from pathlib import Path

from .paths import data_dir
from .web.fetch import http_get
from .web.sources import SearchUnavailable, is_local_url, searxng

DEFAULT_PORT = 8080


def default_dir() -> Path:
    return data_dir() / "searxng"


def render_settings(secret_key: str) -> str:
    return f'''# Gerado por `james-setup searxng init`. Instância PRIVADA do SearXNG para o James.
use_default_settings: true
general:
  instance_name: "James (privado)"
server:
  secret_key: "{secret_key}"
  limiter: false          # uso pessoal, um único cliente (ligue de novo se expuser a instância na internet)
  public_instance: false
  image_proxy: false
search:
  formats:
    - html
    - json                # a API JSON que o James usa; sem isto o SearXNG responde 403
'''


def render_compose(port: int) -> str:
    return f'''# Gerado por `james-setup searxng init`. Sobe um SearXNG acessível SÓ neste computador (127.0.0.1).
services:
  searxng:
    image: searxng/searxng:latest
    container_name: james-searxng
    restart: unless-stopped
    ports:
      - "127.0.0.1:{port}:8080"
    volumes:
      - ./config:/etc/searxng:rw
    environment:
      - SEARXNG_BASE_URL=http://127.0.0.1:{port}/
'''


def init_dir(directory: Path, port: int = DEFAULT_PORT, force: bool = False) -> dict:
    """Cria compose + settings. Não sobrescreve o que já existe (preserva a chave e suas edições), salvo com force."""
    if not 1024 <= int(port) <= 65535:
        raise ValueError("porta inválida (use um valor entre 1024 e 65535)")
    config_dir = directory / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    result = {"dir": directory, "created": [], "kept": [], "url": f"http://127.0.0.1:{int(port)}"}
    files = {
        directory / "docker-compose.yml": render_compose(int(port)),
        config_dir / "settings.yml": render_settings(secrets.token_hex(32)),
    }
    for path, content in files.items():
        if path.exists() and not force:
            result["kept"].append(path)
            continue
        # Permissão padrão (644) de propósito: o contêiner roda com outro usuário e precisa LER o settings.yml. O secret_key só
        # assina sessões de uma instância presa ao loopback; não é uma credencial de conta.
        path.write_text(content, encoding="utf-8")
        result["created"].append(path)
    return result


def check(url: str, http=http_get) -> tuple[bool, list[str]]:
    """Consulta a instância pela API JSON e diz, em português, o que está certo ou o que corrigir."""
    notes: list[str] = []
    if not is_local_url(url):
        notes.append(f"⚠ {url} não é deste computador: quem administra esse servidor vê tudo o que você pesquisa.")
    try:
        found = searxng("test", url, n=10, lang="pt", http=http)
    except SearchUnavailable as e:
        return False, notes + [f"✗ {e}"]
    except OSError as e:
        return False, notes + [f"✗ Não consegui conectar em {url}: {e}",
                               "  O contêiner está rodando? Na pasta gerada: docker compose up -d (ou sudo docker compose up -d)."]
    if not found:
        return False, notes + ["✗ O SearXNG respondeu em JSON, mas sem resultados para 'test': os mecanismos de busca podem estar "
                               "iniciando ou bloqueados. Espere um minuto e rode o teste de novo."]
    return True, notes + [f"✓ SearXNG respondeu com {len(found)} resultados (1º: {found[0].name}: {found[0].title[:60]})."]
