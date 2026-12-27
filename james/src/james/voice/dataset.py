"""Organização dos dados de voz em disco (~/.local/share/james/voice)."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import numpy as np

from ..paths import data_dir
from .audio import SAMPLE_RATE, load_audio, write_wav

KINDS = {
    "pos": "gravações de 'Hey James' (você)",
    "hard": "frases parecidas que NÃO devem ativar (você)",
    "speech": "fala qualquer lida em voz alta (você)",
    "noise": "ruído ambiente (você)",
    "synth_pos": "'Hey James' sintético",
    "synth_hard": "frases parecidas sintéticas",
    "synth_speech": "fala sintética",
    "fp": "janelas em que o James acordou sem você chamar (falsos acionamentos)",
    "cmd": "comandos que o James não entendeu (para revisar depois)",
}


class VoiceDataset:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else data_dir() / "voice"

    @property
    def model_path(self) -> Path:
        return self.root / "wake_model.npz"

    def dir(self, kind: str) -> Path:
        if kind not in KINDS:
            raise ValueError(f"tipo desconhecido: {kind}")
        return self.root / kind

    def add(self, kind: str, x: np.ndarray, meta: dict | None = None, sr: int = SAMPLE_RATE) -> Path:
        name = f"{time.strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
        path = self.dir(kind) / name
        write_wav(path, x, sr)
        with (self.root / "index.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"file": f"{kind}/{name}", "kind": kind, **(meta or {})}, ensure_ascii=False) + "\n")
        return path

    def files(self, kind: str) -> list[Path]:
        d = self.dir(kind)
        return sorted(d.glob("*.wav")) if d.is_dir() else []

    def load(self, kind: str) -> list[np.ndarray]:
        return [load_audio(f) for f in self.files(kind)]

    def counts(self) -> dict[str, int]:
        return {k: len(self.files(k)) for k in KINDS}

    def seconds(self, kind: str) -> float:
        return sum(len(x) for x in self.load(kind)) / SAMPLE_RATE
