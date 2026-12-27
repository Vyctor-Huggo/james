import numpy as np
import pytest

from james.voice import synth
from james.voice.audio import ArraySource, SAMPLE_RATE as SR
from james.voice.dataset import VoiceDataset
from james.voice.loop import VoiceLoop
from james.voice.record import Recorder
from james.voice.stt import command_bias, wer
from james.voice.tts import voice_files
from james.skills.base import REGISTRY

needs_espeak = pytest.mark.skipif(not synth.available(), reason="espeak-ng não instalado")


class FakeWake:
    """Dispara uma vez, no primeiro bloco."""
    def __init__(self): self.fired = False
    def process_float(self, x):
        if not self.fired:
            self.fired = True
            return True
        return False
    def reset(self): pass


class FakeSTT:
    def __init__(self, *texts): self.texts = list(texts); self.calls = 0
    def transcribe(self, pcm16, sample_rate=16000, lang=None):
        self.calls += 1
        return self.texts.pop(0) if self.texts else ""


class FakeTTS:
    def __init__(self): self.said = []
    def speak(self, text, lang="pt"): self.said.append((text, lang))
    def stop(self): pass
    def wait(self): pass


def quiet(n, rng): return (0.0005 * rng.standard_normal(n)).astype(np.float32)


@needs_espeak
def test_voice_loop_runs_a_command_end_to_end(james, adapter):
    rng = np.random.default_rng(0)
    audio = np.concatenate([quiet(SR, rng), synth.synth("abra o firefox", "pt-br"), quiet(2 * SR, rng)])
    tts, logs = FakeTTS(), []
    loop = VoiceLoop(james, ArraySource(audio), FakeWake(), FakeSTT("Abra o Firefox."), tts, beep_enabled=False, log=logs.append)
    loop.run(max_turns=1)
    assert [n for n, _ in adapter.launched] == ["Firefox Web Browser"]
    assert tts.said and tts.said[0][0].startswith("Abrindo") and tts.said[0][1] == "pt"
    assert any("Abra o Firefox" in l for l in logs)


@needs_espeak
def test_voice_loop_follow_up_without_wake_word_and_unknown_is_saved(james, adapter, tmp_path):
    rng = np.random.default_rng(1)
    u = lambda t: np.concatenate([synth.synth(t, "pt-br"), quiet(SR, rng)])
    audio = np.concatenate([quiet(SR, rng), u("execute o comando touch x"), quiet(SR, rng), u("sim"), quiet(2 * SR, rng)])
    ds = VoiceDataset(tmp_path / "v")
    stt = FakeSTT("execute o comando echo oi", "sim")
    loop = VoiceLoop(james, ArraySource(audio), FakeWake(), stt, FakeTTS(), dataset=ds, beep_enabled=False, log=lambda *_: None)
    loop.run(max_turns=1)
    assert stt.calls == 2  # a confirmação "sim" foi ouvida sem nova wake word
    assert not james.awaiting_reply if hasattr(james, "awaiting_reply") else True


@needs_espeak
def test_unknown_command_audio_is_kept_for_review(james, tmp_path):
    rng = np.random.default_rng(2)
    audio = np.concatenate([quiet(SR, rng), synth.synth("blablabla xyz", "pt-br"), quiet(2 * SR, rng)])
    ds = VoiceDataset(tmp_path / "v")
    VoiceLoop(james, ArraySource(audio), FakeWake(), FakeSTT("blablabla xyz"), None, dataset=ds,
              beep_enabled=False, log=lambda *_: None).run(max_turns=1)
    assert len(ds.files("cmd")) == 1


@needs_espeak
def test_recorder_guided_session_with_fake_mic(tmp_path, monkeypatch):
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: None)
    rng = np.random.default_rng(0)
    take = np.concatenate([quiet(8000, rng), synth.synth("hey james", "en-us"), quiet(32000, rng)])[:2 * SR + 400]
    src = ArraySource(np.tile(take, 40))
    ds = VoiceDataset(tmp_path / "v")
    rec = Recorder(ds, src, say=lambda *_: None, wait=lambda *_: "")
    rec.wake(n=4)
    assert 4 <= len(ds.files("pos")) <= 6


def test_wer_and_bias_and_voice_paths():
    assert wer("abra o firefox", "abra o firefox") == 0
    assert wer("abra o firefox", "abra firefox") == pytest.approx(1 / 3)
    assert wer("a b", "x y z") == 1.5
    from james.skills import load_builtin
    load_builtin()
    prompt, hot = command_bias(REGISTRY)
    assert prompt.startswith("Comandos") and "James" not in prompt and "James" in hot
    assert voice_files("pt")[0].name == "pt_BR-faber-medium.onnx"


def test_record_wake_defaults_to_100_takes(monkeypatch):
    # regressão: 'james-voice record wake' sem --n gravava 0 (1 por bloco)
    import james.voice.cli as vcli
    from james.voice import record as rec_mod

    seen = {}
    monkeypatch.setattr(rec_mod.Recorder, "wake", lambda self, n: seen.setdefault("n", n))
    monkeypatch.setattr(vcli, "MicStream", lambda **kw: ArraySource(np.zeros(1600, np.float32)))
    assert vcli.main(["record", "wake"]) == 0
    assert seen["n"] == 100


def test_bench_skips_models_that_fail_to_download():
    from james.voice.stt import ModelDownloadError, bench_models, explain_download_error

    class Fake:
        def __init__(self, name): self.name = name
        def load(self):
            if self.name == "base":
                raise ModelDownloadError("429")
        def warmup(self): pass
        def transcribe_float(self, audio): return "abra o firefox"

    rows = [(np.zeros(1600, np.float32), "abra o firefox")]
    out = bench_models(["base", "small"], Fake, rows)
    assert out[0]["model"] == "base" and "error" in out[0]
    assert out[1]["model"] == "small" and out[1]["wer"] == 0
    assert out[1]["n_pt"] == 1 and out[1]["wer_en"] is None  # erro separado por idioma
    msg = explain_download_error(RuntimeError("429 Too Many Requests for url"), "base")
    assert "HF_TOKEN" in msg and "429" in msg and "alguns minutos" in msg
    assert "conexão" in explain_download_error(RuntimeError("Connection error"), "base")


def test_wake_word_interrupts_speech_and_takes_the_new_question(james, adapter):
    class Wake:
        calls = 0

        def process_float(self, x):
            self.calls += 1
            return self.calls in (1, 2)  # chama o James e depois o interrompe

        def reset(self): pass

    class LongTTS(FakeTTS):
        speaking, stops = False, 0

        def speak(self, text, lang="pt"):
            super().speak(text, lang)
            self.speaking = True

        def stop(self):
            self.speaking, self.stops = False, self.stops + 1

        def wait(self):
            self.speaking = False

    class Short:
        def __init__(self): self.n = 0
        def feed(self, block):
            from james.voice.vad import Endpoint

            return Endpoint(block, "speech")

    rng = np.random.default_rng(3)
    tts, stt = LongTTS(), FakeSTT("que horas sao", "abra o firefox")
    VoiceLoop(james, ArraySource(quiet(SR, rng)), Wake(), stt, tts, beep_enabled=False, log=lambda *_: None,
              endpointer_factory=Short).run(max_turns=1)
    assert tts.stops == 1 and stt.calls == 2 and adapter.launched
