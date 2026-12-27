"""Front-end de áudio escrito do zero (só NumPy): janelas, STFT, banco mel, log-mel e MFCC."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np


@dataclass(frozen=True)
class FeatureConfig:
    sr: int = 16000
    n_fft: int = 512
    win: int = 400  # 25 ms
    hop: int = 160  # 10 ms
    n_mels: int = 40
    n_mfcc: int = 13
    fmin: float = 60.0
    fmax: float = 7600.0
    preemph: float = 0.97


DEFAULT = FeatureConfig()


def hz_to_mel(f):
    return 2595.0 * np.log10(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def mel_to_hz(m):
    return 700.0 * (10.0 ** (np.asarray(m, dtype=np.float64) / 2595.0) - 1.0)


@lru_cache(maxsize=8)
def mel_filterbank(sr: int, n_fft: int, n_mels: int, fmin: float, fmax: float) -> np.ndarray:
    """Filtros triangulares igualmente espaçados na escala mel. Formato (n_mels, n_fft//2+1)."""
    pts = mel_to_hz(np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2))
    freqs = np.linspace(0, sr / 2, n_fft // 2 + 1)
    fb = np.zeros((n_mels, len(freqs)))
    for i in range(n_mels):
        left, center, right = pts[i], pts[i + 1], pts[i + 2]
        up = (freqs - left) / (center - left)
        down = (right - freqs) / (right - center)
        fb[i] = np.maximum(0.0, np.minimum(up, down))
        fb[i] *= 2.0 / (right - left)  # normaliza a área: bandas largas não dominam
    return fb.astype(np.float32)


@lru_cache(maxsize=4)
def dct_matrix(n_in: int, n_out: int) -> np.ndarray:
    """DCT-II ortonormal, formato (n_out, n_in)."""
    n = np.arange(n_in)
    k = np.arange(n_out)[:, None]
    d = np.sqrt(2.0 / n_in) * np.cos(np.pi * k * (2 * n + 1) / (2 * n_in))
    d[0] *= 1 / np.sqrt(2)
    return d.astype(np.float32)


def frame_signal(x: np.ndarray, win: int, hop: int) -> np.ndarray:
    if len(x) < win:
        x = np.pad(x, (0, win - len(x)))
    n = 1 + (len(x) - win) // hop
    return np.lib.stride_tricks.sliding_window_view(x, win)[::hop][:n]


def n_frames(n_samples: int, cfg: FeatureConfig = DEFAULT) -> int:
    return 1 + max(0, n_samples - cfg.win) // cfg.hop


def power_spectrogram(x: np.ndarray, cfg: FeatureConfig = DEFAULT) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if len(x) == 0:
        x = np.zeros(cfg.win, np.float32)
    emph = np.concatenate([x[:1], x[1:] - cfg.preemph * x[:-1]])
    frames = frame_signal(emph, cfg.win, cfg.hop) * np.hanning(cfg.win).astype(np.float32)
    spec = np.fft.rfft(frames, n=cfg.n_fft, axis=1)
    return (spec.real ** 2 + spec.imag ** 2).astype(np.float32)


def log_mel(x: np.ndarray, cfg: FeatureConfig = DEFAULT) -> np.ndarray:
    """(T, n_mels) em log natural."""
    fb = mel_filterbank(cfg.sr, cfg.n_fft, cfg.n_mels, cfg.fmin, cfg.fmax)
    return np.log(power_spectrogram(x, cfg) @ fb.T + 1e-8).astype(np.float32)


def mfcc(x: np.ndarray, cfg: FeatureConfig = DEFAULT) -> np.ndarray:
    """(T, n_mfcc)."""
    return log_mel(x, cfg) @ dct_matrix(cfg.n_mels, cfg.n_mfcc).T


def window_normalize(lm: np.ndarray) -> np.ndarray:
    """Normalização por janela: remove o volume/cor do canal (média por banda) mantendo o contraste.

    O desvio é limitado por baixo (1.0) para não inflar janelas só de ruído.
    """
    lm = lm - lm.mean(axis=0, keepdims=True)
    return (lm / max(float(lm.std()), 1.0)).astype(np.float32)


def wake_features(x: np.ndarray, cfg: FeatureConfig = DEFAULT) -> np.ndarray:
    return window_normalize(log_mel(x, cfg))
