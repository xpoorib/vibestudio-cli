"""Audio analysis and normalization (EBU R128 loudness via ffmpeg loudnorm)."""

from __future__ import annotations

import re
from pathlib import Path

from vibestudio.core.ffmpeg import FFmpegRunner
from vibestudio.core.errors import InputError
from vibestudio.core.logs import get_logger
from vibestudio.core.media import probe
from vibestudio.core.utils import safe_output_path
from vibestudio.rendering import stages as st

log = get_logger("vibestudio.audio")


def analyze_loudness(path: str | Path) -> dict:
    """Measure integrated loudness (LUFS), true peak and LRA."""
    p = Path(path)
    if not p.is_file():
        raise InputError(f"Audio file not found: {p}")
    info = probe(p)
    if not info.has_audio:
        raise InputError(f"No audio stream in {p.name}")
    runner = FFmpegRunner()
    res = runner.run(st.measure_loudnorm_args(str(p)), capture_progress=False)
    m = st.parse_loudnorm_measurement(res.stderr_tail)
    if not m:
        raise InputError(f"Could not measure loudness of {p.name}")
    return {
        "file": str(p),
        "integrated_lufs": float(m["input_i"]),
        "true_peak_dbtp": float(m["input_tp"]),
        "lra_lu": float(m["input_lra"]),
        "threshold_lufs": float(m["input_thresh"]),
        "target_offset": float(m["target_offset"]),
    }


def normalize(path: str | Path, output: str | Path, *,
              target_i: float = -16.0, force: bool = False,
              two_pass: bool = True) -> dict:
    """EBU R128 normalization into a new file (never overwrites input)."""
    p = Path(path)
    out = safe_output_path(output, force)
    runner = FFmpegRunner()
    measured = None
    if two_pass:
        res = runner.run(st.measure_loudnorm_args(str(p)), capture_progress=False)
        measured = st.parse_loudnorm_measurement(res.stderr_tail)
    af = st.loudnorm_filter(target_i, measured)
    args = ["-i", str(p), "-af", af, "-c:a", "pcm_s16le", "-ar", "48000",
            str(out)]
    runner.run(args, capture_progress=False)
    return {"output": str(out), "target_lufs": target_i,
            "measured": measured, "filter": af}


def audio_fade(path: str | Path, output: str | Path, *, fade_in: float,
               fade_out: float, force: bool = False) -> Path:
    p = Path(path)
    out = safe_output_path(output, force)
    info = probe(p)
    filters = []
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if fade_out > 0:
        st_time = max(0.0, info.duration - fade_out)
        filters.append(f"afade=t=out:st={st_time:.3f}:d={fade_out:.3f}")
    if not filters:
        raise InputError("fade_in and fade_out cannot both be 0")
    runner = FFmpegRunner()
    runner.run(["-i", str(p), "-af", ",".join(filters), "-c:a", "pcm_s16le",
                str(out)], capture_progress=False)
    return out


def extract_audio(video: str | Path, output: str | Path, *,
                  format: str = "wav", force: bool = False) -> Path:
    p = Path(video)
    out = safe_output_path(output, force)
    info = probe(p)
    if not info.has_audio:
        raise InputError(f"No audio stream in {p.name}")
    runner = FFmpegRunner()
    if format == "wav":
        args = ["-i", str(p), "-vn", "-c:a", "pcm_s16le", "-ar", "48000", str(out)]
    elif format == "mp3":
        args = ["-i", str(p), "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(out)]
    elif format == "aac":
        args = ["-i", str(p), "-vn", "-c:a", "aac", "-b:a", "192k", str(out)]
    elif format == "flac":
        args = ["-i", str(p), "-vn", "-c:a", "flac", str(out)]
    else:
        raise InputError(f"Unsupported audio format {format!r} (wav|mp3|aac|flac)")
    runner.run(args, capture_progress=False)
    return out
