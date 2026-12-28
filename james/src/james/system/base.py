"""Interface que isola tudo que depende do sistema operacional.
"""
from __future__ import annotations

import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Sequence

from ..nlu.text import fold


class AdapterError(RuntimeError):
    """Erro com mensagem amigável (ex.: 'instale o xclip')."""


@dataclass(frozen=True)
class AppEntry:
    id: str
    name: str
    exec: str
    path: str = ""
    aliases: tuple[str, ...] = ()  # nomes localizados e genéricos ("Calculadora")
    keywords: tuple[str, ...] = ()
    mimetypes: tuple[str, ...] = ()
    terminal: bool = False


def score_app(query: str, app: AppEntry) -> int:
    """Pontua 0-100 o quanto `query` (já normalizada) se parece com o app."""
    q = query.strip()
    if not q:
        return 0
    qc = q.replace(" ", "")
    name = fold(app.name)
    ncomp = name.replace(" ", "")
    aliases = [fold(a) for a in app.aliases]
    app_id = fold(app.id).removesuffix(".desktop")
    id_tail = app_id.split(".")[-1]
    if name == q or ncomp == qc:
        return 100
    if q in aliases:
        return 95
    if id_tail == q or app_id == q:
        return 90
    if name.startswith(q) or ncomp.startswith(qc) or q in name.split():
        return 85
    if any(a.startswith(q) for a in aliases):
        return 80
    if q in name:
        return 70
    if any(q in fold(k) for k in app.keywords) or any(q in a for a in aliases):
        return 55
    ratio = SequenceMatcher(None, q, name).ratio()
    return int(ratio * 60) if ratio >= 0.8 else 0


class SystemAdapter(ABC):
    name = "abstract"

    # --- aplicativos ---
    @abstractmethod
    def list_apps(self) -> list[AppEntry]: ...

    @abstractmethod
    def launch_app(self, app: AppEntry, args: Sequence[str] = ()) -> None: ...

    def default_browser(self) -> AppEntry | None:
        return None

    def find_apps(self, query: str) -> list[tuple[int, AppEntry]]:
        q = fold(query).strip()
        scored = [(score_app(q, app), app) for app in self.list_apps()]
        scored = [(s, a) for s, a in scored if s >= 50]
        scored.sort(key=lambda sa: (-sa[0], len(sa[1].name)))
        return scored

    # --- arquivos / URLs com o programa padrão ---
    @abstractmethod
    def open_target(self, target: str) -> None: ...

    @abstractmethod
    def user_dir(self, kind: str) -> Path:
        """kind: DESKTOP, DOCUMENTS, DOWNLOAD, MUSIC, ..."""

    # --- área de transferência ---
    @abstractmethod
    def clipboard_get(self) -> str: ...

    @abstractmethod
    def clipboard_set(self, text: str) -> None: ...

    @abstractmethod
    def selection_get(self) -> str:
        """Texto atualmente selecionado na tela (seleção PRIMARY no Linux)."""

    # --- tela ---
    def screenshot(self, path: Path) -> Path:
        raise AdapterError("Captura de tela não suportada neste sistema.")

    def ocr(self, path: Path, langs: str = "por+eng") -> str:
        """OCR com o tesseract (binário externo, igual em qualquer sistema)."""
        import shutil
        import subprocess

        exe = shutil.which("tesseract")
        if not exe:
            raise AdapterError("Preciso do tesseract para ler a tela (Linux: sudo apt install tesseract-ocr "
                               "tesseract-ocr-por tesseract-ocr-eng).")
        have = subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stdout.split()
        wanted = [l for l in langs.split("+") if l in have] or ["eng"]
        res = subprocess.run([exe, str(path), "stdout", "-l", "+".join(wanted)], capture_output=True, text=True, timeout=60)
        return res.stdout.strip()

    # --- diversos ---
    @abstractmethod
    def notify(self, title: str, body: str = "") -> None: ...

    @abstractmethod
    def media(self, action: str) -> None:
        """action: play | pause | toggle | next | previous"""

    def capture(self, argv: Sequence[str], timeout: float = 10) -> tuple[int, str]:
        """Roda um programa sem shell e devolve (código, saída)."""
        try:
            p = subprocess.run(list(argv), capture_output=True, text=True, errors="replace", timeout=timeout,
                               stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, type(e).__name__
        return p.returncode, (p.stdout + p.stderr).strip()

    @abstractmethod
    def stats(self) -> dict:
        """cpu_percent, load, cpu_count, mem_total, mem_available, disk_total, disk_free, battery."""
