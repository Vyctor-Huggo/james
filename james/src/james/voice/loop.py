"""V6: microfone -> wake word -> endpointer -> STT -> James -> TTS.

Enquanto fala, só a wake word é escutada: dizer "Hey James" interrompe a resposta.
"""
from __future__ import annotations

from typing import Callable

import time

import numpy as np

from ..nlu.text import fold
from .audio import AudioEnded, AudioSource, float_to_pcm16
from .playback import Player, beep
from .vad import Endpointer


_STOP = {"pare", "para", "chega", "silencio", "cancela", "cancelar", "stop", "quiet"}


class VoiceLoop:
    def __init__(self, assistant, source: AudioSource, wake, stt, tts=None, player: Player | None = None,
                 dataset=None, beep_enabled: bool = True, log: Callable[[str], None] = print,
                 endpointer_factory: Callable[[], Endpointer] | None = None,
                 barge_in: bool = True):
        self.assistant, self.source, self.wake, self.stt, self.tts = assistant, source, wake, stt, tts
        self.player = player or Player()
        self.dataset, self.beep_enabled, self.log = dataset, beep_enabled, log
        self.new_endpointer = endpointer_factory or Endpointer
        self.turns = 0
        self.barge_in = barge_in
        self._alerts: list[str] = []

    # ---- laço principal ----
    def _on_alert(self, text: str) -> None:
        self._alerts.append(text)

    def _flush_alerts(self) -> None:
        while self._alerts:
            text = self._alerts.pop(0)
            self.log(text)
            if self.tts is not None:
                self.tts.speak(text.lstrip("⏰📅 "), self.assistant.ctx.lang)
                self.tts.wait()
            self.source.flush()
            self.wake.reset()

    def run(self, max_turns: int | None = None) -> None:
        self.source.start()
        self.assistant.start_background(self._on_alert)
        try:
            self.log("Escutando... diga 'Hey James'. (Ctrl+C para sair)")
            while True:
                try:
                    block = self.source.read()
                except AudioEnded:
                    break
                if self._alerts:
                    self._flush_alerts()
                if self.wake.process_float(block):
                    self.log("▶ Hey James!")
                    self.handle_command()
                    self.turns += 1
                    if max_turns is not None and self.turns >= max_turns:
                        break
        finally:
            self.assistant.stop_background()
            self.source.stop()

    def _beep(self, kind: str) -> None:
        if self.beep_enabled and self.player.available:
            beep(self.player, kind)
            self.player.wait()

    def _listen(self) -> np.ndarray | None:
        ep = self.new_endpointer()
        while True:
            try:
                result = ep.feed(self.source.read())
            except AudioEnded:
                return None
            if result:
                return result.audio if result.reason != "timeout" else None

    def handle_command(self) -> None:
        self._beep("wake")
        self.source.flush()  # descarta o bipe e o eco
        interrupted = False
        while True:  # follow-ups (confirmação, ensino) continuam sem precisar de nova wake word
            audio = self._listen()
            if audio is None or len(audio) == 0:
                self.log("(não ouvi nada)")
                break
            t0 = time.time()
            text = self.stt.transcribe(float_to_pcm16(audio)).strip()
            self.log(f'🎤 "{text}"  ({time.time() - t0:.1f}s)')
            if not text:
                break
            if interrupted and fold(text).strip(" .!,") in _STOP:
                break  # só queria silêncio
            results = self.assistant.handle(text)
            interrupted = self._respond(results)
            if any(r.data.get("unknown") for r in results) and self.dataset is not None:
                self.dataset.add("cmd", audio, {"hyp": text})  # guarda para você revisar/avaliar depois
            self.source.flush()
            self.wake.reset()
            if interrupted:  # a resposta foi cortada: esquece a pergunta pendente e ouve a nova
                self.assistant.cancel_pending()
                self.log("⏹ interrompido; pode falar.")
                self._beep("wake")
                self.source.flush()
                continue
            if not self.assistant.awaiting_reply:
                break
        self.source.flush()

    def _speak(self, text: str, lang: str) -> bool:
        """Fala o texto; devolve True se o usuário interrompeu chamando a wake word."""
        self.source.flush()
        self.wake.reset()
        self.tts.speak(text, lang)
        while self.barge_in and getattr(self.tts, "speaking", False):
            try:
                block = self.source.read()
            except AudioEnded:
                break
            if self.wake.process_float(block):
                self.tts.stop()
                return True
        self.tts.wait()
        return False

    def _respond(self, results) -> bool:
        lang = self.assistant.ctx.lang
        for res in results:
            if not res.message:
                continue
            self.log(("✓ " if res.ok else "✗ ") + res.message)
            if self.tts is not None:
                if self._speak((res.data.get("speak") or res.message.splitlines()[0])[:400], lang):
                    return True
        if any(not r.ok for r in results):
            self._beep("error")
        return False
