"""Saída de áudio via ferramentas do sistema (paplay/aplay/ffplay) + beeps de feedback."""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import threading
import time
import wave

import numpy as np

from .audio import float_to_pcm16


def wav_bytes(pcm16: bytes, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm16)
    return buf.getvalue()


class Player:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._win_until = 0.0  # Windows: quando termina o som assíncrono

    @staticmethod
    def _command(sr: int) -> list[str] | None:
        if shutil.which("paplay"):
            return ["paplay", "--raw", f"--rate={sr}", "--format=s16le", "--channels=1"]
        if shutil.which("aplay"):
            return ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(sr), "-c", "1"]
        if shutil.which("ffplay"):
            return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-f", "s16le", "-ar", str(sr), "-ac", "1", "-i", "-"]
        return None

    @property
    def available(self) -> bool:
        return sys.platform == "win32" or self._command(22050) is not None

    @property
    def playing(self) -> bool:
        if sys.platform == "win32":
            return time.time() < self._win_until
        return self._proc is not None and self._proc.poll() is None

    def play(self, pcm16: bytes, sample_rate: int, block: bool = False) -> bool:
        self.stop()
        if sys.platform == "win32":  # winsound toca WAV da memória, sem programa externo
            import winsound

            if not pcm16:
                return False
            self._win_until = time.time() + len(pcm16) / 2 / sample_rate
            winsound.PlaySound(wav_bytes(pcm16, sample_rate), winsound.SND_MEMORY | winsound.SND_ASYNC)
            if block:
                self.wait()
            return True
        cmd = self._command(sample_rate)
        if not cmd or not pcm16:
            return False
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def feed() -> None:
            try:
                proc.stdin.write(pcm16)
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass

        threading.Thread(target=feed, daemon=True).start()
        self._proc = proc
        if block:
            self.wait()
        return True

    def wait(self) -> None:
        if sys.platform == "win32":
            time.sleep(max(0.0, self._win_until - time.time()))
        elif self._proc:
            self._proc.wait()

    def stop(self) -> None:
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(None, winsound.SND_PURGE)
            self._win_until = 0.0
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        self._proc = None


def tone(freqs: list[float], ms: int = 90, sr: int = 22050, volume: float = 0.2) -> bytes:
    """Sequência de tons com fade in/out (sem estalos)."""
    parts = []
    for f in freqs:
        n = int(sr * ms / 1000)
        t = np.arange(n) / sr
        env = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.01)
        parts.append(np.sin(2 * np.pi * f * t) * env * volume)
    return float_to_pcm16(np.concatenate(parts))


BEEPS = {"wake": [660.0, 880.0], "ok": [880.0], "error": [330.0, 220.0]}


def beep(player: Player, kind: str) -> None:
    player.play(tone(BEEPS[kind]), 22050)
