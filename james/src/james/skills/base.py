"""Registro de skills. Cada skill declara: padrões de frase, parâmetros e a função que executa."""
from __future__ import annotations

import inspect
import re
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
                               priority, atomic, llm, list(examples))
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


YES = {"sim", "s", "yes", "y", "pode", "confirmo", "claro", "ok", "uhum"}


def confirm(ctx: Any, prompt: str, action: Callable[[], Result]) -> Result:
    """Pede confirmação antes de executar algo sensível."""

    def handler(answer: str) -> Result:
        if fold(answer).strip(" .!") in YES:
            return action()
        return Result.error(ctx.t("Cancelado.", "Cancelled."))

    return Result.ask(f"{prompt} {ctx.t('(sim/não)', '(yes/no)')}", handler)
