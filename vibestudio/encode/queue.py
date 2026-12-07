"""VibeEncode engine (Adobe Media Encoder counterpart): preset-driven
batch transcoding of standalone files through FFmpeg. Every job is a real
encode whose output is re-probed afterwards.

Presets target the common creator outputs (Instagram Reel, YouTube, webm,
gif, audio-only, ProRes). Files are transcoded sequentially with progress;
results are written to a JSON report next to the output folder.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.media import probe
from vibestudio.core.utils import safe_output_path

ENCODER_PRESETS: dict[str, dict] = {
    "reel1080": {
        "description": "Instagram Reel 1080x1920 h264 crf 20 (+aac)",
        "video": ["-vf",
                  "scale=1080:1920:force_original_aspect_ratio=decrease,"
                  "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
                  "-c:v", "libx264", "-crf", "20", "-preset", "medium",
                  "-profile:v", "high", "-movflags", "+faststart"],
        "audio": ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"],
        "ext": "mp4",
    },
    "youtube1080": {
        "description": "YouTube 1920x1080 h264 crf 18 (+aac)",
        "video": ["-vf",
                  "scale=1920:1080:force_original_aspect_ratio=decrease,"
                  "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
                  "-c:v", "libx264", "-crf", "18", "-preset", "slow",
                  "-profile:v", "high", "-movflags", "+faststart"],
        "audio": ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"],
        "ext": "mp4",
    },
    "hd720fast": {
        "description": "720p fast draft h264 crf 23",
        "video": ["-vf", "scale=-2:720:flags=bicubic,format=yuv420p",
                  "-c:v", "libx264", "-crf", "23", "-preset", "veryfast",
                  "-movflags", "+faststart"],
        "audio": ["-c:a", "aac", "-b:a", "160k"],
        "ext": "mp4",
    },
    "webm": {
        "description": "WebM VP9 + Opus",
        "video": ["-vf", "scale=-2:min(720\\,ih)", "-c:v", "libvpx-vp9",
                  "-crf", "34", "-b:v", "0"],
        "audio": ["-c:a", "libopus", "-b:a", "128k"],
        "ext": "webm",
    },
    "gif": {
        "description": "animated GIF (palettegen, 480 wide)",
        "video": ["-vf", "fps=15,scale=480:-2:flags=lanczos,"
                  "split[a][b];[a]palettegen=max_colors=128[p];"
                  "[b][p]paletteuse=dither=bayer:bayer_scale=4",
                  "-loop", "0"],
        "audio": None,
        "ext": "gif",
    },
    "mp3": {
        "description": "audio only, mp3 192k",
        "video": None,
        "audio": ["-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100"],
        "ext": "mp3",
    },
    "prores": {
        "description": "ProRes 422 (editing intermediate, .mov)",
        "video": ["-c:v", "prores_ks", "-profile:v", "3",
                  "-pix_fmt", "yuv422p10le"],
        "audio": ["-c:a", "pcm_s16le"],
        "ext": "mov",
    },
}


def transcode(src: str | Path, output: str | Path, *, preset: str,
              force: bool = False, progress=None) -> dict:
    """Transcode one file with a named preset. Returns a result record."""
    from vibestudio.core.ffmpeg import FFmpegRunner

    p = Path(src).expanduser()
    if not p.is_file():
        raise InputError(f"Input file not found: {p}")
    if preset not in ENCODER_PRESETS:
        raise UsageError(f"Unknown preset {preset!r}. "
                         f"Use one of: {', '.join(sorted(ENCODER_PRESETS))}")
    spec = ENCODER_PRESETS[preset]
    out = safe_output_path(output, force)
    out.parent.mkdir(parents=True, exist_ok=True)

    info = probe(p)
    args: list[str] = ["-i", str(p)]
    if spec["video"]:
        args += spec["video"]
    else:
        args += ["-vn"]
    if spec["audio"]:
        args += spec["audio"]
    args += ["-t", f"{info.duration:.6f}" if info.duration else "-"]
    if args[-1] == "-":
        args = args[:-1]
    args += [str(out)]
    runner = FFmpegRunner()
    started = time.monotonic()
    runner.run(args, progress=progress,
               total_duration=info.duration or 0.0, inputs=[str(p)])
    elapsed = time.monotonic() - started

    out_info = probe(out)  # honest validation
    return {"input": str(p), "output": str(out), "preset": preset,
            "duration": out_info.duration, "resolution":
                f"{out_info.width}x{out_info.height}" if out_info.has_video else None,
            "size": out.stat().st_size, "seconds": round(elapsed, 2)}


def run_queue(files: list[str | Path], output_dir: str | Path, *,
              preset: str, force: bool = False, progress=None) -> dict:
    """Transcode many files sequentially; write a JSON report."""
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    results = []
    for f in files:
        p = Path(f)
        if not p.is_file():
            raise InputError(f"Input file not found: {p}")
        spec = ENCODER_PRESETS[preset]
        out = outdir / f"{p.stem}.{spec['ext']}"
        results.append(transcode(p, out, preset=preset, force=force,
                                 progress=progress))
    report_path = outdir / f"encode-report-{time.strftime('%Y%m%d-%H%M%S')}.json"
    report = {"preset": preset, "jobs": results,
              "total_seconds": round(sum(r["seconds"] for r in results), 2)}
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
