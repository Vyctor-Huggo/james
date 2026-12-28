"""Carregamento (lazy, para evitar imports circulares) das skills embutidas e de usuário."""
from __future__ import annotations

import importlib
import importlib.util
import logging
from pathlib import Path

BUILTIN = ["apps", "files", "web", "media", "clipboard", "sysinfo", "memory_skills", "reminders", "agenda", "answer",
           "screen", "teach", "shell", "help",
           "tasks", "operations"]
_loaded = False
log = logging.getLogger("james.skills")


def load_builtin() -> None:
    global _loaded
    if _loaded:
        return
    for mod in BUILTIN:
        importlib.import_module(f"{__name__}.{mod}")
    _loaded = True


def load_user_skills(directory: Path) -> list[str]:
    """Carrega ~/.config/james/skills/*.py. Cada arquivo usa o decorador @skill."""
    loaded = []
    if not directory.is_dir():
        return loaded
    for file in sorted(directory.glob("*.py")):
        try:
            spec = importlib.util.spec_from_file_location(f"james_user_skill_{file.stem}", file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            loaded.append(file.name)
        except Exception:
            log.exception("falha ao carregar skill de usuário", extra={"data": {"file": str(file)}})
    return loaded
