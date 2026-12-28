"""Contratos do módulo de voz. O assistente só conhece estas interfaces:
cada implementação (motor pronto ou biblioteca própria) pode ser trocada sem mexer no resto."""
from __future__ import annotations

from abc import ABC, abstractmethod


class TextToSpeech(ABC):
    @abstractmethod
    def speak(self, text: str, lang: str = "pt") -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    def wait(self) -> None:
        """Bloqueia até terminar de falar (padrão: nada a esperar)."""

    @property
    def speaking(self) -> bool:
        return False


class SpeechToText(ABC):
    @abstractmethod
    def transcribe(self, pcm16: bytes, sample_rate: int = 16000, lang: str | None = None) -> str: ...


class VoiceActivityDetector(ABC):
    @abstractmethod
    def is_speech(self, frame_pcm16: bytes, sample_rate: int = 16000) -> bool: ...


class WakeWordDetector(ABC):
    @abstractmethod
    def process(self, frame_pcm16: bytes) -> bool:
        """Recebe frames de áudio e devolve True quando ouvir 'Hey James'."""
