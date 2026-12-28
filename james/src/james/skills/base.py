"""Registro de skills. Cada skill declara: padrões de frase, parâmetros e a função que executa."""
from __future__ import annotations

import inspect
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from ..nlu.text import fold


@dataclass
class Result:
    ok: bool = True
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    # Se definido, a PRÓXIMA frase do usuário vai para este handler (confirmações, ensino...).
    followup: Callable[[str], "Result"] | None = None

    @classmethod
    def success(cls, message: str = "", **data: Any) -> "Result":
        return cls(True, message, data)

    @classmethod
    def error(cls, message: str, **data: Any) -> "Result":
        return cls(False, message, data)

    @classmethod
    def ask(cls, message: str, handler: Callable[[str], "Result"]) -> "Result":
        return cls(True, message, {}, handler)


@dataclass
class Skill:
    name: str
    fn: Callable[..., Any]
    description: str
    category: str
    params: dict[str, str]
    patterns: list[tuple[re.Pattern, dict[str, Any]]]
    priority: int
    atomic: bool  # casa a frase inteira, sem dividir em passos
    llm: bool  # exposta ao planejador LLM?
    examples: list[str]
    risk: int | None = None  # None: tabela do Policy Engine
    choices: dict[str, tuple[str, ...]] = field(default_factory=dict)  # valores aceitos vindos do LLM
    preview: Callable[..., str | None] | None = None  # descreve a ação concreta na confirmação


REGISTRY: dict[str, Skill] = {}


def skill(
    name: str,
    *,
    description: str,
    patterns: list,
    category: str = "geral",
    params: dict[str, str] | None = None,
    priority: int = 50,
    atomic: bool = False,
    llm: bool = True,
    examples: tuple[str, ...] | list[str] = (),
    risk: int | None = None,
    choices: dict[str, tuple[str, ...]] | None = None,
    preview: Callable[..., str | None] | None = None,
):
    """Decorador que registra uma skill. Padrões são regex sobre texto normalizado (sem acento, minúsculo).

    Cada padrão é uma string ou (string, {parametros_fixos}).
    """

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        compiled = []
        for p in patterns:
            rx, static = (p, {}) if isinstance(p, str) else p
            compiled.append((re.compile(rx, re.I), dict(static)))
        REGISTRY[name] = Skill(name, fn, description, category, params or {}, compiled,
                               priority, atomic, llm, list(examples),
                               risk, choices or {}, preview)
        return fn

    return decorator


def _normalize(out: Any) -> Result:
    if isinstance(out, Result):
        return out
    if out is None:
        return Result.success()
    return Result.success(str(out))


def run_skill(sk: Skill, ctx: Any, params: Mapping[str, Any]) -> Result:
    accepted = set(inspect.signature(sk.fn).parameters) - {"ctx"}
    kwargs = {k: v for k, v in params.items() if k in accepted and v is not None}
    return _normalize(sk.fn(ctx, **kwargs))


def validate_registry(registry: Mapping[str, Skill] | None = None) -> list[str]:
    """Checa consistência: grupos de regex e parâmetros fixos precisam estar declarados em params."""
    problems = []
    for sk in (registry or REGISTRY).values():
        accepted = set(inspect.signature(sk.fn).parameters) - {"ctx"}
        for rx, static in sk.patterns:
            for group in [*rx.groupindex, *static]:
                if group not in sk.params:
                    problems.append(f"{sk.name}: '{group}' não está em params")
        for p in sk.params:
            if p not in accepted:
                problems.append(f"{sk.name}: params declara '{p}' mas a função não aceita")
    return problems


def printable(text: str) -> str:
    """Mostra caracteres de controle escapados: texto do modelo não pode redesenhar o terminal."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


STRONG_YES = {"confirmo", "i confirm"}
YES = {"sim", "s", "yes", "y", "pode", "confirmo", "claro", "ok", "uhum"}


def confirm(ctx: Any, prompt: str, action: Callable[[], Result], *, strong: bool = False) -> Result:
    """Pede confirmação antes de executar algo sensível. A autorização expira (security.confirm_ttl)."""
    asked = time.monotonic()

    def handler(answer: str) -> Result:
        if fold(answer).strip(" .!") not in (STRONG_YES if strong else YES):
            return Result.error(ctx.t("Cancelado.", "Cancelled."))
        ttl = float(ctx.config.get("security.confirm_ttl", 120) or 0)
        if ttl > 0 and time.monotonic() - asked > ttl:
            return Result.error(ctx.t("A autorização expirou; peça de novo.", "The authorization expired; ask again."))
        return action()

    hint = ctx.t("(digite 'confirmo' para autorizar)", "(type 'i confirm' to authorize)") if strong \
        else ctx.t("(sim/não)", "(yes/no)")
    return Result.ask(f"{prompt} {hint}", handler)
