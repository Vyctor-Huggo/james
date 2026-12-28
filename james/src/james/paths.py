"""Diretórios padrão (XDG)."""
from __future__ import annotations

import os
from pathlib import Path


def _xdg(env: str, default: str) -> Path:
    return Path(os.environ.get(env) or Path.home() / default)


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "james"


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "james"


def state_dir() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state") / "james"
