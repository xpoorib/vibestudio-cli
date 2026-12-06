"""Proxy media generation: fast, small working copies for smooth editing."""

from __future__ import annotations

from pathlib import Path

from vibestudio.core.ffmpeg import FFmpegRunner
from vibestudio.core.logs import get_logger
from vibestudio.core.media import probe
from vibestudio.core.errors import InputError
from vibestudio.core.utils import even, safe_output_path

log = get_logger("vibestudio.proxy")


def generate_proxy(path: str | Path, output: str | Path, *, min_side: int = 540,
                   force: bool = False) -> dict:
    """Create a low-resolution proxy copy (H.264, fast preset)."""
    p = Path(path)
    if not p.is_file():
        raise InputError(f"Media file not found: {p}")
    info = probe(p)
    if not info.has_video:
        raise InputError(f"Cannot proxy audio-only file: {p}")
    out = safe_output_path(output, force)
    w, h = info.width, info.height
    scale = min_side / min(w, h)
    if scale >= 1.0:
        tw, th = w, h
    else:
        tw, th = even(w * scale), even(h * scale)
    runner = FFmpegRunner()
    args = ["-i", str(p), "-vf", f"scale={tw}:{th}:flags=fast_bilinear",
            "-c:v", "libx264", "-crf", "26", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-an", str(out)]
    runner.run(args, total_duration=info.duration,
               progress=lambda f, pr: None)
    return {"proxy": str(out), "resolution": [tw, th], "source": str(p)}
