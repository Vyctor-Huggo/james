"""Aumento de dados e geradores de ruído sintético (todos em NumPy)."""
from __future__ import annotations

import numpy as np

from .audio import SAMPLE_RATE, resample


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)) + 1e-12))


def gain_db(x: np.ndarray, db: float) -> np.ndarray:
    return x * (10.0 ** (db / 20.0))


def change_speed(x: np.ndarray, factor: float) -> np.ndarray:
    """factor>1 acelera (e sobe o tom), como fita; usa o reamostrador próprio."""
    return resample(x, int(round(SAMPLE_RATE * factor)), SAMPLE_RATE, lobes=5)  # filtro mais curto: aumento de dados não precisa de alta fidelidade


def mix_at_snr(signal: np.ndarray, noise: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    """Soma `noise` (recortado/repetido) ao sinal com a razão sinal/ruído pedida."""
    if len(noise) < len(signal):
        noise = np.tile(noise, int(np.ceil(len(signal) / max(1, len(noise)))))
    start = int(rng.integers(0, len(noise) - len(signal) + 1))
    n = noise[start:start + len(signal)]
    n = n * (rms(signal) / (10.0 ** (snr_db / 20.0)) / rms(n))
    return signal + n


def reverb(x: np.ndarray, rng: np.random.Generator, rt60: float | None = None) -> np.ndarray:
    """Reverberação sintética: resposta ao impulso = ruído com decaimento exponencial."""
    rt60 = rt60 if rt60 is not None else float(rng.uniform(0.08, 0.45))
    n = int(rt60 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    ir = rng.standard_normal(n) * np.exp(-6.9 * t / rt60)
    ir[0] = 1.0
    ir *= float(rng.uniform(0.05, 0.3))
    ir[0] = 1.0
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:len(x)]
    return (y * (rms(x) / rms(y))).astype(np.float32)


def band_limit(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Imita microfone barato de webcam: corta graves e agudos de forma suave."""
    lo = float(rng.uniform(80, 250))
    hi = float(rng.uniform(3500, 7000))
    f = np.fft.rfftfreq(len(x), 1.0 / SAMPLE_RATE)
    mask = (1.0 / np.sqrt(1.0 + (lo / np.maximum(f, 1.0)) ** 4)) * (1.0 / np.sqrt(1.0 + (f / hi) ** 4))
    return np.fft.irfft(np.fft.rfft(x) * mask, len(x)).astype(np.float32)


def soft_clip(x: np.ndarray, drive: float) -> np.ndarray:
    return (np.tanh(x * drive) / np.tanh(drive)).astype(np.float32)


# ---------------------------------------------------------------- ruídos sintéticos
def make_noise(kind: str, n: int, rng: np.random.Generator) -> np.ndarray:
    if kind == "white":
        x = rng.standard_normal(n)
    elif kind in ("pink", "brown"):
        spec = np.fft.rfft(rng.standard_normal(n))
        f = np.maximum(np.fft.rfftfreq(n, 1.0 / SAMPLE_RATE), 20.0)
        x = np.fft.irfft(spec / (f ** (0.5 if kind == "pink" else 1.0)), n)
    elif kind == "hum":
        t = np.arange(n) / SAMPLE_RATE
        base = float(rng.choice([50.0, 60.0]))
        x = sum(np.sin(2 * np.pi * base * h * t + rng.uniform(0, 6.28)) / h for h in (1, 2, 3, 5))
        x = x + 0.2 * rng.standard_normal(n)
    elif kind == "clicks":  # teclado/mouse
        x = 0.01 * rng.standard_normal(n)
        for pos in rng.integers(0, max(1, n - 400), size=max(1, n // 6000)):
            x[pos:pos + 200] += rng.standard_normal(200) * np.exp(-np.arange(200) / 25.0) * rng.uniform(0.3, 1.0)
    else:
        raise ValueError(kind)
    x = np.asarray(x, np.float32)
    return x / (np.abs(x).max() + 1e-9)


NOISE_KINDS = ["white", "pink", "brown", "hum", "clicks"]
