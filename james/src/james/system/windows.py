"""WindowsAdapter: o 'tradutor' entre o James e o Windows. Implementa a mesma interface do LinuxAdapter.

AVISO: escrito com as APIs documentadas do Windows (PowerShell, ctypes, os.startfile), mas ainda NÃO testado em
um Windows real. Se algo falhar, a mensagem de erro diz qual função; mande para ajuste.
Este módulo importa normalmente no Linux (as chamadas do Windows só acontecem dentro dos métodos).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence

from .base import AdapterError, AppEntry, SystemAdapter

_SKIP = ("uninstall", "desinstal", "readme", "leia-me", "leiame", "license", "licen", "help", "ajuda", "documentation",
         "release notes", "manual do")
_KNOWN = {"DESKTOP": "Desktop", "DOCUMENTS": "Documents", "DOWNLOAD": "Downloads", "MUSIC": "Music", "PICTURES": "Pictures"}
_VK = {"play": 0xB3, "pause": 0xB3, "toggle": 0xB3, "next": 0xB0, "previous": 0xB1}  # teclas de mídia virtuais


def scan_start_menu(dirs: list[Path]) -> list[AppEntry]:
    found: dict[str, AppEntry] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for lnk in d.rglob("*.lnk"):
            name = lnk.stem
            if any(w in name.lower() for w in _SKIP) or name in found:
                continue
            found[name] = AppEntry(id=f"{name}.lnk", name=name, exec=str(lnk), path=str(lnk))
    return list(found.values())


def _ps(script: str, timeout: int = 15, stdin: str | None = None) -> str:
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], input=stdin,
                             capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        raise AdapterError(f"PowerShell falhou: {e}") from e
    return res.stdout


class WindowsAdapter(SystemAdapter):
    name = "windows"

    def __init__(self) -> None:
        self._apps: list[AppEntry] | None = None

    def _require_windows(self) -> None:
        if sys.platform != "win32":
            raise AdapterError("WindowsAdapter só funciona no Windows.")

    # ---- aplicativos ----
    def list_apps(self) -> list[AppEntry]:
        if self._apps is None:
            self._apps = scan_start_menu([
                Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
                Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"])
        return self._apps

    def _resolve_lnk(self, path: str) -> str:
        out = _ps(f"(New-Object -ComObject WScript.Shell).CreateShortcut('{path}').TargetPath").strip()
        if not out:
            raise AdapterError(f"Não consegui resolver o atalho {path}")
        return out

    def launch_app(self, app: AppEntry, args: Sequence[str] = ()) -> None:
        self._require_windows()
        try:
            if args:  # atalho não aceita argumentos pelo startfile: resolve o alvo real
                subprocess.Popen([self._resolve_lnk(app.path), *args], close_fds=True)
            else:
                os.startfile(app.path)  # type: ignore[attr-defined]
        except OSError as e:
            raise AdapterError(f"Não consegui iniciar {app.name}: {e}") from e

    def open_target(self, target: str) -> None:
        self._require_windows()
        os.startfile(target)  # type: ignore[attr-defined]  # arquivos, pastas, URLs e 'spotify:...'

    def user_dir(self, kind: str) -> Path:
        p = Path(os.environ.get("USERPROFILE", str(Path.home()))) / _KNOWN.get(kind, "Documents")
        return p if p.exists() else Path.home()

    # ---- área de transferência ----
    def clipboard_get(self) -> str:
        return _ps("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw").rstrip("\r\n")

    def clipboard_set(self, text: str) -> None:
        _ps("[Console]::InputEncoding=[Text.Encoding]::UTF8; $t=[Console]::In.ReadToEnd(); Set-Clipboard -Value $t", stdin=text)

    def selection_get(self) -> str:
        """O Windows não tem seleção 'PRIMARY': simulamos Ctrl+C e lemos a área de transferência."""
        before = self.clipboard_get()
        _ps("Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('^c')")
        time.sleep(0.2)
        after = self.clipboard_get()
        return after if after != before else ""

    # ---- tela, avisos, mídia, estatísticas ----
    def screenshot(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        _ps("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
            "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen;"
            "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
            "$g=[System.Drawing.Graphics]::FromImage($bmp);$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
            f"$bmp.Save('{path}',[System.Drawing.Imaging.ImageFormat]::Png)", timeout=30)
        if not path.exists():
            raise AdapterError("Não consegui capturar a tela.")
        return path

    def notify(self, title: str, body: str = "") -> None:
        t, b = title.replace("'", "''"), body.replace("'", "''")
        subprocess.Popen(["powershell", "-NoProfile", "-Command",
                          "Add-Type -AssemblyName System.Windows.Forms;$n=New-Object System.Windows.Forms.NotifyIcon;"
                          "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
                          f"$n.ShowBalloonTip(8000,'{t}','{b}',[System.Windows.Forms.ToolTipIcon]::Info);Start-Sleep 9;$n.Dispose()"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def media(self, action: str) -> None:
        self._require_windows()
        import ctypes

        vk = _VK.get(action)
        if vk is None:
            raise AdapterError(f"Ação de mídia desconhecida: {action}")
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)  # soltar a tecla

    def stats(self) -> dict:
        out: dict = {"cpu_count": os.cpu_count()}
        if sys.platform != "win32":
            return out
        import ctypes
        from ctypes import wintypes

        class MemStatus(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        class PowerStatus(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                        ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        ms = MemStatus()
        ms.dwLength = ctypes.sizeof(MemStatus)
        if k32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            out["mem_total"], out["mem_available"] = ms.ullTotalPhys, ms.ullAvailPhys
        import shutil
        du = shutil.disk_usage(Path.home())
        out["disk_total"], out["disk_free"] = du.total, du.free
        ps = PowerStatus()
        if k32.GetSystemPowerStatus(ctypes.byref(ps)) and ps.BatteryLifePercent <= 100 and ps.BatteryFlag != 128:
            out["battery"] = {"percent": int(ps.BatteryLifePercent), "status": "Charging" if ps.ACLineStatus == 1 else "Discharging"}
        return out
