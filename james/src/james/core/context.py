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

    def with_context(self, text: str) -> str:
        """Pergunta + conversa recente (só em memória) + fatos parecidos e não sensíveis, para o modelo local."""
        parts = []
        turns = self.state.get("dialog") or []
        if turns:
            parts.append("Conversa recente:\n" + "\n".join(f"Usuário: {u}\nJames: {a}" for u, a in turns))
        if self.semantic is not None:
            private = {r["text"] for r in self.memory.fact_records() if r["sensitive"]}
            facts = [t for _, t in self.semantic.search(text, k=3, min_score=0.3) if t not in private]
            if facts:
                parts.append("O que você sabe do usuário:\n" + "\n".join(f"- {f}" for f in facts))
        return "\n\n".join([*parts, f"Pergunta atual: {text}"]) if parts else text

    def t(self, pt: str, en: str) -> str:
        return en if self.lang == "en" else pt
