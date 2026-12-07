"""VibeSound engine (Adobe Audition counterpart): real audio DSP through
FFmpeg filters - noise reduction, EQ, compression, silence trimming,
pitch/speed, mixing and tone/noise generation. Every operation writes a
real file and is probe-validated by the CLI layer.
"""

from __future__ import annotations

import math
from pathlib import Path

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.ffmpeg import FFmpegRunner
from vibestudio.core.media import probe
from vibestudio.core.utils import safe_output_path

_VALID_EQ_TYPES = ("bass", "treble", "peak", "lowpass", "highpass")


def _require_src(src: str | Path) -> Path:
    p = Path(src).expanduser()
    if not p.is_file():
        raise InputError(f"Audio/video file not found: {p}")
    return p


def _run(runner: FFmpegRunner, args: list[str]) -> None:
    runner.run(args, capture_progress=False)


# --------------------------------------------------------------------- denoise

def denoise(src: str | Path, output: str | Path, *, amount_db: float = 18.0,
            noise_floor_db: float = -42.0, track: bool = True,
            force: bool = False) -> Path:
    """FFT-based spectral denoiser (ffmpeg afftdn)."""
    src = _require_src(src)
    if not -6 <= amount_db <= 40:
        raise UsageError("amount_db must be within [-6, 40]")
    out = safe_output_path(output, force)
    runner = FFmpegRunner()
    tn = "1" if track else "0"
    _run(runner, ["-y", "-i", str(src), "-af",
                  f"afftdn=nr={amount_db:.1f}:nf={noise_floor_db:.1f}:tn={tn}",
                  "-c:a", "pcm_s16le", str(out)])
    return out


# ------------------------------------------------------------------------- eq

def eq(src: str | Path, output: str | Path, *, bands: list[dict] | None = None,
       bass_gain_db: float = 0.0, treble_gain_db: float = 0.0,
       force: bool = False) -> Path:
    """Parametric EQ: convenience bass/treble shelves + explicit bands.

    bands: [{"type": "peak", "f": 1000, "g": -3, "q": 1.0}, ...]
    types: peak | bass | treble | lowpass | highpass
    """
    src = _require_src(src)
    filters: list[str] = []
    if bass_gain_db:
        filters.append(f"bass=g={bass_gain_db:+.1f}:f=110:w=0.6")
    if treble_gain_db:
        filters.append(f"treble=g={treble_gain_db:+.1f}:f=9000:w=0.6")
    for b in bands or []:
        btype = b.get("type", "peak")
        if btype not in _VALID_EQ_TYPES:
            raise UsageError(f"EQ band type {btype!r} not supported "
                             f"(use one of {', '.join(_VALID_EQ_TYPES)})")
        f = float(b.get("f", 1000))
        if not 10 <= f <= 22050:
            raise UsageError(f"EQ frequency {f} out of range")
        if btype in ("peak",):
            filters.append(f"equalizer=f={f:.0f}:t=q:w={b.get('q', 1.0)}:"
                           f"g={float(b.get('g', 0)):+.1f}")
        elif btype in ("bass", "treble"):
            filters.append(f"{btype}=g={float(b.get('g', 0)):+.1f}:f={f:.0f}")
        else:
            filters.append(f"{btype}=f={f:.0f}:t=q:w=1")
    if not filters:
        raise UsageError("No EQ bands given (use --bass/--treble/--bands)")
    out = safe_output_path(output, force)
    _run(FFmpegRunner(), ["-y", "-i", str(src), "-af", ",".join(filters),
                          "-c:a", "pcm_s16le", str(out)])
    return out


# ------------------------------------------------------------------ compressor

def compress(src: str | Path, output: str | Path, *, threshold_db: float = -18.0,
             ratio: float = 4.0, attack_ms: float = 20.0, release_ms: float = 250.0,
             makeup_gain_db: float = 0.0, force: bool = False) -> Path:
    """Dynamic range compression (ffmpeg acompressor)."""
    src = _require_src(src)
    if not 1 <= ratio <= 20:
        raise UsageError("ratio must be within [1, 20]")
    out = safe_output_path(output, force)
    af = (f"acompressor=threshold={threshold_db:.1f}dB:ratio={ratio:.1f}:"
          f"attack={attack_ms:.0f}:release={release_ms:.0f}:"
          f"makeup={makeup_gain_db:.1f}")
    _run(FFmpegRunner(), ["-y", "-i", str(src), "-af", af,
                          "-c:a", "pcm_s16le", str(out)])
    return out


# --------------------------------------------------------------- trim silence

def trim_silence(src: str | Path, output: str | Path, *,
                 threshold_db: float = -45.0, force: bool = False) -> Path:
    """Strip leading and trailing silence (peak detection)."""
    src = _require_src(src)
    out = safe_output_path(output, force)
    th = f"{threshold_db:.1f}dB"
    head = (f"silenceremove=start_periods=1:start_threshold={th}:"
            f"detection=peak")
    # tail: reverse -> strip head -> reverse
    tail = (f"areverse,silenceremove=start_periods=1:start_threshold={th}:"
            f"detection=peak,areverse")
    _run(FFmpegRunner(), ["-y", "-i", str(src), "-af",
                          f"{head},{tail}", "-c:a", "pcm_s16le", str(out)])
    return out


# --------------------------------------------------------------- pitch / speed

