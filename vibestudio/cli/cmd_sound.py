"""`vibe sound` - VibeSound engine (Adobe Audition counterpart).

Real audio DSP through FFmpeg: denoise, EQ, compressor, silence trim,
pitch/speed, mixdown, tone/noise generation, waveform images, loudness stats.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from vibestudio.cli.helpers import ok
from vibestudio.core.errors import UsageError
from vibestudio.core.media import probe


def register(sub) -> None:
    p = sub.add_parser("sound", help="VibeSound audio DSP (Audition-style)")
    s = p.add_subparsers(dest="sound_cmd", required=True)

    ps = s.add_parser("denoise", help="spectral noise reduction (afftdn)")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--amount", type=float, default=18.0,
                    help="reduction strength in dB (default 18)")
    ps.add_argument("--floor", type=float, default=-42.0)
    ps.add_argument("--no-track", action="store_true")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_denoise)

    ps = s.add_parser("eq", help="bass/treble/parametric EQ")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--bass", type=float, default=0.0, help="shelf gain dB")
    ps.add_argument("--treble", type=float, default=0.0, help="shelf gain dB")
    ps.add_argument("--bands", default=None,
                    help='JSON bands [{"type":"peak","f":1000,"g":-3,"q":1}]')
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_eq)

    ps = s.add_parser("compress", help="dynamic range compression")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--threshold", type=float, default=-18.0)
    ps.add_argument("--ratio", type=float, default=4.0)
    ps.add_argument("--attack", type=float, default=20.0)
    ps.add_argument("--release", type=float, default=250.0)
    ps.add_argument("--makeup", type=float, default=0.0)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_compress)

    ps = s.add_parser("trim-silence", help="strip leading/trailing silence")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--threshold", type=float, default=-45.0)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_trim)

    ps = s.add_parser("pitch", help="pitch shift, duration preserved")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--semitones", type=float, required=True)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_pitch)

    ps = s.add_parser("speed", help="time stretch without pitch change")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--factor", type=float, required=True)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_speed)

    ps = s.add_parser("mix", help="mixdown multiple files into one")
    ps.add_argument("files", nargs="+")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--levels", default=None, help="comma list of gains, e.g. 1,0.5")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_mix)

    ps = s.add_parser("generate", help="generate tone | noise | silence | sweep")
    ps.add_argument("output", nargs="?", default=None)
    ps.add_argument("--type", default="tone", choices=["tone", "noise", "silence", "sweep"])
    ps.add_argument("--freq", type=float, default=440.0)
    ps.add_argument("--duration", type=float, default=5.0)
    ps.add_argument("--amplitude", type=float, default=0.6)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_generate)

    ps = s.add_parser("waveform", help="render waveform / spectrogram image")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--mode", default="waveform", choices=["waveform", "spectrogram"])
    ps.add_argument("--size", default="1600x320")
    ps.add_argument("--color", default="#22D3EE")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_waveform)

    ps = s.add_parser("stats", help="measure volume / loudness (real analysis)")
    ps.add_argument("src")
    ps.add_argument("--json", action="store_true", dest="as_json")
    ps.set_defaults(func=cmd_stats)


def _validate_audio_output(args, out: Path) -> None:
    info = probe(out)
    if not info.audio:
        raise UsageError(f"Output has no audio stream: {out}")


def cmd_denoise(args) -> int:
    from vibestudio.sound.dsp import denoise
    out = denoise(args.src, args.output, amount_db=args.amount,
                  noise_floor_db=args.floor, track=not args.no_track,
                  force=args.force)
    _validate_audio_output(args, out)
    ok(f"Denoised -> {out}")
    return 0


def cmd_eq(args) -> int:
    from vibestudio.sound.dsp import eq
    bands = json.loads(args.bands) if args.bands else None
    if bands is not None and not isinstance(bands, list):
        raise UsageError("--bands must be a JSON list")
    out = eq(args.src, args.output, bands=bands, bass_gain_db=args.bass,
             treble_gain_db=args.treble, force=args.force)
    _validate_audio_output(args, out)
    ok(f"EQ applied -> {out}")
    return 0


def cmd_compress(args) -> int:
    from vibestudio.sound.dsp import compress
    out = compress(args.src, args.output, threshold_db=args.threshold,
                   ratio=args.ratio, attack_ms=args.attack,
                   release_ms=args.release, makeup_gain_db=args.makeup,
                   force=args.force)
    _validate_audio_output(args, out)
    ok(f"Compressed -> {out}")
    return 0


def cmd_trim(args) -> int:
    from vibestudio.sound.dsp import trim_silence
    src = probe(args.src)
    out = trim_silence(args.src, args.output, threshold_db=args.threshold,
                       force=args.force)
    _validate_audio_output(args, out)
    new = probe(out)
    ok(f"Trimmed silence -> {out} "
       f"({src.duration:.2f}s -> {new.duration:.2f}s)")
    return 0


def cmd_pitch(args) -> int:
    from vibestudio.sound.dsp import pitch
    out = pitch(args.src, args.output, semitones=args.semitones,
                force=args.force)
    _validate_audio_output(args, out)
    ok(f"Pitched {args.semitones:+g} semitones -> {out}")
    return 0


def cmd_speed(args) -> int:
    from vibestudio.sound.dsp import speed
    out = speed(args.src, args.output, factor=args.factor, force=args.force)
    _validate_audio_output(args, out)
    ok(f"Speed x{args.factor:g} -> {out}")
    return 0


def cmd_mix(args) -> int:
    from vibestudio.sound.dsp import mix
    levels = ([float(v) for v in args.levels.split(",")]
              if args.levels else None)
    out = mix(args.files, args.output, levels=levels, force=args.force)
    _validate_audio_output(args, out)
    ok(f"Mixed {len(args.files)} files -> {out}")
    return 0


def cmd_generate(args) -> int:
    from vibestudio.sound.dsp import generate
    if not args.output:
        raise UsageError("generate needs an output path")
    out = generate(args.output, kind=args.type, freq=args.freq,
                   duration=args.duration, amplitude=args.amplitude,
                   force=args.force)
    _validate_audio_output(args, out)
    ok(f"Generated {args.type} -> {out}")
    return 0


def cmd_waveform(args) -> int:
    from vibestudio.sound.waveform import waveform_image
    from vibestudio.core.utils import parse_resolution
    w, h = parse_resolution(args.size)
    out = waveform_image(args.src, args.output, width=w, height=h,
                         color=args.color, mode=args.mode, force=args.force)
    ok(f"Waveform image -> {out}")
    return 0


def cmd_stats(args) -> int:
    from vibestudio.sound.dsp import audio_stats
    st = audio_stats(args.src)
    if args.as_json:
        print(json.dumps(st, indent=2))
        return 0
    ok(f"{st['file']}")
    ok(f"  duration   {st['duration']}s  codec {st['codec']}  "
       f"{st['sample_rate']}Hz  {st['channels']}ch")
    ok(f"  mean vol   {st['mean_volume_db']} dB")
    ok(f"  peak vol   {st['peak_volume_db']} dB")
    ok(f"  loudness   {st['input_loudness_lufs']} LUFS")
    return 0
