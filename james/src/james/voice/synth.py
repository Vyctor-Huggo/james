"""Voz sintética (espeak-ng) para ampliar os dados de treino sem você gravar centenas de vezes.

São dados de apoio: ajudam a variar sotaque/velocidade/tom, mas a sua voz no seu microfone continua sendo
o que importa, então entram no treino com peso menor.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import wave

import numpy as np

from .audio import SAMPLE_RATE, resample

WAKE_PHRASES = ["hey james", "hey, james", "ei james", "ok james", "hey james", "hei james"]
HARD_NEG_PHRASES = [
    "hey jane", "hey jake", "hey jay", "hey jamie", "hey games", "hey jason", "ei jaime", "hey siri", "ok google",
    "hey alexa", "hey there", "hey chains", "hey jimmy", "hey jenny", "hey dames", "ei jonas",
]
SENTENCES = [
    "abra o navegador por favor", "crie uma pasta chamada projetos", "que horas são agora", "toque uma música no youtube",
    "pesquise receitas de bolo", "qual é o clima de hoje", "preciso terminar este relatório até amanhã",
    "o gato subiu no telhado e não quer descer", "open the file manager", "what time is it right now",
    "play some music on spotify", "I need to finish this report by tomorrow", "the quick brown fox jumps over the lazy dog",
    "vamos almoçar mais tarde", "a reunião foi adiada para sexta feira", "can you turn the volume down",
    "me lembre de comprar pão", "search for python tutorials", "eu gosto muito de programar em python",
    "where did I put my keys", "a casa é muito grande e tem um jardim bonito", "send a message to my friend",
    "não consigo encontrar o arquivo que eu salvei", "it is going to rain tonight", "o jogo começa às oito horas",
    "this is a long sentence about nothing in particular", "feche essa janela agora", "copy the selected text",
]
PT_VOICES = ["pt-br", "pt-br+m1", "pt-br+m3", "pt-br+m5", "pt-br+f2", "pt-br+f4", "pt"]
EN_VOICES = ["en-us", "en-us+m1", "en-us+m3", "en-us+m5", "en-us+f2", "en-us+f4", "en-gb", "en-gb+m2", "en-gb+f3", "en"]


def available() -> bool:
    return shutil.which("espeak-ng") is not None


def synth(text: str, voice: str = "en-us", speed: int = 160, pitch: int = 50) -> np.ndarray:
    res = subprocess.run(["espeak-ng", "--stdout", "-v", voice, "-s", str(speed), "-p", str(pitch), text],
                         capture_output=True, timeout=20)
    with wave.open(io.BytesIO(res.stdout), "rb") as w:
        sr, raw = w.getframerate(), w.readframes(w.getnframes())
    x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    x = resample(x, sr, SAMPLE_RATE)
    return x / (np.abs(x).max() + 1e-9) * 0.5


def random_utterance(phrases: list[str], rng: np.random.Generator) -> np.ndarray:
    text = str(rng.choice(phrases))
    voices = PT_VOICES + EN_VOICES if rng.random() < 0.5 else EN_VOICES
    return synth(text, str(rng.choice(voices)), int(rng.integers(120, 200)), int(rng.integers(25, 75)))


def generate(kind: str, n: int, rng: np.random.Generator) -> list[np.ndarray]:
    """kind: wake | hard | speech"""
    phrases = {"wake": WAKE_PHRASES, "hard": HARD_NEG_PHRASES, "speech": SENTENCES}[kind]
    return [random_utterance(phrases, rng) for _ in range(n)]
