"""Scene detection via FFmpeg's scene-change metadata (real analysis)."""

from __future__ import annotations

import re
from pathlib import Path

from vibestudio.core.ffmpeg import FFmpegRunner
from vibestudio.core.logs import get_logger
from vibestudio.core.media import probe
from vibestudio.core.errors import InputError

log = get_logger("vibestudio.scenes")


def detect_scenes(path: str | Path, threshold: float = 0.3) -> list[dict]:
    """Return scene cut points [{time, score}] using ffmpeg select/showinfo."""
    p = Path(path)
    if not p.is_file():
        raise InputError(f"Media file not found: {p}")
    if threshold <= 0 or threshold >= 1:
        raise ValueError("threshold must be within (0, 1)")
    runner = FFmpegRunner()
    args = ["-loglevel", "info", "-i", str(p), "-vf",
            f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"]
    res = runner.run(args, capture_progress=False, log_stderr=False)
    cuts = []
    for line in res.stderr_tail.splitlines():
        m = re.search(r"showinfo.*n:\s*\d+.*pts_time:([\d.]+)", line)
        if m:
            cuts.append({"time": float(m.group(1)), "score": threshold})
    info = probe(p)
    scenes = []
    prev = 0.0
    for c in cuts + [{"time": info.duration}]:
        if c["time"] - prev > 0.2:
            scenes.append({"start": round(prev, 3), "end": round(c["time"], 3)})
            prev = c["time"]
    return scenes
