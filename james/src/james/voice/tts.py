"""Fala (TTS). Piper: voz neural que roda em tempo real na CPU. Fallback: espeak-ng (robótico)."""
from __future__ import annotations

import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Callable

from ..paths import data_dir
from .interfaces import TextToSpeech
from .playback import Player

VOICE_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
VOICES = {  # modelos "medium" (~63 MB, 22,05 kHz)
    "pt": "pt/pt_BR/faber/medium/pt_BR-faber-medium",
    "en": "en/en_US/lessac/medium/en_US-lessac-medium",
}


def voices_dir() -> Path:
    return data_dir() / "voice" / "tts"


def voice_files(lang: str) -> tuple[Path, Path]:
    name = VOICES[lang].rsplit("/", 1)[-1]
    return voices_dir() / f"{name}.onnx", voices_dir() / f"{name}.onnx.json"


def download_voices(langs=("pt", "en"), log: Callable = print) -> None:
    voices_dir().mkdir(parents=True, exist_ok=True)
    for lang in langs:
        onnx, conf = voice_files(lang)
        for dest, suffix in ((onnx, ".onnx"), (conf, ".onnx.json")):
            if dest.exists():
                continue
            url = f"{VOICE_BASE}/{VOICES[lang]}{suffix}"
            log(f"Baixando {dest.name} ...")
            tmp = dest.with_suffix(dest.suffix + ".part")
            urllib.request.urlretrieve(url, tmp)
            tmp.rename(dest)


class PiperTTS(TextToSpeech):
    def __init__(self, player: Player | None = None):
        self.player = player or Player()
        self._voices: dict = {}

    @staticmethod
    def installed() -> bool:
        try:
            import piper  # noqa: F401
        except ImportError:
            return False
        return any(voice_files(lang)[0].exists() for lang in VOICES)

    def _voice(self, lang: str):
        lang = lang if lang in VOICES and voice_files(lang)[0].exists() else next(
            l for l in VOICES if voice_files(l)[0].exists())
        if lang not in self._voices:
            from piper import PiperVoice

            onnx, conf = voice_files(lang)
            self._voices[lang] = PiperVoice.load(str(onnx), config_path=str(conf))
        return self._voices[lang]

    def synthesize(self, text: str, lang: str = "pt") -> tuple[bytes, int]:
        voice = self._voice(lang)
        if hasattr(voice, "synthesize_stream_raw"):  # piper-tts antigo (<=1.2)
            return b"".join(voice.synthesize_stream_raw(text)), voice.config.sample_rate
        chunks = list(voice.synthesize(text))  # piper-tts >= 1.3
        return b"".join(c.audio_int16_bytes for c in chunks), chunks[0].sample_rate if chunks else 22050

    def speak(self, text: str, lang: str = "pt") -> None:
        if not text.strip():
            return
        pcm, sr = self.synthesize(text, lang)
        self.player.play(pcm, sr)

    def stop(self) -> None:
        self.player.stop()

    def wait(self) -> None:
        self.player.wait()

    @property
    def speaking(self) -> bool:
        return self.player.playing


class EspeakTTS(TextToSpeech):
    """TTS via espeak-ng (leve, robótico): só como reserva."""

    VOICES = {"pt": "pt-br", "en": "en-us"}

    def __init__(self) -> None:
        self._bin = shutil.which("espeak-ng") or shutil.which("espeak")
        self._proc: subprocess.Popen | None = None

    @property
    def available(self) -> bool:
        return self._bin is not None

    def speak(self, text: str, lang: str = "pt") -> None:
        if not self._bin or not text.strip():
            return
        self.stop()
        self._proc = subprocess.Popen([self._bin, "-v", self.VOICES.get(lang, "pt-br"), text],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        self._proc = None

    def wait(self) -> None:
        if self._proc:
            self._proc.wait()

    @property
    def speaking(self) -> bool:
        return self._proc is not None and self._proc.poll() is None


def make_tts(engine: str = "auto") -> TextToSpeech | None:
    if engine in ("auto", "piper") and PiperTTS.installed() and Player().available:
        return PiperTTS()
    if engine in ("auto", "espeak") and EspeakTTS().available:
        return EspeakTTS()
    return None
