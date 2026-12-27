"""james-voice: gravação, treino, testes e o assistente por voz."""
from __future__ import annotations

import argparse
import shutil
import sys
import time

import numpy as np

from ..config import Config
from . import synth as synth_mod
from .audio import SAMPLE_RATE, ArraySource, AudioEnded, AudioError, MicStream, list_input_devices, load_audio
from .dataset import KINDS, VoiceDataset


def _source(args, cfg):
    if getattr(args, "file", None):
        return ArraySource(load_audio(args.file), tail_s=3.0)
    return MicStream(device=cfg.get("voice.device") or None)


def cmd_doctor(args, cfg) -> int:
    ds = VoiceDataset()
    def line(ok, name, hint=""):
        print(f"  {'✓' if ok else '✗'} {name}" + (f"   → {hint}" if hint and not ok else ""))
    print("Verificação do ambiente de voz:")
    line(True, f"numpy {np.__version__}")
    line(shutil.which("parecord") or shutil.which("arecord"), "captura de áudio (parecord/arecord)",
         "sudo apt install pulseaudio-utils alsa-utils")
    line(shutil.which("paplay") or shutil.which("aplay"), "reprodução (paplay/aplay)", "sudo apt install pulseaudio-utils")
    line(synth_mod.available(), "espeak-ng (voz sintética p/ dados de treino)", "sudo apt install espeak-ng")
    try:
        import faster_whisper  # noqa: F401
        line(True, "faster-whisper")
    except ImportError:
        line(False, "faster-whisper", 'pip install -e ".[stt]"')
    try:
        import piper  # noqa: F401
        line(True, "piper-tts")
    except ImportError:
        line(False, "piper-tts", 'pip install -e ".[tts]"')
    from .tts import voice_files, VOICES
    line(all(voice_files(l)[0].exists() for l in VOICES), "vozes do Piper baixadas", "james-voice setup-tts")
    line(ds.model_path.exists(), "modelo de wake word treinado", "james-voice record wake && james-voice train")
    print("\nDados gravados:")
    for kind, n in ds.counts().items():
        print(f"  {kind:<13} {n:>4} arquivos   {KINDS[kind]}")
    return 0


def cmd_record(args, cfg) -> int:
    from .record import Recorder

    ds = VoiceDataset()
    try:
        with MicStream(device=cfg.get("voice.device") or None) as mic:
            rec = Recorder(ds, mic)
            what = args.what
            if what == "wake":
                rec.wake(args.n or 100)
            elif what == "hard":
                rec.hard(args.n or 3)
            elif what == "speech":
                rec.speech(args.minutes)
            elif what == "noise":
                rec.noise(args.seconds)
            elif what == "commands":
                rec.commands(args.n or 24)
            elif what == "all":
                rec.wake(args.n or 100); rec.hard(3); rec.speech(args.minutes); rec.noise(args.seconds)
    except AudioError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nInterrompido (o que já foi gravado está salvo).")
    return 0


def cmd_synth(args, cfg) -> int:
    if not synth_mod.available():
        print("✗ Instale o espeak-ng: sudo apt install espeak-ng", file=sys.stderr)
        return 2
    ds, rng = VoiceDataset(), np.random.default_rng(args.seed)
    for kind, n, dest in (("wake", args.pos, "synth_pos"), ("hard", args.hard, "synth_hard")):
        print(f"Gerando {n} amostras sintéticas ({dest})...")
        for x in synth_mod.generate(kind, n, rng):
            ds.add(dest, x, {"synthetic": True})
    for _ in range(args.speech):
        parts = synth_mod.generate("speech", 8, rng)
        ds.add("synth_speech", np.concatenate([np.concatenate([p, np.zeros(4000, np.float32)]) for p in parts]),
               {"synthetic": True})
    print("Pronto.", ds.counts())
    return 0


def cmd_train(args, cfg) -> int:
    from . import wake_train as wt

    tc = wt.TrainConfig(epochs=args.epochs, target_fa_per_hour=args.target_fa, variants=args.variants)
    try:
        res = wt.train(VoiceDataset(), tc)
    except RuntimeError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    print(wt.format_report(res, tc))
    print(f"Modelo salvo em {VoiceDataset().model_path}")
    return 0


