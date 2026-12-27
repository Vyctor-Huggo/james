"""Treino e avaliação do wake word: monta exemplos aumentados, treina, mede FRR e falsos acionamentos/hora."""
from __future__ import annotations

import itertools
import math
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import augment as aug
from .audio import SAMPLE_RATE
from .dataset import VoiceDataset
from .features import log_mel, n_frames, wake_features, window_normalize
from .kws import Adam, TinyKWS, fit_epoch
from .vad import EnergyVAD
from .wakeword import HOP, WINDOW, decide

SR = SAMPLE_RATE
MIN_CORE, MAX_CORE = int(0.25 * SR), int(1.3 * SR)


@dataclass
class TrainConfig:
    epochs: int = 24
    batch: int = 64
    lr: float = 2e-3
    variants: int = 8  # versões aumentadas de cada gravação real
    regen_every: int = 8  # refaz o aumento a cada N épocas (mais variedade)
    synth_weight: float = 0.6
    val_frac: float = 0.2
    target_fa_per_hour: float = 1.0
    seed: int = 0


@dataclass
class Sources:
    pos_real: list = field(default_factory=list)
    pos_syn: list = field(default_factory=list)
    hard_real: list = field(default_factory=list)
    hard_syn: list = field(default_factory=list)
    speech_real: list = field(default_factory=list)
    speech_syn: list = field(default_factory=list)
    noise: list = field(default_factory=list)
    val_pos: list = field(default_factory=list)
    val_hard: list = field(default_factory=list)
    val_speech: list = field(default_factory=list)
    fp: list = field(default_factory=list)  # falsos acionamentos coletados com `james-voice mine`


def _cores(arrays: list[np.ndarray], vad: EnergyVAD) -> list[np.ndarray]:
    out = []
    for x in arrays:
        c = vad.trim(x, pad_ms=50)
        if MIN_CORE <= len(c) <= MAX_CORE:
            out.append(c.astype(np.float32))
    return out


def _split(items: list, frac: float, rng: np.random.Generator, min_total: int = 6) -> tuple[list, list]:
    if len(items) < min_total:
        return list(items), []
    idx = rng.permutation(len(items))
    n_val = max(1, int(len(items) * frac))
    return [items[i] for i in idx[n_val:]], [items[i] for i in idx[:n_val]]


def load_sources(ds: VoiceDataset, cfg: TrainConfig, rng: np.random.Generator, log: Callable = print) -> Sources:
    vad = EnergyVAD()
    s = Sources()
    pos_real, hard_real = _cores(ds.load("pos"), vad), _cores(ds.load("hard"), vad)
    pos_syn, hard_syn = _cores(ds.load("synth_pos"), vad), _cores(ds.load("synth_hard"), vad)
    s.pos_real, s.val_pos = _split(pos_real, cfg.val_frac, rng)
    s.hard_real, s.val_hard = _split(hard_real, cfg.val_frac, rng)
    s.pos_syn, s.hard_syn = pos_syn, hard_syn
    if not s.val_pos:  # sem gravações suficientes suas: valida com sintéticas (menos confiável)
        s.pos_syn, s.val_pos = _split(pos_syn, cfg.val_frac, rng, min_total=4)
        if s.val_pos:
            log("  aviso: poucas gravações reais; validando com voz sintética (métricas otimistas).")
    # fala longa: últimos 20% de cada arquivo ficam para validação
    for x in ds.load("speech"):
        cut = int(len(x) * (1 - cfg.val_frac))
        s.speech_real.append(x[:cut])
        s.val_speech.append(x[cut:])
    s.speech_syn = ds.load("synth_speech")
    s.noise = [x for x in ds.load("noise") if len(x) >= SR]
    s.fp = ds.load("fp")
    return s


# ---------------------------------------------------------------- composição de janelas
def _noise_source(s: Sources, rng: np.random.Generator) -> np.ndarray:
    if s.noise and rng.random() < 0.6:
        return s.noise[int(rng.integers(len(s.noise)))]
    return aug.make_noise(str(rng.choice(aug.NOISE_KINDS)), 3 * SR, rng)


