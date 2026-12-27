"""V0: ferramenta guiada de gravação. Tudo é salvo em ~/.local/share/james/voice/."""
from __future__ import annotations

import time
from typing import Callable

import numpy as np

from .audio import SAMPLE_RATE, AudioSource
from .dataset import VoiceDataset
from .synth import HARD_NEG_PHRASES, SENTENCES
from .vad import EnergyVAD

SR = SAMPLE_RATE

WAKE_BLOCKS = [  # (instrução, fração das gravações): variar condições é o que faz o detector funcionar no dia a dia
    ("voz normal, como você falaria com o computador (~50 cm da webcam)", 0.25),
    ("mais rápido e descontraído", 0.20),
    ("mais baixo, quase murmurando", 0.15),
    ("mais alto e mais longe (~1,5 m)", 0.20),
    ("com música ou TV tocando ao fundo", 0.20),
]
NOISE_SCENES = [
    ("silêncio do ambiente (fique quieto)", "ambiente"),
    ("digitando e usando o mouse", "teclado"),
    ("música tocando no volume que você costuma usar", "musica"),
    ("TV/vídeo com gente falando ao fundo", "tv"),
    ("ventilador/ar-condicionado/barulho da casa", "casa"),
]


def dbfs(x: np.ndarray) -> float:
    return 10 * np.log10(float(np.mean(x ** 2)) + 1e-12)


def meter(x: np.ndarray, width: int = 20) -> str:
    level = int(np.clip((dbfs(x) + 60) / 60, 0, 1) * width)
    return "█" * level + "·" * (width - level)


class Recorder:
    def __init__(self, ds: VoiceDataset, source: AudioSource, say: Callable[[str], None] = print,
                 wait: Callable[[str], str] = input):
        self.ds, self.src, self.say, self.wait = ds, source, say, wait
        self.vad = EnergyVAD()
        self.rejects: dict[str, int] = {}

    def grab(self, seconds: float, show_meter: bool = False) -> np.ndarray:
        self.src.flush()
        need, blocks = int(seconds * SR), []
        got = 0
        while got < need:
            b = self.src.read()
            blocks.append(b)
            got += len(b)
            if show_meter:
                print(f"\r  {meter(b)} {dbfs(b):5.1f} dB", end="", flush=True)
        if show_meter:
            print()
        return np.concatenate(blocks)[:need]

    def _countdown(self) -> None:
        for n in (3, 2, 1):
            print(f"\r  {n}...", end="", flush=True)
            time.sleep(0.45)
        print("\r  🔴 FALE!   ", end="", flush=True)

    def _take(self, kind: str, phrase: str, meta: dict) -> bool:
        self._countdown()
        x = self.grab(2.0)
        print("\r              \r", end="")
        segs = self.vad.segments(x)
        peak = float(np.abs(x).max())
        peak_db = 20 * np.log10(peak + 1e-9)
        if not segs:
            self.rejects["sem fala"] = self.rejects.get("sem fala", 0) + 1
            self.say(f"  ✗ não ouvi fala (pico {peak_db:.0f} dBFS, ruído médio {dbfs(x):.0f} dB). "
                     "Fale mais perto/alto ou confira o microfone.")
            return False
        if peak > 0.98:
            self.rejects["estourou"] = self.rejects.get("estourou", 0) + 1
            self.say("  ✗ estourou (som distorcido); fale um pouco mais longe/baixo")
            return False
        core = x[segs[0][0]:segs[-1][1]]
        if len(core) > 1.5 * SR:
            self.rejects["longa"] = self.rejects.get("longa", 0) + 1
            self.say(f"  ✗ ficou longo demais ({len(core) / SR:.1f} s): diga só a frase, sem pausas, "
                     "e fique em silêncio depois")
            return False
        self.ds.add(kind, x, {"text": phrase, **meta})
        return True

    # ---- sessões ----
    def wake(self, n: int = 100) -> None:
        self.say(f"\n== Wake word: {n} gravações de 'Hey James' ==\nFale do jeito que você realmente vai falar. "
                 "Cada gravação dura 2 s; o ritmo é automático.")
        done = 0
        for text, frac in WAKE_BLOCKS:
            target = max(1, round(n * frac))
            self.wait(f"\nBloco: {text}\nEnter para começar...")
            ok = 0
            while ok < target:
                if self._take("pos", "hey james", {"cond": text}):
                    ok += 1
                    done += 1
                    self.say(f"  ✓ [{done}/{n}]")
                time.sleep(0.5)
        self.say(f"\nPronto: {done} gravações salvas." + (f" Rejeitadas: {self.rejects}" if self.rejects else ""))

    def hard(self, reps: int = 3) -> None:
        self.say("\n== Frases PARECIDAS (o James NÃO deve acordar com elas) ==")
        self.wait("Enter para começar...")
        total = len(HARD_NEG_PHRASES) * reps
        done = 0
        for rep in range(reps):
            for phrase in HARD_NEG_PHRASES:
                self.say(f"\n  diga: \"{phrase}\"")
                if self._take("hard", phrase, {}):
                    done += 1
                    self.say(f"  ✓ [{done}/{total}]")
                time.sleep(0.3)

    def speech(self, minutes: float = 5.0) -> None:
        self.say(f"\n== Fala comum: leia em voz alta por {minutes:g} min (PT e EN misturados) ==\n"
                 "Leia qualquer coisa: as frases abaixo, um livro, notícias. Pode errar. Ctrl+C encerra antes.")
        lines = (SENTENCES * 4)[:18]
        self.say("\n".join(f"  • {l}" for l in lines))
        self.wait("\nEnter para começar...")
        chunks: list[np.ndarray] = []
        try:
            end = time.time() + minutes * 60
            while time.time() < end:
                chunks.append(self.grab(2.0, show_meter=True))
        except KeyboardInterrupt:
            self.say("\n(encerrado antes)")
        if chunks:
            self.ds.add("speech", np.concatenate(chunks), {"minutes": len(chunks) * 2 / 60})
            self.say(f"Salvo {len(chunks) * 2 / 60:.1f} min de fala.")

    def noise(self, seconds: float = 30.0) -> None:
        self.say("\n== Ruídos do seu ambiente ==")
        for desc, label in NOISE_SCENES:
            self.wait(f"\n{desc}\nEnter para gravar {seconds:g} s (ou digite 'p' + Enter para pular)...")
            x = self.grab(seconds, show_meter=True)
            self.ds.add("noise", x, {"scene": label})
        self.say("Ruídos salvos.")

    def commands(self, n: int = 24) -> None:
        self.say("\n== Comandos falados (para medir o reconhecimento na SUA voz/microfone) ==")
        self.wait("Leia cada frase normalmente. Enter para começar...")
        phrases = [s for s in SENTENCES][:n]
        for i, phrase in enumerate(phrases, 1):
            self.say(f"\n[{i}/{len(phrases)}] diga: \"{phrase}\"")
            self.wait("  Enter, depois fale...")
            x = self.grab(4.0, show_meter=True)
            self.ds.add("cmd", x, {"ref": phrase})
