"""Memória semântica: cada fato vira um vetor; a busca devolve os mais parecidos com a pergunta.

Embedders:
  hash   - local, sem dependências: n-gramas de caracteres com hash. Acha "aniversários" por "aniversário",
           tolera erro de digitação, mas NÃO entende sinônimos ("preferido" x "favorito").
  ollama - modelo de embeddings local (ex.: nomic-embed-text): entende sentido, nada sai do computador.
"""
from __future__ import annotations

import logging
import math
import re
import zlib

from ..nlu.text import fold

log = logging.getLogger("james.memory")
_STOP = {"o", "a", "os", "as", "um", "uma", "de", "do", "da", "dos", "das", "em", "no", "na", "que", "e", "eh", "meu", "minha",
         "meus", "minhas", "qual", "quais", "quando", "onde", "quem", "como", "para", "pra", "com", "por", "ao", "se", "the",
         "is", "my", "of", "to", "and", "what", "when", "where", "who", "me", "eu", "sao", "era", "foi", "esta", "ser"}


class HashingEmbedder:
    name = "hash-v1"
    DIMS = 4096

    def embed(self, texts: list[str]) -> list[dict]:
        return [self._vec(t) for t in texts]

    def _vec(self, text: str) -> dict:
        counts: dict[int, float] = {}

        def add(token: str, weight: float) -> None:
            k = zlib.crc32(token.encode()) % self.DIMS
            counts[k] = counts.get(k, 0.0) + weight

        for w in re.findall(r"\w+", fold(text)):
            if w in _STOP or len(w) < 2:
                continue
            add(w, 1.0)
            add("~" + w[:5], 0.7)  # "aniversario"/"aniversarios" compartilham o radical
            padded = f"<{w}>"
            for n in (3, 4):
                for i in range(len(padded) - n + 1):
                    add(padded[i:i + n], 0.3)
        vec = {str(k): 1.0 + math.log(v) for k, v in counts.items()}
        norm = math.sqrt(sum(x * x for x in vec.values())) or 1.0
        return {k: x / norm for k, x in vec.items()}


class RemoteEmbedder:
    """Envolve o backend Ollama, que fornece embeddings locais."""

    def __init__(self, backend):
        self.backend, self.name = backend, f"{backend.name}-embed"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for v in self.backend.embed(texts):
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


def cosine(a, b) -> float:
    if isinstance(a, dict):
        small, big = (a, b) if len(a) < len(b) else (b, a)
        return sum(v * big.get(k, 0.0) for k, v in small.items())
    return sum(x * y for x, y in zip(a, b))


def build_embedder(cfg, llm):
    kind = cfg.get("memory.embedder", "hash")
    if kind == "ollama":
        backend = llm if llm is not None and llm.name == "ollama" else None
        if backend is None:  # embeddings locais sem exigir llm.enabled
            from ..llm.base import OllamaBackend
            backend = OllamaBackend(cfg.get("llm.host"), cfg.get("llm.model"), cfg.get("llm.embed_model"))
        return RemoteEmbedder(backend)
    return HashingEmbedder()


class SemanticMemory:
    def __init__(self, store, embedder=None):
        self.store, self.embedder = store, embedder or HashingEmbedder()
        self._fallback = HashingEmbedder()

    def _embed(self, texts: list[str]):
        try:
            return self.embedder.embed(texts)
        except Exception as e:  # servidor de embeddings fora do ar: cai para o local
            log.warning("embedder %s falhou (%s); usando hash local", self.embedder.name, type(e).__name__)
            self.embedder = self._fallback
            return self.embedder.embed(texts)

    def _index(self, items: list[tuple[int, str]]) -> None:
        vecs = self._embed([t for _, t in items])
        for (fid, _), v in zip(items, vecs):
            self.store.set_vector(fid, self.embedder.name, v)

    def add(self, text: str, **meta) -> int:
        fid = self.store.add_fact(text, **meta)
        self._index([(fid, text)])
        return fid

    def search(self, query: str, k: int = 5, min_score: float = 0.2) -> list[tuple[float, str]]:
        facts = self.store.facts()
        if not facts:
            return []
        qv = self._embed([query])[0]
        have = self.store.all_vectors(self.embedder.name)
        missing = [(i, t) for i, t in facts if i not in have]
        if missing:
            self._index(missing)
            have = self.store.all_vectors(self.embedder.name)
        scored = [(cosine(qv, have[i]), t) for i, t in facts if i in have]
        return sorted([x for x in scored if x[0] >= min_score], reverse=True)[:k]

    def matching(self, query: str, min_score: float = 0.35) -> list[str]:
        """Fatos parecidos o bastante para serem esquecidos."""
        return [t for _, t in self.search(query, k=10, min_score=min_score)]

    def delete(self, texts: list[str]) -> None:
        for t in texts:
            self.store.delete_fact_text(t)