def _crop(x: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    if len(x) <= n:
        return np.pad(x, (0, n - len(x)))
    start = int(rng.integers(0, len(x) - n + 1))
    return x[start:start + n]


def _color(x: np.ndarray, rng: np.random.Generator, light: bool = False) -> np.ndarray:
    if rng.random() < (0.3 if light else 0.5):
        x = aug.reverb(x, rng)
    if rng.random() < (0.4 if light else 0.6):
        x = aug.band_limit(x, rng)
    if not light and rng.random() < 0.15:
        x = aug.soft_clip(x * float(rng.uniform(2, 6)), float(rng.uniform(1.5, 4)))
    return x


def _finish(win: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    return (win / (np.abs(win).max() + 1e-9) * float(rng.uniform(0.3, 0.95))).astype(np.float32)


def compose_phrase(core: np.ndarray, s: Sources, rng: np.random.Generator, partial: bool = False,
                   light: bool = False, babble: bool = True) -> np.ndarray:
    """Janela de 1,5 s com a frase (ou um pedaço dela) num ponto aleatório, sobre ruído/murmúrio."""
    x = core
    if not light and rng.random() < 0.4:
        x = aug.change_speed(x, float(rng.uniform(0.88, 1.12)))
    if partial:  # só o começo ou só o fim: tem que ser NEGATIVO
        keep = int(len(x) * rng.uniform(0.3, 0.65))
        x = x[:keep] if rng.random() < 0.5 else x[-keep:]
    x = _color(x, rng, light)
    x = x / aug.rms(x) * 0.05
    if len(x) >= WINDOW:
        x = x[:WINDOW]
    room = WINDOW - len(x)  # >= 0 (x foi cortado em WINDOW)
    margin = 0 if partial else min(int(0.05 * SR), room // 2)
    start = int(rng.integers(margin, room - margin + 1))
    win = np.zeros(WINDOW, np.float32)
    win[start:start + len(x)] = x
    snr = float(rng.uniform(8, 30)) if not light else float(rng.uniform(12, 25))
    win = win + _bed(x, snr, s, rng)
    pool = s.speech_real + s.speech_syn
    if babble and pool and rng.random() < 0.3:
        b = _crop(pool[int(rng.integers(len(pool)))], WINDOW, rng)
        win = win + b / aug.rms(b) * 0.05 / (10 ** (float(rng.uniform(10, 25)) / 20))
    return _finish(win, rng)


def _bed(x: np.ndarray, snr_db: float, s: Sources, rng: np.random.Generator) -> np.ndarray:
    n = _crop(_noise_source(s, rng), WINDOW, rng)
    return n / aug.rms(n) * aug.rms(x) / (10 ** (snr_db / 20))


def noise_window(s: Sources, rng: np.random.Generator) -> np.ndarray:
    n = _crop(_noise_source(s, rng), WINDOW, rng)
    n = n / aug.rms(n) * 10 ** (float(rng.uniform(-62, -28)) / 20)
    return _finish(n, rng)


def speech_window(s: Sources, rng: np.random.Generator) -> np.ndarray | None:
    pool = s.speech_real + s.speech_syn
    if not pool:
        return None
    w = _crop(pool[int(rng.integers(len(pool)))], WINDOW, rng)
    w = _color(w, rng)
    w = w / aug.rms(w) * 0.05
    return _finish(w + _bed(w, float(rng.uniform(8, 35)), s, rng), rng)


def build_examples(s: Sources, cfg: TrainConfig, rng: np.random.Generator):
    wins, labels, weights = [], [], []

    def add(win, label, weight=1.0):
        wins.append(win); labels.append(label); weights.append(weight)

    for core in s.pos_real:
        for _ in range(cfg.variants):
            add(compose_phrase(core, s, rng), 1.0)
    syn_variants = cfg.variants if not s.pos_real else max(1, cfg.variants // 3)  # sem dados reais, sintético é o principal
    for core in s.pos_syn:
        for _ in range(syn_variants):
            add(compose_phrase(core, s, rng), 1.0, cfg.synth_weight if s.pos_real else 1.0)
    n_pos = len(wins)
    for cores, w in ((s.hard_real, 1.0), (s.hard_syn, cfg.synth_weight)):
        for core in cores:
            for _ in range(max(1, cfg.variants // 2)):
                add(compose_phrase(core, s, rng), 0.0, w)
    for w in s.fp:  # o que já enganou o detector: negativo com peso dobrado
        for _ in range(cfg.variants):
            x = _color(_crop(w, WINDOW, rng), rng)
            x = x / aug.rms(x) * 0.05
            add(_finish(x + _bed(x, float(rng.uniform(10, 35)), s, rng), rng), 0.0, 2.0)
    for core in s.pos_real + s.pos_syn:  # pedaços da frase: negativos
        if rng.random() < 0.9:
            add(compose_phrase(core, s, rng, partial=True), 0.0)
    for _ in range(int(n_pos * 1.5)):
        w = speech_window(s, rng)
        if w is not None:
            add(w, 0.0)
    for _ in range(max(8, int(n_pos * 0.4))):
        add(noise_window(s, rng), 0.0)
    X = np.stack([wake_features(w) for w in wins])
    return X, np.array(labels, np.float32), np.array(weights, np.float32)


# ---------------------------------------------------------------- avaliação em streaming
def prob_sequence(model: TinyKWS, x: np.ndarray, hop: int = HOP) -> np.ndarray:
    """Probabilidade por janela deslizante; índice i = janela que termina em (i+1)*hop amostras."""
    x = np.concatenate([np.zeros(WINDOW - hop, np.float32), np.asarray(x, np.float32)])
    lm = log_mel(x)
    nf, step = n_frames(WINDOW), hop // 160
    starts = range(0, len(lm) - nf + 1, step)
    X = np.stack([window_normalize(lm[i:i + nf]) for i in starts])
    return model.predict(X)


GRID = list(itertools.product([0.8, 0.9, 0.95, 0.98, 0.995], [2, 3, 4]))  # nada de limiar baixo: microfone real é mais difícil


def evaluate(model: TinyKWS, s: Sources, rng: np.random.Generator, cfg: TrainConfig, log: Callable = print) -> dict:
    lead, tail = int(1.6 * SR), int(1.0 * SR)
    pos_probs = []
    for core in s.val_pos:
        for _ in range(3):
            x = core / aug.rms(core) * 0.05
            sig = np.concatenate([np.zeros(lead), _color(x, rng, light=True), np.zeros(tail)]).astype(np.float32)
            sig = sig + _long_bed(len(sig), x, s, rng)
            pos_probs.append((prob_sequence(model, sig), lead / SR, (lead + len(x)) / SR))
    neg_parts = [_color(h / aug.rms(h) * 0.05, rng, light=True) for h in s.val_hard]
    neg_parts += [v for v in s.val_speech if len(v) > SR]
    if not neg_parts:  # sem negativos seus: usa fala sintética (estimativa fraca)
        neg_parts = [x for x in s.speech_syn[:20]]
    seq = []
    for p in neg_parts:
        seq += [p, np.zeros(int(0.5 * SR), np.float32)]
    neg = np.concatenate(seq).astype(np.float32) if seq else np.zeros(SR, np.float32)
    neg = neg + _long_bed(len(neg), neg, s, rng, snr=18.0)
    noise_stream = np.concatenate([aug.make_noise(k, 20 * SR, rng) * 0.05 for k in aug.NOISE_KINDS] +
                                  [x[:30 * SR] for x in s.noise[:3]]).astype(np.float32)
    neg_probs = [prob_sequence(model, neg), prob_sequence(model, noise_stream)]
    hours = (len(neg) + len(noise_stream)) / SR / 3600.0
    rows = []
    for thr, n_hit in GRID:
        hits = 0
        for probs, t0, t1 in pos_probs:
            for i in decide(probs, thr, n_hit):
                if t0 + 0.2 <= (i + 1) * HOP / SR <= t1 + 0.9:
                    hits += 1
                    break
        recall = hits / max(1, len(pos_probs))
        fa = sum(len(decide(p, thr, n_hit)) for p in neg_probs) / max(hours, 1e-9)
        rows.append({"threshold": thr, "n_hit": n_hit, "recall": recall, "fa_per_hour": fa})
    ok = [r for r in rows if r["fa_per_hour"] <= cfg.target_fa_per_hour]
    best = max(ok, key=lambda r: (r["recall"], r["threshold"], r["n_hit"])) if ok else \
        min(rows, key=lambda r: (r["fa_per_hour"], -r["recall"]))
    return {"best": best, "rows": rows, "neg_hours": hours, "n_val_pos": len(pos_probs), "target_met": bool(ok)}


def _long_bed(n: int, ref: np.ndarray, s: Sources, rng: np.random.Generator, snr: float | None = None) -> np.ndarray:
    noise = _noise_source(s, rng)
    if len(noise) < n:
        noise = np.tile(noise, int(np.ceil(n / len(noise))))
    start = int(rng.integers(0, len(noise) - n + 1))
    chunk = noise[start:start + n]
    return chunk / aug.rms(chunk) * aug.rms(ref) / (10 ** ((snr if snr else float(rng.uniform(12, 25))) / 20))


# ---------------------------------------------------------------- treino
def train(ds: VoiceDataset, cfg: TrainConfig | None = None, log: Callable = print) -> dict:
    cfg = cfg or TrainConfig()
    rng = np.random.default_rng(cfg.seed)
    s = load_sources(ds, cfg, rng, log)
    n_real = len(s.pos_real) + len(s.val_pos)
    log(f"Dados: {len(s.pos_real)} gravações suas de treino (+{len(s.val_pos)} p/ validação), "
        f"{len(s.pos_syn)} sintéticas, {len(s.hard_real)}+{len(s.hard_syn)} frases parecidas, "
        f"{sum(len(x) for x in s.speech_real) / SR / 60:.1f} min de fala, {len(s.noise)} ruídos.")
    if not (s.pos_real or s.pos_syn):
        raise RuntimeError("Sem gravações de 'Hey James'. Rode: james-voice record wake")
    model = TinyKWS(seed=cfg.seed)
    opt = Adam(model.params(), lr=cfg.lr)
    t0, X = time.time(), None
    for ep in range(cfg.epochs):
        if X is None or ep % cfg.regen_every == 0:
            X, y, w = build_examples(s, cfg, rng)
            if ep == 0:
                log(f"  {len(X)} exemplos por rodada ({int(y.sum())} positivos), {model.n_params()} parâmetros.")
        opt.lr = cfg.lr * 0.5 * (1 + math.cos(math.pi * ep / cfg.epochs)) + 1e-5
        loss = fit_epoch(model, opt, X, y, w, cfg.batch, rng)
        if ep % 4 == 3 or ep == cfg.epochs - 1:
            p = model.predict(X)
            acc = float(((p >= 0.5) == (y >= 0.5)).mean())
            log(f"  época {ep + 1:>3}/{cfg.epochs}  loss {loss:.4f}  acc treino {acc:.3f}  ({time.time() - t0:.0f}s)")
    res = evaluate(model, s, np.random.default_rng(cfg.seed + 1), cfg, log)
    best = res["best"]
    meta = {"threshold": best["threshold"], "n_hit": best["n_hit"], "recall": best["recall"],
            "fa_per_hour": best["fa_per_hour"], "n_real_pos": n_real, "trained_at": time.strftime("%Y-%m-%d %H:%M")}
    model.save(ds.model_path, meta)
    res["meta"] = meta
    return res


def format_report(res: dict, cfg: TrainConfig) -> str:
    b = res["best"]
    lines = [f"Validação: {res['n_val_pos']} testes positivos, {res['neg_hours'] * 60:.1f} min de áudio negativo.",
             f"Escolhido: limiar {b['threshold']}, {b['n_hit']} janelas seguidas -> acerta {b['recall'] * 100:.0f}% "
             f"das vezes, {b['fa_per_hour']:.1f} falsos acionamentos/hora (meta {cfg.target_fa_per_hour})."]
    if not res["target_met"]:
        lines.append("  ATENÇÃO: não bati a meta de falsos acionamentos. Grave mais fala/ruído/frases parecidas.")
    n = res.get("meta", {}).get("n_real_pos", 0)
    if n < 30:
        lines.append(f"  ATENÇÃO: só {n} gravações suas de 'Hey James'. Os números acima NÃO são confiáveis: "
                     "grave pelo menos 100 (james-voice record wake) e treine de novo.")
    if res["neg_hours"] < 0.05:
        lines.append("  Obs.: pouco áudio negativo; a taxa de falsos acionamentos é só uma estimativa grosseira.")
    return "\n".join(lines)
