"""Áudio: WAV, reamostragem (escrita do zero), captura do microfone e fontes de teste."""
from __future__ import annotations

import queue
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


class AudioError(RuntimeError):
    """Erro de áudio com mensagem amigável."""


class AudioEnded(Exception):
    """Fim de uma fonte de áudio finita (arquivo/array)."""


# ---------------------------------------------------------------- conversões e WAV
def pcm16_to_float(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def float_to_pcm16(x: np.ndarray) -> bytes:
    return (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        ch, width, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    elif width == 3:
        a = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = a[:, 0] | (a[:, 1] << 8) | (a[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float32) / 8388608.0
    else:
        raise AudioError(f"WAV com {width * 8} bits não suportado")
    if ch > 1:
        x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
    return x, sr


def write_wav(path: str | Path, x: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(float_to_pcm16(x))


def load_audio(path: str | Path, sr: int = SAMPLE_RATE) -> np.ndarray:
    x, src = read_wav(path)
    return resample(x, src, sr)


# ---------------------------------------------------------------- reamostragem
_KAISER_U = np.linspace(0.0, 1.0, 4097)


def _kaiser_table(beta: float) -> np.ndarray:
    return np.i0(beta * np.sqrt(1.0 - _KAISER_U ** 2)) / np.i0(beta)


def resample(x: np.ndarray, src: int, dst: int, lobes: int = 16, beta: float = 8.6) -> np.ndarray:
    """Reamostragem por sinc janelada (Kaiser) com filtro anti-aliasing. Qualquer razão src/dst."""
    x = np.asarray(x, dtype=np.float32)
    if src == dst or len(x) == 0:
        return x.copy()
    ratio = src / dst  # amostras de entrada por amostra de saída
    n_out = int(len(x) / ratio)
    cutoff = min(1.0, dst / src)  # fração do Nyquist de entrada
    hw = int(np.ceil(lobes / cutoff))
    taps = np.arange(-hw + 1, hw + 1)
    xp = np.pad(x, (hw, hw + 1))
    out = np.empty(n_out, np.float32)
    table = _kaiser_table(beta)  # janela Kaiser tabelada: evita calcular Bessel milhões de vezes
    step = 8192
    for s in range(0, n_out, step):
        idx = np.arange(s, min(s + step, n_out))
        pos = idx * ratio
        base = np.floor(pos).astype(np.int64)
        d = taps[None, :] - (pos - base)[:, None]
        win = np.interp(np.abs(d) / hw, _KAISER_U, table)
        h = cutoff * np.sinc(cutoff * d) * win
        out[s:s + len(idx)] = (xp[base[:, None] + taps[None, :] + hw] * h).sum(axis=1)
    return out


# ---------------------------------------------------------------- fontes de áudio
class AudioSource:
    """Interface comum: read() devolve blocos float32 mono; flush() descarta o que acumulou."""

    sample_rate = SAMPLE_RATE

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def flush(self) -> None: ...

    def read(self, timeout: float = 2.0) -> np.ndarray:
        raise NotImplementedError

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()


class ArraySource(AudioSource):
    """Toca um array como se fosse um microfone (testes e `listen --file`)."""

    def __init__(self, x: np.ndarray, block_ms: int = 80, sample_rate: int = SAMPLE_RATE, tail_s: float = 0.0):
        self.sample_rate = sample_rate
        self.block = int(sample_rate * block_ms / 1000)
        self.x = np.concatenate([x.astype(np.float32), np.zeros(int(tail_s * sample_rate), np.float32)])
        self.pos = 0

    def read(self, timeout: float = 2.0) -> np.ndarray:
        if self.pos >= len(self.x):
            raise AudioEnded
        block = self.x[self.pos:self.pos + self.block]
        self.pos += self.block
        if len(block) < self.block:
            block = np.pad(block, (0, self.block - len(block)))
        return block


class MicStream(AudioSource):
    """Microfone via parecord (PulseAudio/PipeWire), arecord (ALSA) ou sounddevice, em 16 kHz mono.

    Sem dependências Python: usa as ferramentas do sistema. Uma thread lê continuamente para uma fila,
    então o processamento lento (STT) não faz o áudio travar; use flush() depois dele.
    """

    def __init__(self, sample_rate: int = SAMPLE_RATE, block_ms: int = 80, device: str | None = None,
                 backend: str = "auto"):
        self.sample_rate = sample_rate
        self.block = int(sample_rate * block_ms / 1000)
        self.device = device
        self.backend = self._pick(backend)
        self._q: queue.Queue[np.ndarray] = queue.Queue(maxsize=400)
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._sd = None

    @staticmethod
    def _pick(pref: str) -> str:
        if sys.platform != "win32":
            if pref in ("auto", "parecord") and shutil.which("parecord"):
                return "parecord"
            if pref in ("auto", "arecord") and shutil.which("arecord"):
                return "arecord"
        if pref in ("auto", "sounddevice"):
            try:
                import sounddevice  # noqa: F401
                return "sounddevice"
            except ImportError:
                pass
        raise AudioError("Não achei como capturar áudio. Windows: pip install sounddevice. "
                         "Linux: sudo apt install pulseaudio-utils (parecord) ou alsa-utils (arecord).")

    def _command(self) -> list[str]:
        sr = str(self.sample_rate)
        if self.backend == "parecord":
            cmd = ["parecord", "--raw", f"--rate={sr}", "--channels=1", "--format=s16le", "--latency-msec=40"]
            return cmd + ([f"--device={self.device}"] if self.device else [])
        cmd = ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", sr, "-c", "1"]
        return cmd + (["-D", self.device] if self.device else [])

    def _put(self, block: np.ndarray) -> None:
        try:
            self._q.put_nowait(block)
        except queue.Full:  # consumidor atrasado: descarta o mais antigo
            try:
                self._q.get_nowait()
            except queue.Empty:
                pass
            self._q.put_nowait(block)

    def _pump_proc(self) -> None:
        n = self.block * 2
        while not self._stop.is_set():
            data = self._proc.stdout.read(n)
            if not data or len(data) < n:
                break
            self._put(pcm16_to_float(data))

    def _pump_sd(self) -> None:
        while not self._stop.is_set():
            data, _ = self._sd.read(self.block)
            self._put(data[:, 0].astype(np.float32))

    def start(self) -> None:
        self._stop.clear()
        if self.backend == "sounddevice":
            import sounddevice as sd
            self._sd = sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32",
                                      blocksize=self.block, device=self.device)
            self._sd.start()
            target = self._pump_sd
        else:
            self._proc = subprocess.Popen(self._command(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            time.sleep(0.25)
            if self._proc.poll() is not None:
                err = (self._proc.stderr.read() or b"").decode(errors="replace").strip()
                raise AudioError(f"Não consegui abrir o microfone ({self.backend}): {err or 'sem detalhes'}")
            target = self._pump_proc
        self._thread = threading.Thread(target=target, daemon=True)
        self._thread.start()

    def read(self, timeout: float = 2.0) -> np.ndarray:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            raise AudioError("O microfone parou de enviar áudio.") from None

    def flush(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                return

    def stop(self) -> None:
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        if self._sd is not None:
            self._sd.stop()
            self._sd.close()
        self._proc = self._sd = None


def list_input_devices() -> str:
    out = []
    for cmd in (["pactl", "list", "short", "sources"], ["arecord", "-l"]):
        if shutil.which(cmd[0]):
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            out.append(f"$ {' '.join(cmd)}\n{res.stdout.strip() or res.stderr.strip()}")
    return "\n\n".join(out) or "Nenhuma ferramenta de áudio encontrada (instale pulseaudio-utils ou alsa-utils)."
