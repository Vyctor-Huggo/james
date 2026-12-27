from pathlib import Path

import pytest

from james.bootstrap import build_assistant
from james.config import Config
from james.system.base import AppEntry, SystemAdapter


class FakeAdapter(SystemAdapter):
    """Adaptador falso: grava o que foi pedido, sem tocar no sistema."""

    name = "fake"

    def __init__(self, home: Path):
        self.home = home
        self.launched: list[tuple[str, list[str]]] = []
        self.opened: list[str] = []
        self.clipboard = ""
        self.selection = ""
        self.media_calls: list[str] = []
        self.notifications: list[tuple] = []
        self.screenshots = 0
        self.screen_text = "Erro: arquivo config.yaml não encontrado na linha 42"
        self.apps = [
            AppEntry("firefox.desktop", "Firefox Web Browser", "firefox %u", mimetypes=("text/html",)),
            AppEntry("spotify.desktop", "Spotify", "spotify %U"),
            AppEntry("writer.desktop", "LibreOffice Writer", "soffice --writer %U", mimetypes=("text/plain",)),
            AppEntry("calc.desktop", "LibreOffice Calc", "soffice --calc %U"),
            AppEntry("org.gnome.Calculator.desktop", "Calculator", "gnome-calculator", aliases=("Calculadora",)),
        ]

    def list_apps(self): return self.apps
    def launch_app(self, app, args=()): self.launched.append((app.name, list(args)))
    def default_browser(self): return self.apps[0]
    def open_target(self, target): self.opened.append(target)
    def user_dir(self, kind): return self.home
    def clipboard_get(self): return self.clipboard
    def clipboard_set(self, text): self.clipboard = text
    def selection_get(self): return self.selection
    def notify(self, title, body=""): self.notifications.append((title, body))
    def screenshot(self, path):
        path.write_bytes(b"\x89PNG fake")
        self.screenshots += 1
        return path
    def ocr(self, path, langs="por+eng"): return self.screen_text
    def media(self, action): self.media_calls.append(action)
    def stats(self):
        return {"cpu_percent": 12.5, "cpu_count": 8, "mem_total": 16 * 1024**3, "mem_available": 6 * 1024**3,
                "disk_total": 500 * 1024**3, "disk_free": 200 * 1024**3}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def adapter(home):
    return FakeAdapter(home)


@pytest.fixture
def james(adapter, home):
    cfg = Config({"language": "auto", "paths": {"workspace": str(home / "ws")}})
    return build_assistant(cfg, db_path=":memory:", adapter=adapter, user_skills=False)
