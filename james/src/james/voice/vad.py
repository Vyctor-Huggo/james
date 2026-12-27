"""VAD (detecção de fala) e endpointer, feitos do zero.

Critérios por quadro de 30 ms: energia acima do piso de ruído adaptativo (com histerese) E boa parte da
energia na faixa da voz (300-3400 Hz), o que descarta zumbido de rede, ventoinha e cliques.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .audio import SAMPLE_RATE, pcm16_to_float
from .interfaces import VoiceActivityDetector


class EnergyVAD(VoiceActivityDetector):
    def __init__(self, sample_rate: int = SAMPLE_RATE, frame_ms: int = 30, on_db: float = 10.0,
                 off_db: float = 6.0, abs_min_db: float = -52.0, hangover_ms: int = 300,
                 band_min: float = 0.4):
        self.sr = sample_rate
        self.frame = int(sample_rate * frame_ms / 1000)
        self.frame_ms = frame_ms
        self.on_db, self.off_db, self.abs_min_db = on_db, off_db, abs_min_db
        self.hang_frames = max(1, hangover_ms // frame_ms)
        self.band_min = band_min
        self._win = np.hanning(self.frame).astype(np.float32)
        freqs = np.fft.rfftfreq(self.frame, 1.0 / sample_rate)
        self._band = (freqs >= 300) & (freqs <= 3400)
        self.reset()

    def reset(self) -> None:
        self.floor: float | None = None
        self.speaking = False
        self._hang = 0
        self._carry = np.zeros(0, np.float32)

    def _step(self, frame: np.ndarray) -> bool:
        e_db = 10.0 * np.log10(float(np.mean(frame ** 2)) + 1e-12)
        spec = np.abs(np.fft.rfft(frame * self._win)) ** 2
        band = float(spec[self._band].sum() / (spec.sum() + 1e-12))
        if self.floor is None:
            self.floor = e_db
        elif e_db < self.floor:
            self.floor += 0.3 * (e_db - self.floor)  # desce rápido
        else:
            self.floor += (0.0005 if self.speaking else 0.01) * (e_db - self.floor)  # sobe devagar
        on = max(self.floor + self.on_db, self.abs_min_db)
        off = max(self.floor + self.off_db, self.abs_min_db - 3.0)
        voiced = e_db > (off if self.speaking else on) and band >= self.band_min
        if voiced:
            self.speaking, self._hang = True, self.hang_frames
        elif self.speaking:
            self._hang -= 1
            if self._hang <= 0:
                self.speaking = False
        return self.speaking

    def process(self, x: np.ndarray) -> np.ndarray:
        """Flags de fala por quadro completo (sobras ficam para a próxima chamada: serve para streaming)."""
        buf = np.concatenate([self._carry, np.asarray(x, np.float32)])
        n = len(buf) // self.frame
        self._carry = buf[n * self.frame:]
        return np.array([self._step(buf[i * self.frame:(i + 1) * self.frame]) for i in range(n)], dtype=bool)

    def is_speech(self, frame_pcm16: bytes, sample_rate: int = SAMPLE_RATE) -> bool:
        flags = self.process(pcm16_to_float(frame_pcm16))
        return bool(flags[-1]) if len(flags) else self.speaking

    # ---- offline ----
    def segments(self, x: np.ndarray, min_speech_ms: int = 150, pad_ms: int = 100) -> list[tuple[int, int]]:
        """Trechos de fala como (início, fim) em amostras."""
        self.reset()
        flags = self.process(x)
        out, start = [], None
        for i, f in enumerate(np.append(flags, False)):
            if f and start is None:
                start = i
            elif not f and start is not None:
                if (i - start) * self.frame_ms >= min_speech_ms:
                    pad = int(pad_ms * self.sr / 1000)
                    out.append((max(0, start * self.frame - pad), min(len(x), i * self.frame + pad)))
                start = None
        merged: list[tuple[int, int]] = []
        for s, e in out:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
            else:
                merged.append((s, e))
        return merged

    def trim(self, x: np.ndarray, pad_ms: int = 100) -> np.ndarray:
        """Do começo da primeira fala ao fim da última. Vazio se não houver fala."""
        segs = self.segments(x, pad_ms=pad_ms)
        return x[segs[0][0]:segs[-1][1]] if segs else x[:0]


@dataclass
class Endpoint:
    audio: np.ndarray
    reason: str  # "speech" | "timeout" | "max"


class Endpointer:
    """Acumula áudio de um comando: começa quando você fala, termina após um silêncio."""

    def __init__(self, sample_rate: int = SAMPLE_RATE, start_timeout_s: float = 6.0, end_silence_ms: int = 700,
                 max_s: float = 15.0, min_speech_ms: int = 200, pre_roll_ms: int = 300, vad: EnergyVAD | None = None):
        self.sr = sample_rate
        self.vad = vad or EnergyVAD(sample_rate)
        self.start_timeout_s, self.end_silence_ms = start_timeout_s, end_silence_ms
        self.max_s, self.min_speech_ms = max_s, min_speech_ms
        self.pre_roll = int(sample_rate * pre_roll_ms / 1000)
        self.reset()

    def reset(self) -> None:
        self.vad.reset()
        self._chunks: list[np.ndarray] = []
        self._pre = np.zeros(0, np.float32)
        self._started = False
        self._speech_ms = 0
        self._silence_ms = 0
        self._total = 0

    def feed(self, block: np.ndarray) -> Endpoint | None:
        self._total += len(block)
        flags = self.vad.process(block)
        ms = self.vad.frame_ms
        for f in flags:
            if f:
                self._speech_ms += ms
                self._silence_ms = 0
                if not self._started:
                    self._started = True
                    self._chunks.append(self._pre)
            elif self._started:
                self._silence_ms += ms
        if self._started:
            self._chunks.append(block)
        else:
            self._pre = np.concatenate([self._pre, block])[-self.pre_roll:]
        seconds = self._total / self.sr
        if self._started and self._silence_ms >= self.end_silence_ms:
            if self._speech_ms >= self.min_speech_ms:
                return Endpoint(np.concatenate(self._chunks), "speech")
            self.reset()  # barulho curto: recomeça
        elif self._started and seconds >= self.max_s:
            return Endpoint(np.concatenate(self._chunks), "max")
        elif not self._started and seconds >= self.start_timeout_s:
            return Endpoint(np.zeros(0, np.float32), "timeout")
        return None
