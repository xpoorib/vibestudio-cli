"""Subtitles: SRT/VTT parsing, generation, styling and burn-in.

Generation is honest about its method:
- `faster-whisper` (optional local dependency): real speech-to-text.
- transcript + audio (no AI): real silence-based segmentation; transcript
  lines are distributed across detected speech regions in order.
Without either input the command fails with instructions - it never fakes
captions.
"""

from __future__ import annotations

import re
from pathlib import Path

from vibestudio.core.errors import InputError, UsageError, DependencyError
from vibestudio.core.logs import get_logger

log = get_logger("vibestudio.subtitles")


def fmt_srt_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = int(t % 60)
    ms = int(round((t - int(t)) * 1000)) % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_srt_time(s: str) -> float:
    s = s.strip().replace(",", ".")
    parts = s.split(":")
    if len(parts) != 3:
        raise ValueError(f"bad timestamp {s!r}")
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])


def parse_srt(text: str) -> list[dict]:
    """Parse SRT subtitle text into [{start, end, text}]."""
    cues = []
    blocks = re.split(r"\r?\n\r?\n+", text.strip())
    for block in blocks:
        lines = [l for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        idx_line = 0
        if re.match(r"^\d+$", lines[0].strip()):
            idx_line = 1
        if idx_line >= len(lines):
            continue
        m = re.match(
            r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})",
            lines[idx_line])
        if not m:
            continue
        text_part = "\n".join(lines[idx_line + 1:]).strip()
        if not text_part:
            continue
        cues.append({
            "start": parse_srt_time(m.group(1)),
            "end": parse_srt_time(m.group(2)),
            "text": text_part,
        })
    return cues


def parse_vtt(text: str) -> list[dict]:
    """Parse WebVTT (subset of SRT parsing after header strip)."""
    body = re.sub(r"^WEBVTT.*?\n\n?", "", text.strip(), flags=re.I)
    return parse_srt(body)


def load_cues(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"Subtitle file not found: {p}")
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".vtt" or text.lstrip().startswith("WEBVTT"):
        cues = parse_vtt(text)
    else:
        cues = parse_srt(text)
    if not cues:
        raise InputError(f"No subtitle cues parsed from {p}")
    return cues


def validate_cues(cues: list[dict]) -> None:
    for i, c in enumerate(cues):
        if c["end"] <= c["start"]:
            raise UsageError(f"Cue {i + 1}: end must be after start "
                             f"({c['start']:.2f} -> {c['end']:.2f})")
        if not str(c["text"]).strip():
            raise UsageError(f"Cue {i + 1}: empty text")


