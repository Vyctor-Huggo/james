"""Implementação Linux (X11 e Wayland)."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Sequence

from .base import AdapterError, AppEntry, SystemAdapter

_DEVNULL = subprocess.DEVNULL


def parse_desktop(path: Path, app_id: str) -> AppEntry | None:
    """Lê um arquivo .desktop (padrão freedesktop) e devolve o app, ou None se não for lançável."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    in_entry = False
    fields: dict[str, str] = {}
    aliases: list[str] = []
    keywords: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if key.startswith(("Name[", "GenericName[")):
            aliases.append(value)
        elif key.startswith("Keywords"):
            keywords += [k for k in value.split(";") if k]
        else:
            fields.setdefault(key, value)
    if fields.get("Type") != "Application" or not fields.get("Exec") or not fields.get("Name"):
        return None
    if fields.get("NoDisplay", "").lower() == "true" or fields.get("Hidden", "").lower() == "true":
        return None
    if fields.get("GenericName"):
        aliases.append(fields["GenericName"])
    return AppEntry(
        id=app_id,
        name=fields["Name"],
        exec=fields["Exec"],
        path=str(path),
        aliases=tuple(aliases),
        keywords=tuple(keywords),
        mimetypes=tuple(m for m in fields.get("MimeType", "").split(";") if m),
        terminal=fields.get("Terminal", "").lower() == "true",
    )


def build_argv(exec_line: str, args: Sequence[str] = ()) -> list[str]:
    """Converte a linha Exec= de um .desktop em argv (trata %f, %U, %% etc.)."""
    argv: list[str] = []
    used = False
    for token in shlex.split(exec_line):
        if token in ("%f", "%F", "%u", "%U"):
            argv.extend(args)
            used = True
            continue
        cleaned = ""
        i = 0
        while i < len(token):
            if token[i] == "%" and i + 1 < len(token):
                if token[i + 1] == "%":
                    cleaned += "%"
                i += 2
            else:
                cleaned += token[i]
                i += 1
        if cleaned:
            argv.append(cleaned)
    if args and not used:
        argv.extend(args)
    return argv


