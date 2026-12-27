"""Backend local Ollama e planejador que transforma linguagem livre em passos de skills."""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Mapping, Protocol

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
        'Se nenhuma skill servir, responda {"steps":[]}. Não invente skills nem parâmetros.'
    )


def parse_plan(raw: str, registry: Mapping) -> list[Intent] | None:
    """Valida o plano inteiro antes de permitir que qualquer etapa seja executada."""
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
    if not isinstance(steps, list) or not steps or len(steps) > 8:
        return None

    intents: list[Intent] = []
    for step in steps:
        if not isinstance(step, dict) or set(step) - {"skill", "params"}:
            return None
        name = step.get("skill")
        params_in = step.get("params", {})
        if not isinstance(name, str) or not isinstance(params_in, dict):
            return None
        sk = registry.get(name)
        if sk is None or not sk.llm:
            return None  # um passo inválido invalida o plano inteiro
        if set(params_in) - set(sk.params):
            return None

        params: dict[str, str] = {}
        for key, value in params_in.items():
            if type(value) not in (str, int, float, bool):
                return None
            if isinstance(value, float) and (value != value or abs(value) == float("inf")):
                return None
            rendered = str(value)
            if len(rendered) > 2048:
                return None
            params[key] = rendered
        intents.append(Intent(sk.name, params, source="llm"))
    return intents


class Planner:
    def __init__(self, backend: LLMBackend, registry: Mapping):
        self.backend, self.registry = backend, registry

    def plan(self, text: str, ctx) -> list[Intent] | None:
        raw = self.backend.complete(build_system_prompt(self.registry, ctx.state), text)
        plan = parse_plan(raw, self.registry)
        for intent in plan or []:
            intent.raw = text
        return plan
