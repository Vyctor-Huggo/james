import numpy as np
import pytest

from james.voice import augment, features, synth
from james.voice.audio import ArraySource, AudioEnded, SAMPLE_RATE as SR, read_wav, resample, write_wav
from james.voice.kws import TinyKWS, bce_with_logits
from james.voice.vad import EnergyVAD, Endpointer
from james.voice.wakeword import HOP, WINDOW, StreamingWakeWord, decide

needs_espeak = pytest.mark.skipif(not synth.available(), reason="espeak-ng não instalado")


def peak_hz(x, sr):
    return np.fft.rfftfreq(len(x), 1 / sr)[np.argmax(np.abs(np.fft.rfft(x)))]


def test_resample_preserves_frequency_and_length():
    for src in (48000, 44100, 8000):
        t = np.arange(src) / src
        y = resample(np.sin(2 * np.pi * 1000 * t).astype(np.float32), src, SR)
        assert abs(len(y) - SR) <= 1
        assert abs(peak_hz(y, SR) - 1000) < 5
        assert 0.6 < float(np.sqrt((y ** 2).mean())) < 0.8


def test_resample_antialiasing():
    t = np.arange(48000) / 48000
    y = resample(np.sin(2 * np.pi * 12000 * t).astype(np.float32), 48000, SR)  # acima do Nyquist de 16k
    assert float(np.abs(y[500:-500]).max()) < 0.05


def test_wav_roundtrip(tmp_path):
    x = (0.5 * np.sin(np.linspace(0, 100, 8000))).astype(np.float32)
    write_wav(tmp_path / "a.wav", x)
    y, sr = read_wav(tmp_path / "a.wav")
    assert sr == SR and np.allclose(x, y, atol=1e-3)


def test_feature_shapes_and_dct():
    x = np.random.default_rng(0).standard_normal(WINDOW).astype(np.float32)
    assert features.log_mel(x).shape == (148, 40)
    assert features.mfcc(x).shape == (148, 13)
    d = features.dct_matrix(40, 40)
    assert np.allclose(d @ d.T, np.eye(40), atol=1e-5)  # ortonormal
    fb = features.mel_filterbank(SR, 512, 40, 60.0, 7600.0)
    assert fb.shape == (40, 257) and (fb.sum(axis=1) > 0).all()


def test_window_normalization_is_level_invariant():
    x = np.random.default_rng(1).standard_normal(WINDOW).astype(np.float32) * 0.1
    a = features.wake_features(x)
    b = features.wake_features(x * 7.0)
    assert np.abs(a - b).max() < 1e-2  # float32 + piso do log


def test_augmentations_keep_shape_and_level():
    rng = np.random.default_rng(0)
    x = rng.standard_normal(16000).astype(np.float32) * 0.1
    assert augment.reverb(x, rng).shape == x.shape
    assert augment.band_limit(x, rng).shape == x.shape
    mixed = augment.mix_at_snr(x, augment.make_noise("pink", 8000, rng), 10.0, rng)
    noise_part = mixed - x
    assert abs(20 * np.log10(augment.rms(x) / augment.rms(noise_part)) - 10.0) < 0.5
    for kind in augment.NOISE_KINDS:
        assert augment.make_noise(kind, 4000, rng).shape == (4000,)


@needs_espeak
def test_vad_finds_speech_and_rejects_silence_and_hum():
    rng = np.random.default_rng(0)
    u = synth.synth("open the file manager", "en-us")
    quiet = lambda n: (0.0005 * rng.standard_normal(n)).astype(np.float32)
    sig = np.concatenate([quiet(SR), u, quiet(SR)])
    segs = EnergyVAD().segments(sig)
    assert len(segs) == 1
    start_s, end_s = segs[0][0] / SR, segs[0][1] / SR
    assert 0.7 < start_s < 1.2 and 1.0 + len(u) / SR - 0.4 < end_s < 1.0 + len(u) / SR + 0.5
    assert EnergyVAD().segments(quiet(2 * SR)) == []
    assert EnergyVAD().segments(0.05 * augment.make_noise("hum", 2 * SR, rng)) == []


@needs_espeak
def test_endpointer_detects_end_of_command_and_timeout():
    rng = np.random.default_rng(0)
    u = synth.synth("crie uma pasta chamada projetos", "pt-br")
    quiet = lambda n: (0.0005 * rng.standard_normal(n)).astype(np.float32)
    src = ArraySource(np.concatenate([quiet(SR), u, quiet(2 * SR)]))
    ep, res = Endpointer(), None
    while res is None:
        res = ep.feed(src.read())
    assert res.reason == "speech" and len(u) * 0.8 < len(res.audio) < len(u) + 2 * SR
    src = ArraySource(quiet(10 * SR))
    ep, res = Endpointer(start_timeout_s=2.0), None
    while res is None:
        res = ep.feed(src.read())
    assert res.reason == "timeout"


def test_array_source_ends():
    src = ArraySource(np.zeros(1600, np.float32), block_ms=50)
    src.read(); src.read()
    with pytest.raises(AudioEnded):
        src.read()


