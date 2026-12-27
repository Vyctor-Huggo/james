from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..config import Config
from ..events import EventBus
from ..memory.store import MemoryStore
from ..system.base import SystemAdapter


@dataclass
class Context:
    """Tudo que uma skill pode usar. Skills nunca importam o SO diretamente."""

    config: Config
    adapter: SystemAdapter
    memory: MemoryStore
    bus: EventBus
    log: logging.Logger
    lang: str = "pt"
    state: dict[str, Any] = field(default_factory=dict)  # memória de curto prazo ("ele", "dentro")
    parser: Any = None
    llm: Any = None  # backend local Ollama ou None
    semantic: Any = None  # memória semântica
    spotify: Any = None  # cliente da API do Spotify (se autorizado)

    def t(self, pt: str, en: str) -> str:
        return en if self.lang == "en" else pt
