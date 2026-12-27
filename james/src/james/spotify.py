"""Spotify Web API com login PKCE (sem segredo no computador). Tocar/pausar exige conta Premium.

Regras vigentes (pesquisadas em dez/2026): o app é criado em developer.spotify.com/dashboard; o redirect precisa ser
http://127.0.0.1:PORTA/callback (nunca 'localhost'); o dono do app precisa de Premium; a busca devolve no máximo 10 itens;
o endpoint de 'top tracks do artista' foi removido, então tocamos o artista pelo contexto (faixas populares).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

from .nlu.text import fold
from .paths import data_dir

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "user-modify-playback-state user-read-playback-state user-read-currently-playing"


class SpotifyError(RuntimeError):
    def __init__(self, message: str, code: str = "", status: int = 0):
        super().__init__(message)
        self.code, self.status = code, status


def challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)  # 86 caracteres (o padrão exige de 43 a 128)
    return verifier, challenge_for(verifier)


def token_path() -> Path:
    return data_dir() / "spotify_token.json"


def default_http(method: str, url: str, headers: dict, data: bytes | None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _save_token(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _token_request(form: dict, http) -> dict:
    status, _, raw = http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, urlencode(form).encode())
    body = json.loads(raw or b"{}")
    if status != 200:
        raise SpotifyError(f"Spotify recusou o login: {body.get('error_description') or body.get('error') or status}", status=status)
    return body


def login(client_id: str, port: int = 8888, timeout: int = 180, http=default_http, open_url: Callable[[str], object] = webbrowser.open,
          log: Callable[[str], None] = print, path: Path | None = None) -> dict:
    """Fluxo Authorization Code + PKCE: abre o navegador, recebe o código em 127.0.0.1 e troca por tokens."""
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(16)
    redirect = f"http://127.0.0.1:{port}/callback"
    got: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>Pronto! Pode fechar esta aba e voltar ao terminal.</h2>".encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 1
    url = AUTH_URL + "?" + urlencode({"response_type": "code", "client_id": client_id, "scope": SCOPES, "redirect_uri": redirect,
                                      "state": state, "code_challenge_method": "S256", "code_challenge": challenge})
    log(f"Abrindo o navegador para autorizar. Se não abrir, acesse:\n{url}")
    open_url(url)
    deadline = time.time() + timeout
    while not got and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if not got:
        raise SpotifyError("Tempo esgotado esperando a autorização.")
    if got.get("error"):
        raise SpotifyError(f"Autorização negada: {got['error']}")
    if got.get("state") != state:
        raise SpotifyError("Resposta de autorização inválida (state diferente).")
    body = _token_request({"grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect,
                           "client_id": client_id, "code_verifier": verifier}, http)
    data = {"client_id": client_id, "access_token": body["access_token"], "refresh_token": body["refresh_token"],
            "expires_at": time.time() + body["expires_in"] - 30, "scope": body.get("scope", "")}
    _save_token(path or token_path(), data)
    return data


class SpotifyClient:
    def __init__(self, path: Path | None = None, http=default_http, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep):
        self.path, self._http, self._clock, self._sleep = path or token_path(), http, clock, sleep

    @classmethod
    def from_config(cls, cfg) -> "SpotifyClient | None":
        client = cls()
        return client if client.path.exists() else None

    def _load(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _token(self, force: bool = False) -> str:
        data = self._load()
        if force or self._clock() >= data["expires_at"]:
            body = _token_request({"grant_type": "refresh_token", "refresh_token": data["refresh_token"],
                                   "client_id": data["client_id"]}, self._http)
            data.update(access_token=body["access_token"], expires_at=self._clock() + body["expires_in"] - 30)
            if body.get("refresh_token"):
                data["refresh_token"] = body["refresh_token"]
            _save_token(self.path, data)
        return data["access_token"]

    def api(self, method: str, path: str, params: dict | None = None, body: dict | None = None, _retry: bool = True):
        url = API + path + (("?" + urlencode(params)) if params else "")
        headers = {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"}
        status, hdrs, raw = self._http(method, url, headers, json.dumps(body).encode() if body is not None else None)
        if status == 401 and _retry:
            self._token(force=True)
            return self.api(method, path, params, body, _retry=False)
        if status == 429:
            raise SpotifyError("Muitas requisições ao Spotify; tente de novo em instantes.", "rate_limit", status)
        if status >= 400:
            err = (json.loads(raw or b"{}").get("error") or {}) if raw else {}
            reason = err.get("reason", "") if isinstance(err, dict) else ""
            msg = err.get("message", "") if isinstance(err, dict) else str(err)
            if reason == "PREMIUM_REQUIRED":
                raise SpotifyError("Controlar o player pelo Spotify exige conta Premium.", "premium", status)
            if reason == "NO_ACTIVE_DEVICE":
                raise SpotifyError("Nenhum dispositivo Spotify ativo.", "no_device", status)
            raise SpotifyError(f"Spotify {status}: {msg or reason or 'erro'}", reason.lower(), status)
        return json.loads(raw) if raw else None

    # ---- consultas e player ----
    def devices(self) -> list[dict]:
        return (self.api("GET", "/me/player/devices") or {}).get("devices", [])

    def search(self, query: str, types: str = "artist,track,playlist", limit: int = 5) -> dict:
        return self.api("GET", "/search", {"q": query, "type": types, "limit": min(limit, 10)}) or {}

    def play(self, context_uri: str | None = None, uris: list[str] | None = None, device_id: str | None = None) -> None:
        body = {"context_uri": context_uri} if context_uri else {"uris": uris} if uris else None
        self.api("PUT", "/me/player/play", {"device_id": device_id} if device_id else None, body)

    def pause(self) -> None:
        self.api("PUT", "/me/player/pause")

    def resume(self) -> None:
        self.api("PUT", "/me/player/play")

    def next(self) -> None:
        self.api("POST", "/me/player/next")

    def previous(self) -> None:
        self.api("POST", "/me/player/previous")

    def find_best(self, query: str, prefer: str | None = None) -> dict | None:
        q = fold(query).strip()
        res = self.search(query)
        artists = [a for a in (res.get("artists") or {}).get("items", []) if a]
        tracks = [t for t in (res.get("tracks") or {}).get("items", []) if t]
        lists = [p for p in (res.get("playlists") or {}).get("items", []) if p]
        best_artist = max(artists, key=lambda a: SequenceMatcher(None, q, fold(a["name"])).ratio(), default=None)
        artist_ok = best_artist is not None and SequenceMatcher(None, q, fold(best_artist["name"])).ratio() >= 0.6
        if prefer != "track" and artist_ok:
            return {"kind": "artist", "name": best_artist["name"], "uri": best_artist["uri"]}
        if tracks:
            t = tracks[0]
            who = ", ".join(a["name"] for a in t.get("artists", [])[:2])
            return {"kind": "track", "name": f"{t['name']} — {who}" if who else t["name"], "uri": t["uri"]}
        if lists:
            return {"kind": "playlist", "name": lists[0]["name"], "uri": lists[0]["uri"]}
        return None

    def ensure_device(self, launch: Callable[[], None] | None = None, wait_s: int = 12) -> str | None:
        """Devolve o device_id a usar (ou None se já há um ativo). Abre o app do Spotify se preciso."""
        devs = [d for d in self.devices() if not d.get("is_restricted")]
        if any(d.get("is_active") for d in devs):
            return None
        if devs:
            return devs[0]["id"]
        if launch is not None:
            launch()
            for _ in range(wait_s):
                self._sleep(1)
                devs = [d for d in self.devices() if not d.get("is_restricted")]
                if devs:
                    return next((d["id"] for d in devs if d.get("is_active")), devs[0]["id"])
        raise SpotifyError("Abra o aplicativo do Spotify e tente de novo (não achei dispositivo).", "no_device")

    def play_best(self, query: str, prefer: str | None = None, launch: Callable[[], None] | None = None) -> str:
        found = self.find_best(query, prefer)
        if not found:
            raise SpotifyError(f"Não achei '{query}' no Spotify.", "not_found")
        device = self.ensure_device(launch)
        if found["kind"] == "track":
            self.play(uris=[found["uri"]], device_id=device)
        else:
            self.play(context_uri=found["uri"], device_id=device)
        return found["name"]