def _load_wake(args, cfg):
    from .wakeword import StreamingWakeWord

    ds = VoiceDataset()
    if not ds.model_path.exists():
        raise SystemExit("✗ Sem modelo de wake word. Rode: james-voice record wake && james-voice train")
    return StreamingWakeWord.load(ds.model_path, threshold=args.threshold or None)


def cmd_mine(args, cfg) -> int:
    """Caça falsos acionamentos: fale normalmente (NÃO diga 'Hey James'); cada disparo vira exemplo negativo."""
    wake, ds, saved = _load_wake(args, cfg), VoiceDataset(), 0
    print(f"Por {args.minutes:g} min: converse, veja vídeos, ouça música, digite. NÃO diga 'Hey James'.\n"
          "Cada vez que o James 'acordar' sozinho, o áudio é guardado como negativo. Ctrl+C encerra.")
    end = time.time() + args.minutes * 60
    try:
        with _source(args, cfg) as src:
            while time.time() < end:
                try:
                    fired = wake.process_float(src.read())
                except AudioEnded:
                    break
                if fired:
                    ds.add("fp", wake.window, {"prob": round(wake.last_prob, 3)})
                    saved += 1
                    print(f"  falso acionamento #{saved} (prob {wake.last_prob:.2f}) guardado")
    except (AudioError, KeyboardInterrupt) as e:
        print(f"\n{e}" if isinstance(e, AudioError) else "")
    print(f"\n{saved} falsos acionamentos guardados. Retreine: james-voice train")
    return 0


def cmd_listen(args, cfg) -> int:
    """Teste ao vivo: mostra a probabilidade de 'Hey James' em tempo real."""
    wake = _load_wake(args, cfg)
    print(f"Limiar {wake.threshold}, {wake.n_hit} janelas seguidas. Fale perto/longe, tente frases parecidas. Ctrl+C sai.")
    try:
        with _source(args, cfg) as src:
            while True:
                try:
                    fired = wake.process_float(src.read())
                except AudioEnded:
                    break
                bar = "█" * int(wake.last_prob * 30)
                print(f"\r{wake.last_prob:5.2f} {bar:<30}" + ("  ▶ HEY JAMES!" if fired else " " * 14), end="", flush=True)
                if fired:
                    print()
    except (AudioError, KeyboardInterrupt) as e:
        print(f"\n{e}" if isinstance(e, AudioError) else "")
    return 0


def _load_stt(stt) -> None:
    """Carrega o modelo; em caso de falha de download, explica em vez de mostrar um traceback."""
    from .stt import ModelDownloadError

    try:
        stt.load()
        stt.warmup()
    except ModelDownloadError as e:
        raise SystemExit(f"✗ {e}")


def _build_stt(cfg, assistant=None):
    from .stt import FasterWhisperSTT, command_bias
    from ..skills.base import REGISTRY
    from ..skills import load_builtin

    load_builtin()
    prompt, hot = command_bias(REGISTRY, assistant.ctx.adapter if assistant else None)
    c = cfg.get("voice.stt")
    stt = FasterWhisperSTT(c["model"], c["compute_type"], c["cpu_threads"], c["language"], c["beam_size"], prompt, hot,
                           c.get("chunk_length") or None)
    if not stt.available:
        raise SystemExit('✗ Instale o reconhecimento de fala: pip install -e ".[stt]"')
    return stt


def cmd_transcribe(args, cfg) -> int:
    from .audio import float_to_pcm16
    from .vad import Endpointer

    stt = _build_stt(cfg)
    print("Carregando modelo (na 1ª vez baixa os arquivos)...")
    _load_stt(stt)
    print(f"Modelo '{stt.model_name}' pronto ({stt.cpu_threads} threads). Fale um comando...")
    with _source(args, cfg) as src:
        ep, result = Endpointer(), None
        while result is None:
            result = ep.feed(src.read())
    t0 = time.time()
    text = stt.transcribe(float_to_pcm16(result.audio))
    print(f'"{text}"   ({time.time() - t0:.1f}s para {len(result.audio) / SAMPLE_RATE:.1f}s de áudio)')
    return 0