def pitch(src: str | Path, output: str | Path, *, semitones: float = 0.0,
          force: bool = False) -> Path:
    """Shift pitch by semitones while keeping the original duration."""
    src = _require_src(src)
    if semitones == 0:
        raise UsageError("semitones must be non-zero (e.g. --semitones 2)")
    if abs(semitones) > 12:
        raise UsageError("semitones must be within [-12, 12]")
    info = probe(src)
    rate = info.audio.sample_rate if (info.audio and info.audio.sample_rate) else 44100
    factor = 2.0 ** (semitones / 12.0)
    new_rate = int(round(rate * factor))
    # asetrate changes pitch AND duration; compensate with atempo=1/factor
    af = (f"asetrate={new_rate},aresample={rate},atempo={1.0 / factor:.6f}")
    out = safe_output_path(output, force)
    _run(FFmpegRunner(), ["-y", "-i", str(src), "-af", af,
                          "-c:a", "pcm_s16le", str(out)])
    return out


def speed(src: str | Path, output: str | Path, *, factor: float = 1.0,
          force: bool = False) -> Path:
    """Time-stretch without pitch change (atempo chain, 0.25..4)."""
    src = _require_src(src)
    if not 0.25 <= factor <= 4:
        raise UsageError("factor must be within [0.25, 4]")
    # atempo handles [0.5, 2] per stage; chain for wider factors
    stages: list[str] = []
    remaining = factor
    while remaining > 2.0 and remaining / 2.0 >= 0.5:
        stages.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        stages.append("atempo=0.5")
        remaining *= 2.0
    stages.append(f"atempo={remaining:.6f}")
    out = safe_output_path(output, force)
    _run(FFmpegRunner(), ["-y", "-i", str(src), "-af", ",".join(stages),
                          "-c:a", "pcm_s16le", str(out)])
    return out


# ------------------------------------------------------------------------ mix

def mix(files: list[str | Path], output: str | Path, *,
        levels: list[float] | None = None, force: bool = False) -> Path:
    """Mixdown several audio files into one (amix with per-file volume)."""
    paths = [_require_src(f) for f in files]
    if len(paths) < 2:
        raise UsageError("mix needs at least two input files")
    if levels is None:
        levels = [1.0] * len(paths)
    if len(levels) != len(paths):
        raise UsageError("--levels count must match input count")
    runner = FFmpegRunner()
    args: list[str] = ["-y"]
    for p in paths:
        args += ["-i", str(p)]
    chains = [f"[{i}:a]volume={l:.4f}[a{i}]" for i, l in enumerate(levels)]
    mix_in = "".join(f"[a{i}]" for i in range(len(paths)))
    filter_complex = ";".join(chains) + (
        f";{mix_in}amix=inputs={len(paths)}:duration=longest:normalize=0[out]")
    args += ["-filter_complex", filter_complex, "-map", "[out]",
             "-c:a", "pcm_s16le", str(safe_output_path(output, force))]
    _run(runner, args)
    return Path(output)


# ------------------------------------------------------------------- generate

def generate(output: str | Path, *, kind: str = "tone", freq: float = 440.0,
             duration: float = 5.0, amplitude: float = 0.6,
             force: bool = False) -> Path:
    """Generate a tone / white noise / silence / sweep as WAV."""
    if duration <= 0 or duration > 3600:
        raise UsageError("duration must be within (0, 3600] seconds")
    if kind == "tone":
        if not 1 <= freq <= 20000:
            raise UsageError("frequency must be within [1, 20000] Hz")
        src = f"sine=frequency={freq:g}:duration={duration:g}"
    elif kind == "noise":
        src = f"anoisesrc=colour=white:amplitude={amplitude:g}:duration={duration:g}"
    elif kind == "silence":
        src = f"anullsrc=r=44100:cl=stereo:d={duration:g}"
    elif kind == "sweep":
        src = (f"sine=frequency={freq:g}:duration={duration:g},"
               f" vibrato=f=0.5:d=0.9")  # simple audible sweep-ish effect
    else:
        raise UsageError("kind must be tone|noise|silence|sweep")
    out = safe_output_path(output, force)
    _run(FFmpegRunner(), ["-y", "-f", "lavfi", "-i", src,
                          "-c:a", "pcm_s16le", str(out)])
    return out


# ---------------------------------------------------------------------- stats

def audio_stats(src: str | Path) -> dict:
    """Real measurement: volumedetect + EBU R128 loudness (from stderr)."""
    import re
    src = _require_src(src)
    runner = FFmpegRunner()
    proc = runner.run(["-loglevel", "info", "-i", str(src),
                       "-af", "volumedetect", "-f", "null", "-"],
                      capture_progress=False)
    text = proc.stderr_tail or ""
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", text)
    peak = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
    from vibestudio.rendering.stages import measure_loudnorm_args
    proc2 = runner.run(measure_loudnorm_args(str(src)),
                       capture_progress=False)
    from vibestudio.rendering.stages import parse_loudnorm_measurement
    measured = parse_loudnorm_measurement(proc2.stderr_tail or "") or {}
    info = probe(src)
    return {
        "file": str(src),
        "duration": round(info.duration, 3) if info.duration else None,
        "codec": info.audio.codec if info.audio else None,
        "sample_rate": info.audio.sample_rate if info.audio else None,
        "channels": info.audio.channels if info.audio else None,
        "mean_volume_db": float(mean.group(1)) if mean else None,
        "peak_volume_db": float(peak.group(1)) if peak else None,
        "input_loudness_lufs": (float(measured["input_i"])
                                if "input_i" in measured else None),
    }
