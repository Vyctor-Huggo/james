"""Modelo de wake word: CNN 1D pequena (~40 mil parâmetros) com treino e inferência em NumPy puro.

Entrada: janela de 1,5 s em log-mel (148 quadros x 40 bandas).
conv(5) -> ReLU -> maxpool2 -> conv(5) -> ReLU -> maxpool2 -> conv(5) -> ReLU -> denso -> ReLU -> denso -> sigmoide.
Roda em CPU comum em ~1 ms por janela; não precisa de GPU nem de PyTorch.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def _im2col(x: np.ndarray, k: int) -> np.ndarray:
    """(B,T,C) -> (B,T-k+1,k*C): cada passo vira um vetor com k quadros vizinhos."""
    b, t, c = x.shape
    win = np.lib.stride_tricks.sliding_window_view(x, k, axis=1)  # (B,T',C,k)
    return np.ascontiguousarray(win.transpose(0, 1, 3, 2)).reshape(b, t - k + 1, k * c)


class Conv1D:
    def __init__(self, cin: int, cout: int, k: int, rng: np.random.Generator):
        self.k = k
        self.W = (rng.standard_normal((k * cin, cout)) * np.sqrt(2.0 / (k * cin))).astype(np.float32)
        self.b = np.zeros(cout, np.float32)

    def forward(self, x):
        self.x_shape = x.shape
        self.cols = _im2col(x, self.k)
        return self.cols @ self.W + self.b

    def backward(self, dz):
        b, tp, cout = dz.shape
        self.dW = self.cols.reshape(-1, self.W.shape[0]).T @ dz.reshape(-1, cout)
        self.db = dz.sum(axis=(0, 1))
        dcols = (dz @ self.W.T).reshape(b, tp, self.k, -1)
        dx = np.zeros(self.x_shape, dz.dtype)
        for j in range(self.k):
            dx[:, j:j + tp, :] += dcols[:, :, j, :]
        return dx


class Dense:
    def __init__(self, nin: int, nout: int, rng: np.random.Generator):
        self.W = (rng.standard_normal((nin, nout)) * np.sqrt(2.0 / nin)).astype(np.float32)
        self.b = np.zeros(nout, np.float32)

    def forward(self, x):
        self.x = x
        return x @ self.W + self.b

    def backward(self, d):
        self.dW = self.x.T @ d
        self.db = d.sum(axis=0)
        return d @ self.W.T


def _maxpool2(h):
    b, t, c = h.shape
    t2 = t // 2
    r = h[:, :2 * t2].reshape(b, t2, 2, c)
    m = r.max(axis=2)
    mask = (r == m[:, :, None, :]).astype(np.float32)
    return m, (mask / mask.sum(axis=2, keepdims=True), t)


def _maxpool2_back(dm, info):
    mask, t = info
    b, t2, c = dm.shape
    dh = np.zeros((b, t, c), dm.dtype)
    dh[:, :2 * t2] = (mask * dm[:, :, None, :]).reshape(b, 2 * t2, c)
    return dh


class TinyKWS:
    def __init__(self, n_frames: int = 148, n_mels: int = 40, channels=(32, 32, 24), hidden: int = 32,
                 k: int = 5, dropout: float = 0.25, seed: int = 0):
        self.cfg = dict(n_frames=n_frames, n_mels=n_mels, channels=list(channels), hidden=hidden, k=k)
        self.dropout = dropout
        rng = np.random.default_rng(seed)
        c1, c2, c3 = channels
        t = (n_frames - (k - 1)) // 2
        t = (t - (k - 1)) // 2
        t = t - (k - 1)
        self.conv1, self.conv2, self.conv3 = Conv1D(n_mels, c1, k, rng), Conv1D(c1, c2, k, rng), Conv1D(c2, c3, k, rng)
        self.fc1, self.fc2 = Dense(t * c3, hidden, rng), Dense(hidden, 1, rng)
        self.layers = {"conv1": self.conv1, "conv2": self.conv2, "conv3": self.conv3, "fc1": self.fc1, "fc2": self.fc2}

    # ---- passes ----
    def forward(self, x, train: bool = False, rng: np.random.Generator | None = None):
        c = self.cache = {}
        h = self.conv1.forward(x); c["m1"] = h > 0; h = h * c["m1"]
        h, c["p1"] = _maxpool2(h)
        h = self.conv2.forward(h); c["m2"] = h > 0; h = h * c["m2"]
        h, c["p2"] = _maxpool2(h)
        h = self.conv3.forward(h); c["m3"] = h > 0; h = h * c["m3"]
        c["shape3"] = h.shape
        h = self.fc1.forward(h.reshape(len(h), -1)); c["m4"] = h > 0; h = h * c["m4"]
        if train and self.dropout > 0:
            c["drop"] = ((rng.random(h.shape) >= self.dropout) / (1.0 - self.dropout)).astype(np.float32)
            h = h * c["drop"]
        return self.fc2.forward(h)[:, 0]

    def backward(self, dz):
        c = self.cache
        d = self.fc2.backward(dz[:, None])
        if "drop" in c:
            d = d * c["drop"]
        d = self.fc1.backward(d * c["m4"]).reshape(c["shape3"])
        d = self.conv3.backward(d * c["m3"])
        d = self.conv2.backward(_maxpool2_back(d, c["p2"]) * c["m2"])
        self.conv1.backward(_maxpool2_back(d, c["p1"]) * c["m1"])

    def predict(self, x, batch: int = 256) -> np.ndarray:
        out = [self.forward(x[i:i + batch]) for i in range(0, len(x), batch)]
        z = np.concatenate(out) if out else np.zeros(0, np.float32)
        return 1.0 / (1.0 + np.exp(-z))

    # ---- parâmetros ----
    def params(self) -> dict[str, np.ndarray]:
        return {f"{n}.{p}": getattr(layer, p) for n, layer in self.layers.items() for p in ("W", "b")}

    def grads(self) -> dict[str, np.ndarray]:
        return {f"{n}.{p}": getattr(layer, "d" + p) for n, layer in self.layers.items() for p in ("W", "b")}

    def n_params(self) -> int:
        return sum(p.size for p in self.params().values())

    def save(self, path: str | Path, meta: dict | None = None) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        info = {"arch": self.cfg, "dropout": self.dropout, **(meta or {})}
        np.savez_compressed(path, __meta__=np.array(json.dumps(info)), **self.params())

    @classmethod
    def load(cls, path: str | Path) -> tuple["TinyKWS", dict]:
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["__meta__"]))
        model = cls(dropout=meta.get("dropout", 0.0), **meta["arch"])
        for name, arr in model.params().items():
            arr[...] = data[name]
        return model, meta


class Adam:
    def __init__(self, params: dict[str, np.ndarray], lr: float = 2e-3, weight_decay: float = 1e-4):
        self.lr, self.wd, self.t = lr, weight_decay, 0
        self.m = {k: np.zeros_like(v) for k, v in params.items()}
        self.v = {k: np.zeros_like(v) for k, v in params.items()}

    def step(self, params, grads, b1=0.9, b2=0.999, eps=1e-8):
        self.t += 1
        for k, p in params.items():
            g = grads[k] + (self.wd * p if k.endswith(".W") else 0.0)
            self.m[k] = b1 * self.m[k] + (1 - b1) * g
            self.v[k] = b2 * self.v[k] + (1 - b2) * g * g
            mh, vh = self.m[k] / (1 - b1 ** self.t), self.v[k] / (1 - b2 ** self.t)
            p -= (self.lr * mh / (np.sqrt(vh) + eps)).astype(p.dtype)


def bce_with_logits(z: np.ndarray, y: np.ndarray, w: np.ndarray) -> tuple[float, np.ndarray]:
    p = 1.0 / (1.0 + np.exp(-z))
    loss = w * (np.logaddexp(0.0, z) - y * z)
    return float(loss.mean()), (w * (p - y) / len(z)).astype(np.float32)


def fit_epoch(model: TinyKWS, opt: Adam, X, y, w, batch: int, rng: np.random.Generator) -> float:
    order = rng.permutation(len(X))
    total = 0.0
    for i in range(0, len(X), batch):
        idx = order[i:i + batch]
        z = model.forward(X[idx], train=True, rng=rng)
        loss, dz = bce_with_logits(z, y[idx], w[idx])
        model.backward(dz)
        opt.step(model.params(), model.grads())
        total += loss * len(idx)
    return total / len(X)