def cmd_stt_eval(args, cfg) -> int:
    from .stt import evaluate_on_index

    stt = _build_stt(cfg)
    rows = evaluate_on_index(stt, VoiceDataset().root)
    if not rows:
        print("Sem gravações de comandos. Rode: james-voice record commands")
        return 1
    for r in rows:
        print(f"  WER {r['wer']:.2f} | ref: {r['ref']} | ouvi: {r['hyp']}")
    print(f"\nWER médio: {sum(r['wer'] for r in rows) / len(rows):.3f}  ({len(rows)} frases)")
    return 0


def cmd_config(args, cfg) -> int:
    from ..config import init_config

    path, created = init_config(args.config)
    print(("Criei " if created else "Já existe: ") + str(path))
    return 0


def cmd_bench_stt(args, cfg) -> int:
    import json
    from .stt import FasterWhisperSTT, bench_models, command_bias
    from ..skills import load_builtin
    from ..skills.base import REGISTRY

    load_builtin()
    ds = VoiceDataset()
    rows = []
    for line in (ds.root / "index.jsonl").read_text(encoding="utf-8").splitlines() if (ds.root / "index.jsonl").exists() else []:
        meta = json.loads(line)
        if meta.get("kind") == "cmd" and meta.get("ref"):
            rows.append((load_audio(ds.root / meta["file"]), meta["ref"]))
    if not rows:
        print("Sem gravações de comandos. Rode: james-voice record commands")
        return 1
    prompt, hot = command_bias(REGISTRY)
    c = cfg.get("voice.stt")
    language = args.language or c["language"]
    chunk = args.chunk_length or c.get("chunk_length") or None
    make = lambda name: FasterWhisperSTT(name, c["compute_type"], c["cpu_threads"], language, c["beam_size"], prompt, hot, chunk)
    print(f"Comparando {args.models} em {len(rows)} frases suas (idioma={language}"
          f"{f', janela={chunk}s [experimental]' if chunk else ''}; na 1ª vez cada modelo é baixado)...")
    for r in bench_models(args.models, make, rows):
        if "error" in r:
            print(f"  {r['model']:<8} indisponível: {r['error']}")
        else:
            fmt = lambda v, n: f"{v:.2f} ({n} frases)" if v is not None else "-"
            print(f"  {r['model']:<8} {r['seconds']:.2f} s/frase   erro geral {r['wer']:.2f}   "
                  f"português {fmt(r['wer_pt'], r['n_pt'])}   inglês {fmt(r['wer_en'], r['n_en'])}")
    print("Escolha o modelo mais rápido com WER aceitável e ponha em [voice.stt] model no config.toml.")
    return 0


def cmd_setup_tts(args, cfg) -> int:
    from .tts import download_voices

    download_voices(("pt", "en"))
    print('Vozes prontas. Instale o motor: pip install -e ".[tts]"  e teste: james-voice say "olá, eu sou o James"')
    return 0


def cmd_say(args, cfg) -> int:
    from .tts import make_tts

    tts = make_tts(cfg.get("voice.tts.engine", "auto"))
    if tts is None:
        print("✗ Nenhum TTS disponível (veja: james-voice doctor)", file=sys.stderr)
        return 2
    tts.speak(" ".join(args.text), args.lang)
    tts.wait()
    return 0


