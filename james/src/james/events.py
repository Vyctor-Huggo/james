"""Barramento de eventos mínimo. Voz, CLI e skills conversam por aqui (sem acoplamento)."""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable

log = logging.getLogger("james.events")


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[str, dict], None]]] = defaultdict(list)

    def on(self, topic: str, handler: Callable[[str, dict], None]) -> None:
        """topic='*' recebe tudo."""
        self._subs[topic].append(handler)

    def emit(self, topic: str, **data) -> None:
        for handler in [*self._subs.get(topic, []), *self._subs.get("*", [])]:
            try:
                handler(topic, data)
            except Exception:  # um assinante com bug não derruba o assistente
                log.exception("handler de evento falhou", extra={"data": {"topic": topic}})