def write_srt(cues: list[dict], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, c in enumerate(cues, 1):
        lines.append(str(i))
        lines.append(f"{fmt_srt_time(c['start'])} --> {fmt_srt_time(c['end'])}")
        lines.append(str(c["text"]))
        lines.append("")
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def write_vtt(cues: list[dict], path: str | Path) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = ["WEBVTT", ""]
    for i, c in enumerate(cues, 1):
        lines.append(str(i))
        t1 = fmt_srt_time(c["start"]).replace(",", ".")
        t2 = fmt_srt_time(c["end"]).replace(",", ".")
        lines.append(f"{t1} --> {t2}")
        lines.append(str(c["text"]))
        lines.append("")
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


# ------------------------------------------------------------------ generate

def detect_speech_segments(audio_path: str | Path, silence_threshold: float = -30.0,
                           min_silence: float = 0.4) -> list[tuple[float, float]]:
    """Real speech-region detection via ffmpeg silencedetect."""
    from vibestudio.core.ffmpeg import FFmpegRunner
    runner = FFmpegRunner()
    args = ["-loglevel", "info", "-i", str(audio_path), "-af",
            f"silencedetect=noise={silence_threshold}dB:d={min_silence}",
            "-f", "null", "-"]
    res = runner.run(args, capture_progress=False)
    text = res.stderr_tail
    silences = []
    start = None
    for line in text.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and start is not None:
            silences.append((start, float(m.group(1))))
            start = None
    # invert silences into speech regions
    from vibestudio.core.media import probe
    dur = probe(audio_path).duration
    speech = []
    cursor = 0.0
    for s, e in silences:
        if s - cursor > 0.05:
            speech.append((cursor, s))
        cursor = e
    if dur - cursor > 0.05:
        speech.append((cursor, dur))
    return speech or [(0.0, dur)]


def generate_from_transcript(audio_path: str | Path, transcript_path: str | Path,
                             output: str | Path, max_line_s: float = 4.0) -> list[dict]:
    """Align transcript lines to detected speech regions (no AI, fully local).

    Method: detect speech regions from audio energy (silencedetect), split
    the transcript into lines/sentences, distribute them across regions
    proportionally to character count. Timings are real; alignment is
    proportional within each region (documented heuristic).
    """
    audio = Path(audio_path)
    if not audio.is_file():
        raise InputError(f"Audio/video file not found: {audio}")
    tpath = Path(transcript_path)
    if not tpath.is_file():
        raise InputError(f"Transcript file not found: {tpath}")
    text = tpath.read_text(encoding="utf-8-sig").strip()
    if not text:
        raise InputError("Transcript file is empty.")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) == 1:
        # split into sentence chunks
        lines = re.split(r"(?<=[.!?])\s+", text)

    regions = detect_speech_segments(audio)
    chars = [len(l) for l in lines]
    total_chars = sum(chars) or 1
    total_speech = sum(e - s for s, e in regions) or 1.0

    cues: list[dict] = []
    # walk lines, assigning each a slice of speech time proportional to chars
    line_pos = 0.0
    region_idx = 0
    region_start, region_end = regions[0]
    used_in_region = 0.0
    region_span = region_end - region_start
    for line, n in zip(lines, chars):
        share = (n / total_chars) * total_speech
        remain = share
        while remain > 1e-6 and region_idx < len(regions):
            avail = region_span - used_in_region
            if avail <= 1e-6:
                region_idx += 1
                if region_idx < len(regions):
                    region_start, region_end = regions[region_idx]
                    region_span = region_end - region_start
                    used_in_region = 0.0
                continue
            take = min(remain, avail)
            c_start = region_start + used_in_region
            used_in_region += take
            c_end = region_start + used_in_region
            cues.append({"start": round(c_start, 3), "end": round(c_end, 3),
                         "text": line})
            remain -= take
    if not cues:
        raise UsageError("Could not align transcript to audio (no speech regions).")
    validate_cues(cues)
    write_srt(cues, output)
    log.info("Generated %d cues from transcript into %s", len(cues), output)
    return cues


def generate_with_whisper(audio_path: str | Path, output: str | Path,
                          model_size: str = "small", language: str | None = None) -> list[dict]:
    """Local speech-to-text via faster-whisper (optional dependency)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise DependencyError(
            "faster-whisper is not installed.",
            hint="Install the optional local extra: pip install vibestudio[whisper] "
                 "(runs 100% locally, no API keys).")
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    log.info("Transcribing locally with faster-whisper (model=%s)...", model_size)
    segments, info = model.transcribe(str(audio_path), language=language or None)
    cues = [{"start": seg.start, "end": seg.end, "text": seg.text.strip()}
            for seg in segments if seg.text.strip()]
    if not cues:
        raise UsageError("Whisper produced no captions (audio may be silent).")
    validate_cues(cues)
    write_srt(cues, output)
    log.info("Whisper generated %d cues -> %s", len(cues), output)
    return cues


DEFAULT_STYLE = {
    "font": "DejaVu Sans",
    "font_size": 20,
    "color": "#FFFFFF",
    "outline_color": "#000000",
    "outline": 2,
    "shadow": 1,
    "align": 2,        # libass numpad: bottom-center
    "margin_v": 60,
}
