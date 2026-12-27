"""Detector de wake word em streaming: janela deslizante de 1,5 s, passo de 80 ms."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE, pcm16_to_float
from .features import wake_features
from .interfaces import WakeWordDetector
from .kws import TinyKWS

WINDOW = int(1.5 * SAMPLE_RATE)  # 24000 amostras = 148 quadros
HOP = 1280  # 80 ms (múltiplo de 160: alinha com os quadros do front-end)


def decide(probs: np.ndarray, threshold: float, n_hit: int, refractory: int = 19) -> list[int]:
    """Dispara quando `n_hit` janelas seguidas passam do limiar; depois fica ~1,5 s em silêncio."""
    fires, run, cool = [], 0, 0
    for i, p in enumerate(probs):
        if cool > 0:
            cool -= 1
            run = 0
            continue
        run = run + 1 if p >= threshold else 0
        if run >= n_hit:
            fires.append(i)
            cool, run = refractory, 0
    return fires


class StreamingWakeWord(WakeWordDetector):
    def __init__(self, model: TinyKWS, threshold: float = 0.9, n_hit: int = 2, refractory_s: float = 1.5,
                 gate_db: float = -58.0):
        self.model, self.threshold, self.n_hit = model, threshold, n_hit
        self.refractory = int(refractory_s * SAMPLE_RATE / HOP)
        self.gate_db = gate_db
        self.last_prob = 0.0
        self.reset()

    @classmethod
    def load(cls, path: str | Path, threshold: float | None = None, **kw) -> "StreamingWakeWord":
        model, meta = TinyKWS.load(path)
        return cls(model, threshold if threshold is not None else meta.get("threshold", 0.9),
                   meta.get("n_hit", 2), **kw)

    @property
    def window(self) -> np.ndarray:
        """Últimos 1,5 s ouvidos (o que estava na janela quando disparou)."""
        return self._buf.copy()

    def reset(self) -> None:
        self._buf = np.zeros(WINDOW, np.float32)
        self._pending = np.zeros(0, np.float32)
        self._run = 0
        self._cool = 0

    def _score(self) -> float:
        tail = self._buf[-int(0.8 * SAMPLE_RATE):]
        if 10 * np.log10(float(np.mean(tail ** 2)) + 1e-12) < self.gate_db:
            return 0.0  # quase silêncio: nem gasta CPU
        return float(self.model.predict(wake_features(self._buf)[None])[0])

    def process(self, frame_pcm16: bytes) -> bool:
        return self.process_float(pcm16_to_float(frame_pcm16))

    def process_float(self, x: np.ndarray) -> bool:
        self._pending = np.concatenate([self._pending, np.asarray(x, np.float32)])
        fired = False
        while len(self._pending) >= HOP:
            chunk, self._pending = self._pending[:HOP], self._pending[HOP:]
            self._buf = np.concatenate([self._buf[HOP:], chunk])
            self.last_prob = p = self._score()
            if self._cool > 0:
                self._cool -= 1
                self._run = 0
                continue
            self._run = self._run + 1 if p >= self.threshold else 0
            if self._run >= self.n_hit:
                fired, self._cool, self._run = True, self.refractory, 0
        return fired
