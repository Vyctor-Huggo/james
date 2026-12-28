from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Intent:
    """Uma ação a executar: qual skill e com quais parâmetros."""

    skill: str
    params: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    source: str = "rules"  # rules | procedure | llm
    procedure: str = ""  # gatilho do procedimento que gerou o passo