def cmd_run(args, cfg) -> int:
    from ..bootstrap import build_assistant
    from .loop import VoiceLoop
    from .vad import Endpointer
    from .tts import make_tts

    wake = _load_wake(args, cfg)
    assistant = build_assistant(cfg)
    stt = _build_stt(cfg, assistant)
    print("Carregando modelo de fala...")
    _load_stt(stt)
    tts = None if args.mute else make_tts(cfg.get("voice.tts.engine", "auto"))
    if tts is None and not args.mute:
        print("(sem TTS: seguindo só com texto; veja james-voice doctor)")
    try:
        VoiceLoop(assistant, _source(args, cfg), wake, stt, tts, dataset=VoiceDataset(),
                  beep_enabled=cfg.get("voice.beep", True), barge_in=cfg.get("voice.barge_in", True),
                  endpointer_factory=lambda: Endpointer(end_silence_ms=int(cfg.get("voice.end_silence_ms", 1500)),
                                                        max_s=float(cfg.get("voice.max_command_s", 30)))).run()
    except (AudioError, KeyboardInterrupt) as e:
        print(f"\n{e}" if isinstance(e, AudioError) else "\nAté logo!")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="james-voice", description="Voz do James: gravar, treinar e conversar")
    ap.add_argument("--config")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="verifica dependências e dados").set_defaults(fn=cmd_doctor)
    sub.add_parser("devices", help="lista microfones").set_defaults(fn=lambda a, c: print(list_input_devices()) or 0)

    r = sub.add_parser("record", help="grava seus dados")
    r.add_argument("what", choices=["wake", "hard", "speech", "noise", "commands", "all"])
    r.add_argument("--n", type=int, default=0, help="nº de gravações (wake: 100; hard: repetições; commands: frases)")
    r.add_argument("--minutes", type=float, default=5.0)
    r.add_argument("--seconds", type=float, default=30.0)
    r.set_defaults(fn=cmd_record)

    s = sub.add_parser("synth", help="gera dados sintéticos (espeak-ng)")
    s.add_argument("--pos", type=int, default=150)
    s.add_argument("--hard", type=int, default=120)
    s.add_argument("--speech", type=int, default=8)
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_synth)

    t = sub.add_parser("train", help="treina o wake word")
    t.add_argument("--epochs", type=int, default=24)
    t.add_argument("--variants", type=int, default=8)
    t.add_argument("--target-fa", type=float, default=1.0, help="falsos acionamentos/hora aceitos")
    t.set_defaults(fn=cmd_train)

    for name, fn, h in (("listen", cmd_listen, "testa o wake word ao vivo"), ("run", cmd_run, "assistente por voz completo"),
                        ("mine", cmd_mine, "coleta falsos acionamentos como negativos")):
        p = sub.add_parser(name, help=h)
        p.add_argument("--file", help="usa um WAV no lugar do microfone")
        p.add_argument("--threshold", type=float, default=0.0)
        if name == "mine":
            p.add_argument("--minutes", type=float, default=10.0)
        if name == "run":
            p.add_argument("--mute", action="store_true", help="não fala as respostas")
        p.set_defaults(fn=fn)

    tr = sub.add_parser("transcribe", help="grava um comando e mostra a transcrição")
    tr.add_argument("--file")
    tr.set_defaults(fn=cmd_transcribe)
    sub.add_parser("stt-eval", help="mede o WER nas suas gravações de comandos").set_defaults(fn=cmd_stt_eval)
    sub.add_parser("config", help="cria o config.toml e mostra onde ele fica").set_defaults(fn=cmd_config)
    b = sub.add_parser("bench-stt", help="compara modelos do Whisper no seu microfone (tempo x erro)")
    b.add_argument("--models", nargs="+", default=["base", "small"])
    b.add_argument("--language", choices=["pt", "en", "auto"], help="idioma forçado (auto detecta por frase, mais lento)")
    b.add_argument("--chunk-length", type=int, default=0, help="EXPERIMENTAL: janela em segundos (ex.: 10); 0 = padrão")
    b.set_defaults(fn=cmd_bench_stt)
    sub.add_parser("setup-tts", help="baixa as vozes do Piper").set_defaults(fn=cmd_setup_tts)
    sy = sub.add_parser("say", help="fala um texto")
    sy.add_argument("text", nargs="+")
    sy.add_argument("--lang", default="pt", choices=["pt", "en"])
    sy.set_defaults(fn=cmd_say)

    args = ap.parse_args(argv)
    return args.fn(args, Config.load(args.config))


if __name__ == "__main__":
    raise SystemExit(main())
