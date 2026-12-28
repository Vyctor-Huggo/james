"""Categoria, sensibilidade e validade de um fato, por regras locais (sem LLM)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from ..nlu.text import fold

_SENSITIVE = (r"\b(?:senha|password|cpf|rg|cartao|credit\s*card|cvv|pin|token|chave|api\s*key|conta\s+bancaria|"
              r"agencia|pix|diagnostico|doenca|remedio|salario)\b")
_CATEGORIES = (
    ("preferencia", r"\b(?:favorit\w*|prefir\w*|prefer\w*|gosto|adoro|odeio|like|love|hate)\b"),
    ("data", r"\b(?:aniversario|birthday|nasci\w*|casamento|dia\s+\d{1,2})\b"),
    ("pessoa", r"\b(?:mae|pai|irma|irmao|namorad\w+|espos\w+|marido|filh\w+|amig\w+|chefe|mother|father|wife|husband|boss)\b"),
    ("trabalho", r"\b(?:trabalh\w+|empresa|reuniao|cliente|faculdade|estudo|work|job)\b"),
)
_UNITS = {"dia": 1, "day": 1, "semana": 7, "week": 7, "mes": 30, "month": 30}


def is_sensitive(text: str) -> bool:
    return bool(re.search(_SENSITIVE, fold(text)))


def category_of(text: str) -> str:
    f = fold(text)
    return next((name for name, rx in _CATEGORIES if re.search(rx, f)), "geral")


def split_expiry(fact: str, now: datetime) -> tuple[str, datetime | None]:
    """'por 3 dias que X' / 'até amanhã que X' -> ('X', quando deixa de valer)."""
    f = fold(fact)
    m = re.match(r"(?:por|for)\s+(\d{1,3})\s+(dia|semana|mes|day|week|month)(?:e?s)?\s+(?:que|that)\s+", f)
    if m:
        return fact[m.end():], now + timedelta(days=int(m[1]) * _UNITS[m[2]])
    m = re.match(r"(?:ate|until)\s+(hoje|amanha|today|tomorrow)\s+(?:que|that)\s+", f)
    if m:
        days = 0 if m[1] in ("hoje", "today") else 1
        return fact[m.end():], (now + timedelta(days=days)).replace(hour=23, minute=59, second=59)
    return fact, None
