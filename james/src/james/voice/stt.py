"""Reconhecimento de fala (V4) com faster-whisper em CPU (int8) + viés para os comandos do James (V5-lite)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from ..nlu.text import detect_lang
from .audio import SAMPLE_RATE, pcm16_to_float, resample
from .interfaces import SpeechToText


class ModelDownloadError(RuntimeError):
    """Falha ao baixar/abrir o modelo do Whisper, com uma explicação que dá para agir."""


def explain_download_error(e: Exception, model: str) -> str:
    text = str(e)
    if "429" in text or "Too Many Requests" in text:
        return (f"O Hugging Face limitou os downloads (erro 429) ao baixar o modelo '{model}'. Isso é temporário: espere alguns "
                "minutos e tente de novo. Para evitar o limite, crie um token gratuito em https://huggingface.co/settings/tokens "
                "(tipo Read) e rode antes:  export HF_TOKEN='seu_token'")
    if any(w in text.lower() for w in ("connection", "resolve", "timed out", "network", "offline")):
        return f"Sem conexão para baixar o modelo '{model}'. Confira a internet (depois do 1º download ele funciona offline)."
    return f"Não consegui carregar o modelo '{model}': {text[:200]}"


class FasterWhisperSTT(SpeechToText):
    """Modelos: tiny/base/small/medium. Em CPU, 'small' int8 costuma dar bom equilíbrio; 'base' é mais rápido."""

    def __init__(self, model: str = "small", compute_type: str = "int8", cpu_threads: int = 0,
                 language: str | None = "pt", beam_size: int = 1, initial_prompt: str | None = None,
                 hotwords: str | None = None, chunk_length: int | None = None):
        self.model_name, self.compute_type = model, compute_type
        # 0 = automático: ~núcleos físicos (o padrão da biblioteca usa só 4 threads)
        self.cpu_threads = cpu_threads or max(4, (os.cpu_count() or 8) // 2)
        self.language = None if language in (None, "", "auto") else language
        self.beam_size, self.initial_prompt, self.hotwords = beam_size, initial_prompt, hotwords
        self.chunk_length = chunk_length or None  # EXPERIMENTAL: janela menor que 30 s (pode piorar a transcrição)
        self._model = None

    @property
    def available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False

    def load(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            try:
                self._model = WhisperModel(self.model_name, device="cpu", compute_type=self.compute_type,
                                           cpu_threads=self.cpu_threads)
            except Exception as e:
                raise ModelDownloadError(explain_download_error(e, self.model_name)) from e
        return self._model

    def warmup(self) -> None:
        """Uma passada em silêncio: a 1ª chamada aloca memória e é bem mais lenta."""
        self.transcribe_float(np.zeros(SAMPLE_RATE, np.float32))

    def transcribe_float(self, audio: np.ndarray, lang: str | None = None) -> str:
        model = self.load()
        base = dict(language=lang or self.language, beam_size=self.beam_size, temperature=0.0,
                    condition_on_previous_text=False, initial_prompt=self.initial_prompt)
        fast = dict(without_timestamps=True, max_new_tokens=64, no_speech_threshold=0.6)  # menos tokens e sem tempos
        if self.chunk_length:
            fast["chunk_length"] = self.chunk_length
        attempts = [dict(base, **fast, hotwords=self.hotwords), dict(base, **fast), base]  # versões antigas: recua
        for kwargs in attempts:
            try:
                segments, _ = model.transcribe(audio.astype(np.float32), **kwargs)
                break
            except TypeError:
                continue
        parts = []
        for seg in segments:  # descarta alucinações típicas do Whisper em silêncio/ruído
            if getattr(seg, "no_speech_prob", 0) > 0.6 and getattr(seg, "avg_logprob", 0) < -1.0:
                continue
            parts.append(seg.text.strip())
        return " ".join(p for p in parts if p).strip()

    def transcribe(self, pcm16: bytes, sample_rate: int = SAMPLE_RATE, lang: str | None = None) -> str:
        x = pcm16_to_float(pcm16)
        if sample_rate != SAMPLE_RATE:
            x = resample(x, sample_rate, SAMPLE_RATE)
        return self.transcribe_float(x, lang)


def command_bias(registry, adapter=None, max_apps: int = 25) -> tuple[str, str]:
    """Texto que 'puxa' o Whisper para o vocabulário do James: exemplos de comandos + nomes dos seus apps."""
    examples = [sk.examples[0] for sk in registry.values() if sk.examples and sk.llm][:14]
    apps = []
    if adapter is not None:
        try:
            apps = [a.name for a in adapter.list_apps()][:max_apps]
        except Exception:
            apps = []
    prompt = "Comandos para o assistente: " + ". ".join(examples) + "."  # sem "James" aqui: vazava para a transcrição
    hotwords = ", ".join(["James", *apps])
    return prompt, hotwords


def wer(ref: str, hyp: str) -> float:
    """Taxa de erro de palavras (distância de edição / nº de palavras da referência)."""
    import re
    norm = lambda s: re.findall(r"\w+", s.lower())
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return d[len(h)] / max(1, len(r))


def evaluate_on_index(stt: SpeechToText, root: Path) -> list[dict]:
    """Roda o STT nas gravações de comandos (com texto de referência) e calcula o WER de cada uma."""
    from .audio import load_audio, float_to_pcm16

    rows = []
    for line in (root / "index.jsonl").read_text(encoding="utf-8").splitlines():
        meta = json.loads(line)
        if meta.get("kind") == "cmd" and meta.get("ref"):
            hyp = stt.transcribe(float_to_pcm16(load_audio(root / meta["file"])))
            rows.append({"ref": meta["ref"], "hyp": hyp, "wer": wer(meta["ref"], hyp)})
    return rows


def bench_models(models: list[str], make, rows: list[tuple[np.ndarray, str]]) -> list[dict]:
    """Compara modelos do Whisper no SEU microfone: tempo médio por frase x erro de palavras (WER)."""
    import time

    out = []
    for name in models:
        try:
            stt = make(name)
            stt.load()
            stt.warmup()
        except Exception as e:  # um modelo indisponível não derruba a comparação dos outros
            out.append({"model": name, "error": str(e)})
            continue
        t_total, by_lang = 0.0, {"pt": [], "en": []}
        for audio, ref in rows:
            t0 = time.time()
            hyp = stt.transcribe_float(audio)
            t_total += time.time() - t0
            by_lang[detect_lang(ref, "pt")].append(wer(ref, hyp))
        allw = by_lang["pt"] + by_lang["en"]
        avg = lambda xs: sum(xs) / len(xs) if xs else None
        out.append({"model": name, "seconds": t_total / max(1, len(rows)), "wer": avg(allw) or 0.0,
                    "wer_pt": avg(by_lang["pt"]), "wer_en": avg(by_lang["en"]),
                    "n_pt": len(by_lang["pt"]), "n_en": len(by_lang["en"])})
    return out
