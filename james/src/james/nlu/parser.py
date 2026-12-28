"""Parser: frase -> lista de Intents (um plano de passos).

Ordem de tentativas para cada frase:
  1. procedimento ensinado pelo usuário (gatilho exato);
  2. skills "atômicas" (ensinar, lembrar, shell) casadas na frase inteira;
  3. divisão em vários passos ("crie uma pasta E coloque ... dentro");
  4. regras das demais skills, por prioridade.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Callable, Mapping

from .intent import Intent
from .text import clean, clean_command, clean_value, fold

if TYPE_CHECKING:  # evita import circular com james.skills
    from ..skills.base import Skill

MAX_DEPTH = 3

# Só dividimos em " e " quando o que vem depois começa com um verbo conhecido
# (assim "toque Rock e Roll" não é dividido).
_STEMS = (
    "abr|inici|execut|lanc|open|launch|start|run|cri|faca|fazer|make|create|colo|pon|mov|put|place|"
    "pesquis|busc|procur|search|google|copi|copy|toqu|toc|play|ouv|quero|lembr|remember|aprend|ensin|"
    "esquec|forget|mostr|show|list|paus|par[ea]|continu|retom|resume|prox|next|pul|skip|volt|previous|"
    "feche|close|diga|tell|marqu|agend|me\\s+lembr|me\\s+avis|expliq|cancel|leia|descrev|escrev|resum|traduz"
)
_SEP = re.compile(
    r"\s*(?:[,;]|\s(?:e|and)\s|\s(?:depois|entao|then)\s)\s*"
    r"(?:(?:e|and|depois|entao|then)\s+)*(?=(?:%s))" % _STEMS
)


# "... para colocar nesse arquivo" não faz parte da pesquisa: é um segundo passo (salvar o resultado)
_SAVE_TAIL = re.compile(
    r"[\s,]+(?:(?:e|and|depois|entao)\s+|para\s+(?:eu\s+|voce\s+)?|pra\s+)"
    r"(?:coloc|coloqu|salv|escrev|anot|guard)\w*(?:\s+(?:isso|o\s+resultado|a\s+resposta|o\s+texto))?"
    r"\s+(?:nesse|neste|no|dentro\s+(?:desse|deste|do))\s+(?:mesmo\s+)?arquivo[\s.!?]*$"
)
SAVE_STEP = "salve o resultado no arquivo"


def split_steps(text: str) -> list[str]:
    folded = fold(text)
    parts, last = [], 0
    for m in _SEP.finditer(folded):
        parts.append(text[last:m.start()])
        last = m.end()
    parts.append(text[last:])
    return [p.strip() for p in parts if p.strip()]


class Parser:
    def __init__(
        self,
        skills: Mapping[str, "Skill"],
        procedures: Callable[[str], list[str] | None] | None = None,
    ):
        self.skills = skills
        self.procedures = procedures

    # ---- API pública -------------------------------------------------
    def parse(self, text: str, use_procedures: bool = True, _depth: int = 0) -> list[Intent] | None:
        text = clean(text)
        if not text:
            return None
        whole = self._unit(text, use_procedures, _depth, rules=False)
        if whole:
            return whole
        tail = _SAVE_TAIL.search(fold(text))
        if tail and tail.start():
            head = self.parse(text[:tail.start()], use_procedures, _depth)
            save = self._unit(SAVE_STEP, False, _depth, rules=True)
            if head and save:
                return head + save
        parts = split_steps(text)
        if len(parts) > 1:
            out: list[Intent] = []
            for part in parts:
                sub = self._unit(clean(part), use_procedures, _depth, rules=True)
                if sub is None:
                    out = []
                    break
                out += sub
            if out:
                return out
        return self._unit(text, use_procedures, _depth, rules=True)

    # ---- internos ----------------------------------------------------
    def _unit(self, text: str, use_procedures: bool, depth: int, rules: bool) -> list[Intent] | None:
        folded = fold(text)
        if use_procedures and self.procedures and depth < MAX_DEPTH:
            steps = self.procedures(folded.strip())
            if steps is not None:
                return self._expand(steps, depth, folded.strip())
        hit = self._match(text, folded, atomic=True)
        if hit is None and rules:
            hit = self._match(text, folded, atomic=False)
        return [hit] if hit else None

    def _expand(self, steps: list[str], depth: int, trigger: str) -> list[Intent]:
        out: list[Intent] = []
        for step in steps:
            sub = self.parse(step, True, depth + 1)
            if not sub:
                out.append(Intent("_unparsed", {"text": step}, raw=step, source="procedure"))
                continue
            for intent in sub:
                intent.source, intent.procedure = "procedure", trigger
            out += sub
        return out

    def _match(self, text: str, folded: str, atomic: bool) -> Intent | None:
        candidates = sorted(
            (s for s in self.skills.values() if s.atomic == atomic and s.patterns),
            key=lambda s: -s.priority,
        )
        for skill in candidates:
            for rx, static in skill.patterns:
                m = rx.fullmatch(folded)
                if not m:
                    continue
                params = dict(static)
                for group in rx.groupindex:
                    if m.group(group) is not None:
                        value = text[m.start(group):m.end(group)]
                        # em comandos, as aspas fazem parte da sintaxe
                        params[group] = clean_command(value) if group == "cmd" else clean_value(value)
                return Intent(skill.name, params, raw=text)
        return None
