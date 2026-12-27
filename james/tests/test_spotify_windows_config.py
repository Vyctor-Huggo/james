import json
import sys
from pathlib import Path

import pytest

from james import paths
from james.config import Config, init_config
from james.spotify import SpotifyClient, SpotifyError, challenge_for, login, pkce_pair
from james.system import get_adapter
from james.system.base import AdapterError, AppEntry, score_app
from james.system.windows import WindowsAdapter, scan_start_menu
from james.voice.playback import wav_bytes


def run(j, text): return j.handle(text)


# ---------------------------------------------------------------- Spotify
def test_pkce_matches_rfc7636_vector():
    assert challenge_for("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    v, c = pkce_pair()
    assert 43 <= len(v) <= 128 and c == challenge_for(v) and "=" not in c


class FakeSpotify:
    """Servidor falso do Spotify: grava chamadas e responde por rota."""
    def __init__(self, devices=None, search=None, errors=None):
        self.calls, self.devices, self.errors = [], devices if devices is not None else [], errors or {}
        self.search = search if search is not None else {"artists": {"items": [{"name": "Linkin Park", "uri": "spotify:artist:L"},
                                                        {"name": "Linkin Park Tribute", "uri": "spotify:artist:T"}]},
                                 "tracks": {"items": [{"name": "Numb", "uri": "spotify:track:N", "artists": [{"name": "Linkin Park"}]}]},
                                 "playlists": {"items": [None, {"name": "Rock Hits", "uri": "spotify:playlist:R"}]}}
        self.token_calls = 0

    def __call__(self, method, url, headers, data):
        self.calls.append((method, url, headers, json.loads(data) if data and url.startswith("https://api") else data))
        if "accounts.spotify.com" in url:
            self.token_calls += 1
            return 200, {}, json.dumps({"access_token": f"tok{self.token_calls}", "expires_in": 3600}).encode()
        for key, (status, body) in self.errors.items():
            if key in url:
                return status, {}, json.dumps(body).encode()
        if "/me/player/devices" in url:
            return 200, {}, json.dumps({"devices": self.devices}).encode()
        if "/search" in url:
            return 200, {}, json.dumps(self.search).encode()
        return 204, {}, b""


def make_client(tmp_path, fake, now=1000.0, expires=5000.0):
    p = tmp_path / "tok.json"
    p.write_text(json.dumps({"client_id": "CID", "access_token": "old", "refresh_token": "ref", "expires_at": expires, "scope": ""}))
    return SpotifyClient(p, fake, clock=lambda: now, sleep=lambda s: None)


def test_play_artist_on_active_device(tmp_path):
    fake = FakeSpotify(devices=[{"id": "d1", "name": "PC", "is_active": True}])
    name = make_client(tmp_path, fake).play_best("linkin park")
    assert name == "Linkin Park"
    method, url, headers, body = fake.calls[-1]
    assert method == "PUT" and url.endswith("/me/player/play") and body == {"context_uri": "spotify:artist:L"}
    assert headers["Authorization"] == "Bearer old"
    search_url = next(c[1] for c in fake.calls if "/search" in c[1])
    assert "limit=5" in search_url and "type=artist%2Ctrack%2Cplaylist" in search_url


def test_play_track_when_preferred_and_inactive_device_gets_id(tmp_path):
    fake = FakeSpotify(devices=[{"id": "dev9", "name": "PC", "is_active": False}])
    client = make_client(tmp_path, fake)
    assert client.play_best("numb", prefer="track") == "Numb — Linkin Park"
    method, url, _, body = fake.calls[-1]
    assert "device_id=dev9" in url and body == {"uris": ["spotify:track:N"]}


def test_launches_app_and_waits_for_device(tmp_path):
    fake = FakeSpotify(devices=[])
    launched = []
    client = make_client(tmp_path, fake)

    def launch():
        launched.append(1)
        fake.devices = [{"id": "late", "name": "PC", "is_active": False}]
    assert client.play_best("linkin park", launch=launch)
    assert launched and "device_id=late" in fake.calls[-1][1]
    with pytest.raises(SpotifyError) as e:
        make_client(tmp_path, FakeSpotify(devices=[])).play_best("linkin park")
    assert e.value.code == "no_device"


def test_token_refresh_and_401_retry(tmp_path):
    fake = FakeSpotify(devices=[{"id": "d", "is_active": True}])
    client = make_client(tmp_path, fake, now=6000.0, expires=5000.0)  # expirado
    client.devices()
    assert fake.token_calls == 1 and fake.calls[-1][2]["Authorization"] == "Bearer tok1"
    assert json.loads(client.path.read_text())["access_token"] == "tok1"
    fake2 = FakeSpotify()
    statuses = iter([401, 200])
    real = fake2.__call__
    fake2.__call__ = None

    def flaky(method, url, headers, data):
        if "api.spotify.com" in url and next(statuses) == 401:
            return 401, {}, b"{}"
        return real(method, url, headers, data)
    c2 = make_client(tmp_path, flaky)
    c2.devices()  # 401 -> renova token -> repete


def test_premium_and_no_device_errors_are_friendly(tmp_path):
    fake = FakeSpotify(devices=[{"id": "d", "is_active": True}],
                       errors={"/me/player/play": (403, {"error": {"status": 403, "message": "x", "reason": "PREMIUM_REQUIRED"}})})
    with pytest.raises(SpotifyError) as e:
        make_client(tmp_path, fake).play_best("linkin park")
    assert e.value.code == "premium" and "Premium" in str(e.value)


def test_search_picks_playlist_when_no_artist_or_track(tmp_path):
    fake = FakeSpotify(search={"artists": {"items": []}, "tracks": {"items": []}, "playlists": {"items": [None, {"name": "Foco", "uri": "spotify:playlist:F"}]}})
    assert make_client(tmp_path, fake).find_best("música para focar")["uri"] == "spotify:playlist:F"
    assert make_client(tmp_path, FakeSpotify(search={})).find_best("nada") is None


def test_play_music_skill_uses_api_and_falls_back(james, adapter, tmp_path):
    fake = FakeSpotify(devices=[{"id": "d", "is_active": True}])
    james.ctx.spotify = make_client(tmp_path, fake)
    res = run(james, "quero ouvir Linkin Park")[0]
    assert res.ok and "Tocando Linkin Park" in res.message and adapter.opened == []
    assert run(james, "toque living on a prayer no youtube")[0].ok and "youtube.com" in adapter.opened[-1]  # site explícito vence a API
    fake.errors["/me/player/play"] = (403, {"error": {"reason": "PREMIUM_REQUIRED", "message": "x"}})
    res = run(james, "quero ouvir Linkin Park")[0]
    assert "spotify:search:Linkin%20Park" in adapter.opened[-1] and "Premium" in res.message


def test_media_control_falls_back_to_spotify_api(james, tmp_path):
    fake = FakeSpotify()
    james.ctx.spotify = make_client(tmp_path, fake)
    james.ctx.adapter.media = lambda action: (_ for _ in ()).throw(AdapterError("sem playerctl"))
    assert run(james, "pausa")[0].ok and fake.calls[-1][1].endswith("/me/player/pause")
    james.ctx.spotify = None
    with pytest.raises(AdapterError):
        james.ctx.adapter.media("pause")


def test_login_flow_with_loopback_callback(tmp_path, monkeypatch):
    """Simula o navegador: o 'open_url' chama o redirect com code+state, como o Spotify faria."""
    import threading
    import urllib.request
    from urllib.parse import parse_qs, urlparse

    fake = FakeSpotify()
    fake.__class__.__call__ = FakeSpotify.__call__

    def token_http(method, url, headers, data):
        assert "code_verifier=" in data.decode() and "grant_type=authorization_code" in data.decode()
        return 200, {}, json.dumps({"access_token": "A", "refresh_token": "R", "expires_in": 3600, "scope": "s"}).encode()

    def fake_browser(url):
        q = parse_qs(urlparse(url).query)
        assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == ["http://127.0.0.1:18765/callback"]
        threading.Timer(0.2, lambda: urllib.request.urlopen(f"http://127.0.0.1:18765/callback?code=XYZ&state={q['state'][0]}").read()).start()

    data = login("CID", 18765, timeout=10, http=token_http, open_url=fake_browser, log=lambda *_: None, path=tmp_path / "t.json")
    assert data["access_token"] == "A" and json.loads((tmp_path / "t.json").read_text())["refresh_token"] == "R"
    assert oct((tmp_path / "t.json").stat().st_mode & 0o777) == "0o600"


def test_login_rejects_wrong_state(tmp_path):
    import threading
    import urllib.request

    def browser(url):
        threading.Timer(0.2, lambda: urllib.request.urlopen("http://127.0.0.1:18766/callback?code=X&state=errado").read()).start()

    with pytest.raises(SpotifyError, match="state"):
        login("CID", 18766, timeout=10, http=lambda *a: (200, {}, b"{}"), open_url=browser, log=lambda *_: None, path=tmp_path / "t.json")


# ---------------------------------------------------------------- Windows
def test_windows_start_menu_scan_and_matching(tmp_path):
    prog = tmp_path / "Programs"
    (prog / "Microsoft Office").mkdir(parents=True)
    for name in ("Spotify.lnk", "Microsoft Office/Word.lnk", "Uninstall Spotify.lnk", "Leia-me.lnk", "README.lnk"):
        (prog / name).write_text("x")
    apps = scan_start_menu([prog, tmp_path / "nao_existe"])
    names = sorted(a.name for a in apps)
    assert names == ["Spotify", "Word"]  # sem desinstaladores nem readmes
    word = next(a for a in apps if a.name == "Word")
    assert score_app("word", word) == 100 and word.path.endswith("Word.lnk")


def test_windows_adapter_is_importable_on_linux_and_guards_calls():
    w = WindowsAdapter()
    assert w.name == "windows" and w.user_dir("DESKTOP").exists()
    if sys.platform != "win32":
        with pytest.raises(AdapterError):
            w.open_target("https://example.com")
        with pytest.raises(AdapterError):
            w.launch_app(AppEntry("a.lnk", "A", "a", "a.lnk"))
        assert w.stats()["cpu_count"] >= 1


def test_get_adapter_selects_windows_and_paths_follow(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    assert isinstance(get_adapter(), WindowsAdapter)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert paths.config_dir() == tmp_path / "Roaming" / "james" and paths.data_dir() == tmp_path / "Local" / "james"


def test_wav_bytes_is_valid_wav():
    import io, wave
    with wave.open(io.BytesIO(wav_bytes(b"\x00\x01" * 100, 22050))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 22050, 100)


# ---------------------------------------------------------------- config
def test_init_config_creates_valid_commented_template(tmp_path):
    path, created = init_config(tmp_path / "james" / "config.toml")
    assert created and path.exists()
    assert init_config(path) == (path, False)  # não sobrescreve o que você já editou
    import tomllib
    assert tomllib.loads(path.read_text(encoding="utf-8")) == {}  # tudo comentado: nada muda até você ativar
    text = path.read_text(encoding="utf-8")
    for needle in ("[llm]", "[spotify]", "[calendar]", "[answer]", "bench-stt"):
        assert needle in text
    import re
    active = "\n".join(l[2:] for l in text.splitlines() if re.match(r"^# (\[[\w.]+\]|\w+ = .*)$", l))
    cfg = tomllib.loads(active)  # ativar todos os exemplos do modelo continua sendo TOML válido
    assert cfg["llm"]["backend"] == "ollama" and "gemini" not in cfg


def test_config_defaults_for_new_features():
    c = Config()
    assert c.get("answer.mode") == "auto" and c.get("memory.embedder") == "hash" and c.get("calendar.notify_minutes") == 10
    assert c.get("spotify.redirect_port") == 8888 and c.get("llm.enabled") is False


def test_cli_init_config_flag(tmp_path, capsys):
    from james.cli import main
    assert main(["--init-config", "--config", str(tmp_path / "c.toml")]) == 0
    assert (tmp_path / "c.toml").exists() and "Criei" in capsys.readouterr().out
