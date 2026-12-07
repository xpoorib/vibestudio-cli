"""Waveform and spectrogram image rendering (VibeSound)."""

from __future__ import annotations

from pathlib import Path

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.utils import safe_output_path


def waveform_image(src: str | Path, output: str | Path, *,
                   width: int = 1600, height: int = 320,
                   color: str = "#22D3EE", mode: str = "waveform",
                   force: bool = False) -> Path:
    """Render a real waveform (showwavespic) or spectrogram (showspectrumpic)."""
    from vibestudio.core.ffmpeg import FFmpegRunner
    from vibestudio.core.media import probe

    p = Path(src).expanduser()
    if not p.is_file():
        raise InputError(f"Audio file not found: {p}")
    info = probe(p)
    if not info.audio:
        raise InputError(f"No audio stream in {p.name}")
    if width < 64 or width > 8192 or height < 64 or height > 4096:
        raise UsageError("size must be 64..8192 x 64..4096")
    out = safe_output_path(output, force)
    if mode == "waveform":
        # showwavespic is a source-only filter: it must go through
        # -filter_complex, not -af (FFmpeg 9 otherwise drops the stream)
        fc = f"showwavespic=s={width}x{height}:colors={color}"
        args = ["-filter_complex", fc, "-frames:v", "1", str(out)]
    elif mode == "spectrogram":
        # also a source-only filter: same -filter_complex handling
        f = f"showspectrumpic=s={width}x{height}:legend=1"
        args = ["-filter_complex", f, "-frames:v", "1", str(out)]
    else:
        raise UsageError("mode must be waveform|spectrogram")
    FFmpegRunner().run(["-y", "-i", str(p)] + args, capture_progress=False)
    return out