def test_kws_gradients_match_numerical():
    rng = np.random.default_rng(0)
    m = TinyKWS(n_frames=40, n_mels=6, channels=(4, 4, 3), hidden=5, k=3, dropout=0.0, seed=1)
    for layer in m.layers.values():
        layer.W, layer.b = layer.W.astype(np.float64), layer.b.astype(np.float64)
    X, y, w = rng.standard_normal((3, 40, 6)), np.array([1.0, 0.0, 1.0]), np.array([1.0, 0.5, 1.0])
    loss = lambda: bce_with_logits(m.forward(X), y, w)[0]
    _, dz = bce_with_logits(m.forward(X), y, w)
    m.backward(dz.astype(np.float64))
    worst = 0.0
    for name, p in m.params().items():
        g = m.grads()[name]
        for _ in range(5):
            idx = tuple(rng.integers(0, s) for s in p.shape)
            old = p[idx]
            p[idx] = old + 1e-5; lp = loss()
            p[idx] = old - 1e-5; lm = loss()
            p[idx] = old
            num = (lp - lm) / 2e-5
            worst = max(worst, abs(num - g[idx]) / (abs(num) + abs(g[idx]) + 1e-8))
    assert worst < 1e-4


def test_kws_save_load_roundtrip(tmp_path):
    m = TinyKWS(seed=3)
    X = np.random.default_rng(0).standard_normal((4, 148, 40)).astype(np.float32)
    m.save(tmp_path / "m.npz", {"threshold": 0.8, "n_hit": 2})
    m2, meta = TinyKWS.load(tmp_path / "m.npz")
    assert np.allclose(m.predict(X), m2.predict(X), atol=1e-6) and meta["threshold"] == 0.8
    assert 30_000 < m.n_params() < 50_000


def test_decide_requires_consecutive_hits_and_has_refractory():
    p = np.array([0.1, 0.95, 0.1, 0.95, 0.96, 0.97, 0.99, 0.99, 0.1] + [0.99] * 3)
    assert decide(p, 0.9, n_hit=2, refractory=3) == [4, 10]  # pico isolado não conta; só rearma após o refratário
    assert decide(p, 0.9, n_hit=1, refractory=0)[:2] == [1, 3]


class StubModel:
    def __init__(self, prob): self.prob = prob
    def predict(self, X): return np.full(len(X), self.prob, np.float32)


def test_streaming_detector_fires_once_per_phrase_and_gates_silence():
    det = StreamingWakeWord(StubModel(0.99), threshold=0.9, n_hit=2, gate_db=-58.0)
    loud = (0.1 * np.random.default_rng(0).standard_normal(SR)).astype(np.float32)
    fires = sum(det.process_float(loud[i:i + HOP]) for i in range(0, len(loud) - HOP, HOP))
    assert fires == 1  # refratário evita disparos repetidos em 1 s
    det2 = StreamingWakeWord(StubModel(0.99), gate_db=-58.0)
    silence = np.zeros(2 * SR, np.float32)
    assert not any(det2.process_float(silence[i:i + HOP]) for i in range(0, len(silence), HOP))


@pytest.mark.slow
@needs_espeak
def test_wake_training_pipeline_smoke(tmp_path):
    from james.voice import wake_train as wt
    from james.voice.dataset import VoiceDataset

    ds, rng = VoiceDataset(tmp_path), np.random.default_rng(0)
    for x in synth.generate("wake", 24, rng): ds.add("synth_pos", x)
    for x in synth.generate("hard", 16, rng): ds.add("synth_hard", x)
    ds.add("synth_speech", np.concatenate(synth.generate("speech", 6, rng)))
    ds.add("fp", (0.05 * rng.standard_normal(24000)).astype(np.float32))
    cfg = wt.TrainConfig(epochs=3, variants=2, regen_every=3)
    res = wt.train(ds, cfg, log=lambda *_: None)
    assert ds.model_path.exists() and "threshold" in res["meta"]
    det = StreamingWakeWord.load(ds.model_path)
    assert isinstance(det.process_float(np.zeros(HOP, np.float32)), bool)


def test_compose_phrase_never_overflows_window_with_long_cores():
    # regressão: núcleo de 1,3 s + mudança de velocidade estourava a janela de 1,5 s
    from james.voice import wake_train as wt

    rng = np.random.default_rng(0)
    s = wt.Sources()
    for n in (int(0.25 * SR), int(0.9 * SR), int(1.3 * SR)):
        core = (0.1 * rng.standard_normal(n)).astype(np.float32)
        for partial in (False, True):
            for _ in range(60):
                assert wt.compose_phrase(core, s, rng, partial=partial).shape == (WINDOW,)


def test_resample_is_fast_enough_for_training_augmentation():
    import time
    x = np.random.default_rng(0).standard_normal(int(1.2 * SR)).astype(np.float32)
    t = time.time()
    for _ in range(20):
        augment.change_speed(x, 1.07)
    assert (time.time() - t) / 20 < 0.05