class LinuxAdapter(SystemAdapter):
    name = "linux"

    def __init__(self) -> None:
        self._apps: list[AppEntry] | None = None

    # ---- aplicativos ----
    def _app_dirs(self) -> list[Path]:
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        dirs = [data_home / "applications"]
        for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
            dirs.append(Path(d) / "applications")
        dirs += [
            Path("/var/lib/flatpak/exports/share/applications"),
            Path.home() / ".local/share/flatpak/exports/share/applications",
            Path("/var/lib/snapd/desktop/applications"),
        ]
        return dirs

    def list_apps(self) -> list[AppEntry]:
        if self._apps is None:
            found: dict[str, AppEntry] = {}
            for d in self._app_dirs():
                if not d.is_dir():
                    continue
                for f in d.rglob("*.desktop"):
                    if f.name in found:  # o primeiro diretório vence (usuário > sistema)
                        continue
                    entry = parse_desktop(f, f.name)
                    if entry:
                        found[f.name] = entry
            self._apps = list(found.values())
        return self._apps

    def launch_app(self, app: AppEntry, args: Sequence[str] = ()) -> None:
        argv = build_argv(app.exec, args)
        if app.terminal:
            term = shutil.which("x-terminal-emulator") or shutil.which("gnome-terminal") or shutil.which("xterm")
            if not term:
                raise AdapterError("Preciso de um emulador de terminal para abrir este app.")
            argv = [term, "-e", *argv]
        try:
            subprocess.Popen(argv, stdin=_DEVNULL, stdout=_DEVNULL, stderr=_DEVNULL,
                             start_new_session=True, cwd=str(Path.home()))
        except OSError as e:
            raise AdapterError(f"Não consegui iniciar {app.name}: {e}") from e

    def default_browser(self) -> AppEntry | None:
        try:
            out = subprocess.run(["xdg-settings", "get", "default-web-browser"],
                                 capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        return next((a for a in self.list_apps() if a.id == out), None)

    def open_target(self, target: str) -> None:
        opener = shutil.which("xdg-open")
        if not opener:
            raise AdapterError("xdg-open não encontrado (instale xdg-utils).")
        subprocess.Popen([opener, target], stdin=_DEVNULL, stdout=_DEVNULL, stderr=_DEVNULL,
                         start_new_session=True)

    def user_dir(self, kind: str) -> Path:
        try:
            out = subprocess.run(["xdg-user-dir", kind], capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            out = ""
        p = Path(out) if out else Path.home()
        return p if p.exists() else Path.home()

    # ---- área de transferência ----
    @staticmethod
    def _wayland() -> bool:
        return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))

    @staticmethod
    def _read_first(cmds: list[list[str]], hint: str) -> str:
        for argv in cmds:
            if shutil.which(argv[0]):
                try:
                    proc = subprocess.run(argv, capture_output=True, text=True, timeout=3)
                except subprocess.SubprocessError:
                    return ""
                return proc.stdout if proc.returncode == 0 else ""
        raise AdapterError(f"Preciso de {hint} para acessar a área de transferência.")

    def clipboard_get(self) -> str:
        if self._wayland():
            return self._read_first([["wl-paste", "--no-newline"]], "wl-clipboard")
        return self._read_first([["xclip", "-selection", "clipboard", "-o"],
                                 ["xsel", "--clipboard", "--output"]], "xclip ou xsel")

    def selection_get(self) -> str:
        if self._wayland():
            return self._read_first([["wl-paste", "--primary", "--no-newline"]], "wl-clipboard")
        return self._read_first([["xclip", "-selection", "primary", "-o"],
                                 ["xsel", "--primary", "--output"]], "xclip ou xsel")

    def clipboard_set(self, text: str) -> None:
        if self._wayland():
            candidates = [["wl-copy"]]
            hint = "wl-clipboard"
        else:
            candidates = [["xclip", "-selection", "clipboard", "-i"], ["xsel", "--clipboard", "--input"]]
            hint = "xclip ou xsel"
        for argv in candidates:
            if shutil.which(argv[0]):
                subprocess.run(argv, input=text.encode(), stdout=_DEVNULL, stderr=_DEVNULL, timeout=3)
                return
        raise AdapterError(f"Preciso de {hint} para acessar a área de transferência.")

    # ---- tela ----
    def screenshot(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tools = [["gnome-screenshot", "-f", str(path)], ["spectacle", "-b", "-n", "-o", str(path)],
                 ["grim", str(path)], ["maim", str(path)], ["scrot", "-o", str(path)],
                 ["import", "-window", "root", str(path)]]
        for argv in tools:
            if shutil.which(argv[0]):
                subprocess.run(argv, stdout=_DEVNULL, stderr=_DEVNULL, timeout=15)
                if path.exists() and path.stat().st_size > 0:
                    return path
        raise AdapterError("Não consegui capturar a tela. Instale um destes: gnome-screenshot, spectacle, grim, maim ou scrot.")

    # ---- diversos ----
    def notify(self, title: str, body: str = "") -> None:
        if shutil.which("notify-send"):
            subprocess.Popen(["notify-send", title, body], stdout=_DEVNULL, stderr=_DEVNULL)

    def media(self, action: str) -> None:
        cmd = {"play": "play", "pause": "pause", "toggle": "play-pause",
               "next": "next", "previous": "previous"}.get(action)
        if cmd is None:
            raise AdapterError(f"Ação de mídia desconhecida: {action}")
        if not shutil.which("playerctl"):
            raise AdapterError("Preciso do playerctl (ex.: sudo apt install playerctl).")
        proc = subprocess.run(["playerctl", cmd], capture_output=True, text=True, timeout=3)
        if proc.returncode != 0:
            raise AdapterError("Nenhum player de mídia ativo.")

    @staticmethod
    def _cpu_times() -> tuple[int, int] | None:
        try:
            parts = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
            vals = [int(x) for x in parts]
            return vals[3] + (vals[4] if len(vals) > 4 else 0), sum(vals)
        except (OSError, ValueError, IndexError):
            return None

    def stats(self) -> dict:
        out: dict = {"cpu_count": os.cpu_count()}
        a = self._cpu_times()
        if a:
            time.sleep(0.2)
            b = self._cpu_times()
            if b and b[1] > a[1]:
                out["cpu_percent"] = round(100 * (1 - (b[0] - a[0]) / (b[1] - a[1])), 1)
        try:
            out["load"] = tuple(float(x) for x in Path("/proc/loadavg").read_text().split()[:3])
        except (OSError, ValueError):
            pass
        try:
            mem = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                key, _, val = line.partition(":")
                mem[key] = int(val.split()[0]) * 1024
            out["mem_total"] = mem["MemTotal"]
            out["mem_available"] = mem.get("MemAvailable", mem.get("MemFree", 0))
        except (OSError, ValueError, KeyError, IndexError):
            pass
        try:
            du = shutil.disk_usage(Path.home())
            out["disk_total"], out["disk_free"] = du.total, du.free
        except OSError:
            pass
        for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
            try:
                out["battery"] = {
                    "percent": int((bat / "capacity").read_text().strip()),
                    "status": (bat / "status").read_text().strip(),
                }
                break
            except (OSError, ValueError):
                continue
        return out
