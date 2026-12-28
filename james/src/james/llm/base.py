"""Backend local Ollama e planejador que transforma linguagem livre em passos de skills."""
from __future__ import annotations

import base64
import inspect
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Mapping, Protocol

from ..nlu.intent import Intent


@dataclass
class LLMReply:
    text: str
    sources: list[tuple[str, str]] = field(default_factory=list)  # metadados opcionais de fontes


class LLMBackend(Protocol):
    name: str
    supports_images: bool

    def ask(self, system: str, user: str, image: bytes | None = None, ground: bool = False) -> LLMReply: ...
    def complete(self, system: str, user: str) -> str: ...
    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 60) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from None


class OllamaBackend:
    name, supports_images = "ollama", True  # imagens só funcionam com modelos multimodais (ex.: llava)

    def __init__(self, host: str, model: str, embed_model: str = "nomic-embed-text", timeout: int = 90, post=_post_json):
        self.host, self.model, self.embed_model, self.timeout, self._post = host.rstrip("/"), model, embed_model, timeout, post

    def ask(self, system, user, image=None, ground=False) -> LLMReply:
        msg = {"role": "user", "content": user}
        if image:
            msg["images"] = [base64.b64encode(image).decode()]
        data = self._post(f"{self.host}/api/chat", {"model": self.model, "stream": False,
                          "messages": [{"role": "system", "content": system}, msg]}, timeout=self.timeout)
        return LLMReply(data["message"]["content"].strip())

    def complete(self, system, user) -> str:
        data = self._post(f"{self.host}/api/chat", {"model": self.model, "stream": False, "format": "json",
                          "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                          timeout=self.timeout)
        return data["message"]["content"]

    def embed(self, texts):
        return self._post(f"{self.host}/api/embed", {"model": self.embed_model, "input": texts}, timeout=self.timeout)["embeddings"]



def build_llm(cfg) -> LLMBackend | None:
    """Cria somente o backend local suportado pelo James."""
    if not cfg.get("llm.enabled"):
        return None
    if cfg.get("llm.backend", "ollama") != "ollama":
        return None  # provedores removidos/desconhecidos nunca são ativados silenciosamente
    return OllamaBackend(cfg.get("llm.host"), cfg.get("llm.model"), cfg.get("llm.embed_model"))


# ---------------------------------------------------------------- planejador
def build_system_prompt(registry: Mapping, state: dict) -> str:
    lines = []
    for sk in registry.values():
        if not sk.llm:
            continue
        sig = ", ".join(f"{k}: {v}" for k, v in sk.params.items())
        lines.append(f"- {sk.name}({sig}): {sk.description}")
    context = f"\nContexto: último item criado = {state.get('last_created')}" if state.get("last_created") else ""
    return (
        "Você é o planejador do assistente James. Converta o pedido do usuário em passos usando SOMENTE "
        "estas skills:\n" + "\n".join(lines) + context +
        '\n\nResponda APENAS com JSON: {"steps":[{"skill":"nome","params":{"param":"valor"}}]}. '
        'Se nenhuma skill servir, responda {"steps":[]}. '
        'Cumprimentos, agradecimentos e conversa (ex.: "oi", "tudo bem?") não são pedidos de ação: responda {"steps":[]}. Não invente skills nem parâmetros.'
    )


# etapa -> (parâmetro que, se ausente, cria a dependência; etapas anteriores que a satisfazem)
_DEPENDS = {"move_item": ("dest", {"create_folder"})}


def _required(sk) -> set[str]:
    signature = inspect.signature(sk.fn).parameters.values()
    return {p.name for p in signature if p.name != "ctx" and p.default is p.empty and p.name in sk.params}


def _load_steps(raw: str) -> list | None:
    """Extrai a lista de etapas do JSON; qualquer desvio do formato invalida tudo."""
    if not isinstance(raw, str) or len(raw) > 32_000:
        return None
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or set(data) != {"steps"}:
        return None
    steps = data["steps"]
    return steps if isinstance(steps, list) and 0 < len(steps) <= 8 else None


def _check_params(sk, params_in: dict) -> dict[str, str] | None:
    if set(params_in) - set(sk.params):
        return None
    required = _required(sk)
    params: dict[str, str] = {}
    for key, value in params_in.items():
        if type(value) not in (str, int, float):  # todos os parâmetros são textuais
            return None
        if isinstance(value, float) and (value != value or abs(value) == float("inf")):
            return None
        rendered = str(value)
        if len(rendered) > 2048:
            return None
        if not rendered.strip() and key not in required:
            continue  # opcional vazio = não informado
        allowed = sk.choices.get(key)
        if allowed:
            rendered = rendered.strip().lower()
            if rendered not in allowed:
                return None
        params[key] = rendered
    if any(not params.get(key, "").strip() for key in required):
        return None
    return params


def _parse_step(step, registry: Mapping) -> Intent | None:
    if not isinstance(step, dict) or set(step) - {"skill", "params"}:
        return None
    name, params_in = step.get("skill"), step.get("params", {})
    if not isinstance(name, str) or not isinstance(params_in, dict):
        return None
    sk = registry.get(name)
    if sk is None or not sk.llm:
        return None
    params = _check_params(sk, params_in)
    return None if params is None else Intent(sk.name, params, source="llm")


def _missing_dependency(intent: Intent, earlier: list[Intent], state: Mapping | None) -> bool:
    depends = _DEPENDS.get(intent.skill)
    if not depends or intent.params.get(depends[0]) or (state or {}).get("last_created"):
        return False
    return not {i.skill for i in earlier} & depends[1]


def parse_plan(raw: str, registry: Mapping, state: Mapping | None = None) -> list[Intent] | None:
    """Valida o plano inteiro antes de permitir que qualquer etapa seja executada."""
    steps = _load_steps(raw)
    if steps is None:
        return None
    intents: list[Intent] = []
    for step in steps:
        intent = _parse_step(step, registry)
        if intent is None or _missing_dependency(intent, intents, state):
            return None  # um passo inválido invalida o plano inteiro
        intents.append(intent)
    return intents


def _wants_nothing(raw: str) -> bool:
    return bool(re.search(r'"steps"\s*:\s*\[\s*\]', raw)) if isinstance(raw, str) else False


class Planner:
    def __init__(self, backend: LLMBackend, registry: Mapping, retries: int = 1):
        self.backend, self.registry = backend, registry
        self.retries = max(0, min(retries, 2))

    def plan(self, text: str, ctx) -> list[Intent] | None:
        system = build_system_prompt(self.registry, ctx.state)
        for _ in range(1 + self.retries):
            raw = self.backend.complete(system, text)
            plan = parse_plan(raw, self.registry, ctx.state)
            if plan is not None or _wants_nothing(raw):  # "nenhuma skill serve" é resposta válida
                break
            # a correção não repete a resposta inválida: ela é conteúdo não confiável
            system += ("\nSua resposta anterior era inválida. Confira skills, parâmetros obrigatórios, "
                       "valores aceitos e a ordem das etapas.")
        for intent in plan or []:
            intent.raw = text
        return plan
