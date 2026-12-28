"""Utilidades de texto: normalização, palavra de ativação e detecção de idioma."""
from __future__ import annotations

import re
import unicodedata


def fold(text: str) -> str:
    """Minúsculas + sem acentos, mantendo o MESMO tamanho da string original.

    Isso permite casar padrões no texto normalizado e recortar os parâmetros
    do texto original (com acentos e maiúsculas) usando os mesmos índices.
    """
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[:1] or ch
        low = base.lower()
        out.append(low if len(low) == 1 else base)
    return "".join(out)


def clean(text: str) -> str:
    return text.strip().rstrip(".!?;,:").strip()


def clean_value(value: str) -> str:
    return value.strip().strip("\"'“”‘’").strip()


def clean_command(value: str) -> str:
    """Tira só as aspas que envolvem o comando inteiro; as internas ficam."""
    v = value.strip()
    if len(v) >= 2 and v[0] in "\"'“‘" and v[-1] == {"“": "”", "‘": "’"}.get(v[0], v[0]) and v[0] not in v[1:-1]:
        return v[1:-1].strip()
    return v


def norm_key(text: str) -> str:
    """Chave canônica para gatilhos de procedimentos."""
    return fold(clean(text)).strip()


_WAKE = re.compile(r"^\s*(?:(?:hey|hei|ei|ok|oi|ola|e\s+ai)[,\s]+)?james\b[\s,:;.!-]*", re.I)


def strip_wake_word(text: str) -> str:
    m = _WAKE.match(fold(text))
    return text[m.end():] if m else text


_PT = {
    "o", "a", "os", "as", "um", "uma", "de", "do", "da", "que", "para", "pra", "abra", "abre", "crie",
    "pasta", "arquivo", "quero", "por", "favor", "meu", "minha", "com", "em", "no", "na", "dentro",
    "e", "toque", "pesquise", "coloque", "mova", "qual", "quanto", "horas", "hoje", "voce", "eu", "ao",
    "ouvir", "fazer", "faca", "quando", "disser", "ensine", "lembre", "copie", "texto", "musica",
}
_EN = {
    "the", "an", "open", "create", "folder", "file", "put", "move", "play", "search", "what", "time",
    "is", "my", "with", "in", "inside", "to", "for", "please", "and", "when", "say", "do", "i", "want",
    "listen", "show", "copy", "remember", "clipboard", "how", "much", "launch", "teach", "text", "music",
}


def detect_lang(text: str, default: str = "pt") -> str:
    words = re.findall(r"[a-z']+", fold(text))
    pt = sum(w in _PT for w in words)
    en = sum(w in _EN for w in words)
    if en > pt:
        return "en"
    if pt > en:
        return "pt"
    return default
