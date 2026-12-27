"""Diretórios padrão: XDG no Linux, %APPDATA%/%LOCALAPPDATA% no Windows."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _xdg(env: str, default: str) -> Path:
    return Path(os.environ.get(env) or Path.home() / default)


def _win(env: str, default: str) -> Path:
    return Path(os.environ.get(env) or Path.home() / default)


def config_dir() -> Path:
    if sys.platform == "win32":
        return _win("APPDATA", "AppData/Roaming") / "james"
    return _xdg("XDG_CONFIG_HOME", ".config") / "james"


def data_dir() -> Path:
    if sys.platform == "win32":
        return _win("LOCALAPPDATA", "AppData/Local") / "james"
    return _xdg("XDG_DATA_HOME", ".local/share") / "james"


def state_dir() -> Path:
    if sys.platform == "win32":
        return _win("LOCALAPPDATA", "AppData/Local") / "james" / "state"
    return _xdg("XDG_STATE_HOME", ".local/state") / "james"
