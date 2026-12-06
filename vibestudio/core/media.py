"""Media inspection: probe files for streams/duration, verify integrity.

Two backends, selected automatically:
1. ffprobe JSON (`ffprobe` on PATH / env / user tool dir) - exact metadata.
2. FFmpeg stderr parsing (`ffmpeg -i`) - guaranteed available because
   VibeStudio always has an ffmpeg binary (bundled via imageio-ffmpeg).

Corrupt / unreadable inputs raise MediaError - operations never proceed on
input we could not actually read.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from vibestudio.core.ffmpeg import FFmpegRunner, ffprobe_binary, ffmpeg_binary
from vibestudio.core.errors import MediaError, InputError
from vibestudio.core.logs import get_logger
from vibestudio.core.utils import guess_media_type, parse_time

log = get_logger("vibestudio.media")


@dataclass
class AudioInfo:
    codec: str = ""
    sample_rate: int = 0
    channels: int = 0
    layout: str = ""
    bitrate: int = 0

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in
                ("codec", "sample_rate", "channels", "layout", "bitrate")}


@dataclass
class VideoInfo:
    codec: str = ""
    pix_fmt: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    num_frames: int = 0
    bitrate: int = 0
    rotation: int = 0

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in
                ("codec", "pix_fmt", "width", "height", "fps", "num_frames",
                 "bitrate", "rotation")}


@dataclass
class MediaInfo:
    path: str
    media_type: str = "unknown"      # video / audio / image / unknown
    format: str = ""
    duration: float = 0.0
    start: float = 0.0
    size: int = 0
    bitrate: int = 0
    video: VideoInfo | None = None
    audio: AudioInfo | None = None
    raw: dict = field(default_factory=dict)

    @property
    def has_video(self) -> bool:
        return self.video is not None and self.video.width > 0

    @property
    def has_audio(self) -> bool:
        return self.audio is not None

    @property
    def width(self) -> int:
        v = self.video or VideoInfo()
        rot = v.rotation in (90, 270)
        return v.height if rot else v.width

    @property
    def height(self) -> int:
        v = self.video or VideoInfo()
        rot = v.rotation in (90, 270)
        return v.width if rot else v.height

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "media_type": self.media_type,
            "format": self.format,
            "duration": round(self.duration, 3),
            "start": self.start,
            "size": self.size,
            "bitrate": self.bitrate,
            "video": self.video.as_dict() if self.video else None,
            "audio": self.audio.as_dict() if self.audio else None,
        }


def probe(path: str | Path, backend: str = "auto") -> MediaInfo:
    """Probe a media file. backend: 'auto' | 'ffprobe' | 'ffmpeg'.

    Raises MediaError when the file is missing, unreadable or corrupt.
    """
    p = Path(path)
    if not p.is_file():
        raise MediaError(f"Media file not found: {p}")
    if p.stat().st_size == 0:
        raise MediaError(f"Media file is empty (0 bytes): {p}")

    if backend == "auto":
        fb = ffprobe_binary()
        if fb:
            try:
                return _probe_ffprobe(fb, p)
            except MediaError:
                raise
            except Exception as e:
                log.debug("ffprobe failed (%s); falling back to ffmpeg parse", e)
        return _probe_ffmpeg_parse(p)
    if backend == "ffprobe":
        fb = ffprobe_binary() or ffmpeg_binary()
        return _probe_ffprobe(fb, p)
    return _probe_ffmpeg_parse(p)


# ------------------------------------------------------------------ ffprobe

def _probe_ffprobe(binary: str, p: Path) -> MediaInfo:
    cmd = [binary, "-v", "error", "-print_format", "json", "-show_format",
           "-show_streams", str(p)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise MediaError(f"ffprobe timed out reading {p}", hint="The file may be corrupt or on a slow network drive.")
    if out.returncode != 0:
        msg = (out.stderr or "").strip().splitlines()
        detail = msg[-1] if msg else f"exit code {out.returncode}"
        raise MediaError(f"Cannot read media file {p.name}: {detail}",
                         hint="Run `vibe media verify <file>` for a deep decode check.")
    data = json.loads(out.stdout or "{}")
    return _media_info_from_dict(p, data)


def _media_info_from_dict(p: Path, data: dict) -> MediaInfo:
    fmt = data.get("format", {})
    info = MediaInfo(
        path=str(p), media_type=guess_media_type(p),
        format=fmt.get("format_name", ""),
        duration=parse_time(fmt.get("duration", "0") or "0") if fmt.get("duration") else 0.0,
        start=float(fmt.get("start_time", "0") or 0),
        size=int(fmt.get("size", "0") or 0),
        bitrate=int(fmt.get("bit_rate", "0") or 0),
        raw=data,
    )
    for st in data.get("streams", []):
        if st.get("codec_type") == "video" and info.video is None and st.get("width"):
            fps = _rate_to_float(st.get("avg_frame_rate") or st.get("r_frame_rate") or "0")
            n_frames = int(st.get("nb_frames", "0") or 0)
            if not n_frames and fps and info.duration:
                n_frames = int(round(info.duration * fps))
            rotation = 0
            for sd in st.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rotation = int(sd["rotation"])
            rot_tag = st.get("tags", {}).get("rotate")
            if rot_tag and not rotation:
                rotation = int(float(rot_tag))
            info.video = VideoInfo(
                codec=st.get("codec_name", ""),
                pix_fmt=st.get("pix_fmt", ""),
                width=int(st["width"]), height=int(st["height"]),
                fps=fps, num_frames=n_frames,
                bitrate=int(st.get("bit_rate", "0") or 0),
                rotation=rotation,
            )
        elif st.get("codec_type") == "audio" and info.audio is None:
            info.audio = AudioInfo(
                codec=st.get("codec_name", ""),
                sample_rate=int(st.get("sample_rate", "0") or 0),
                channels=int(st.get("channels", "0") or 0),
                layout=st.get("channel_layout", ""),
                bitrate=int(st.get("bit_rate", "0") or 0),
            )
    if info.media_type == "video" and info.video is None:
        if info.audio:
            info.media_type = "audio"
        else:
            raise MediaError(
                f"No decodable video or audio stream found in {p.name}",
                hint="The file may be corrupt. Run `vibe media verify` to check.")
    if info.media_type == "unknown":
        if info.video:
            info.media_type = "video"
        elif info.audio:
            info.media_type = "audio"
    return info


def _rate_to_float(rate: str) -> float:
    try:
        if "/" in rate:
            num, den = rate.split("/", 1)
            num, den = float(num), float(den)
            if den == 0:
                return 0.0
            v = num / den
        else:
            v = float(rate)
        # sane bounds (avoid absurd r_frame_rate values on broken files)
        return v if 0 < v <= 480 else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


# ------------------------------------------------------- ffmpeg parse backend

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)")
_START_RE = re.compile(r"start:\s*(-?\d+\.\d+)")
_BITRATE_RE = re.compile(r"bitrate:\s*(\d+)\s*kb/s")
_FORMAT_RE = re.compile(r"Input #\d+, ([\w,]+), from")
_STREAM_SPLIT_RE = re.compile(r"\n\s*Stream #")
_VIDEO_RE = re.compile(
    r"Video:\s*([A-Za-z0-9_]+).*?(\d{2,5})x(\d{2,5})", re.S)
_PIXFMT_RE = re.compile(r"Video:\s*[A-Za-z0-9_]+,\s*([a-zA-Z0-9_]+)")
_FPS_RE = re.compile(r"([\d.]+)\s*fps")
_TBR_RE = re.compile(r"([\d.]+)\s*tbr")
_ROT_DISPLAY_RE = re.compile(r"displaymatrix.*rotation of (-?\d+)")
_ROT_TAG_RE = re.compile(r"rotate\s*:\s*(\d+)")
_AUDIO_RE = re.compile(r"Audio:\s*([A-Za-z0-9_]+)[^,]*,\s*(\d+)\s*Hz,\s*([\w.]+)")
_LAYOUT_RE = re.compile(r"Hz, ([a-z0-9_.]+),")


def _probe_ffmpeg_parse(p: Path) -> MediaInfo:
    binary = ffmpeg_binary()
    cmd = [binary, "-hide_banner", "-i", str(p)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise MediaError(f"ffmpeg timed out reading {p}", hint="The file may be corrupt.")
    stderr = out.stderr or ""

    if "Invalid data found when processing input" in stderr and "Duration:" not in stderr:
        raise MediaError(
            f"Invalid or corrupt media file: {p}",
            hint="FFmpeg could not find any decodable data. "
                 "Run `vibe media verify <file>` for details.")
    if not stderr.strip():
        raise MediaError(f"Cannot read media file: {p}")

    info = MediaInfo(path=str(p), media_type=guess_media_type(p))
    m = _FORMAT_RE.search(stderr)
    if m:
        info.format = m.group(1)
    m = _DURATION_RE.search(stderr)
    if m:
        info.duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = _START_RE.search(stderr)
    if m:
        info.start = float(m.group(1))
    m = _BITRATE_RE.search(stderr)
    if m:
        info.bitrate = int(m.group(1)) * 1000
    info.size = p.stat().st_size

    found_any_stream = False
    for chunk in _STREAM_SPLIT_RE.split(stderr)[1:]:
        chunk = chunk.splitlines()
        head = chunk[0] if chunk else ""
        found_any_stream = True
        if "Video:" in head:
            m = _VIDEO_RE.search(head)
            if not m:
                continue
            codec = m.group(1)
            w, h = int(m.group(2)), int(m.group(3))
            pm = _PIXFMT_RE.search(head)
            pix_fmt = pm.group(1) if pm else ""
            fps = 0.0
            m = _FPS_RE.search(head) or _TBR_RE.search(head)
            if m:
                fps = float(m.group(1))
            if fps > 480:
                fps = 0.0
            body = "\n".join(chunk)
            rotation = 0
            m = _ROT_DISPLAY_RE.search(body) or _ROT_TAG_RE.search(body)
            if m:
                rotation = int(m.group(1))
            n_frames = int(round(info.duration * fps)) if fps and info.duration else 0
            info.video = VideoInfo(codec=codec, pix_fmt=pix_fmt.strip(), width=w,
                                   height=h, fps=fps, num_frames=n_frames,
                                   rotation=rotation)
        elif "Audio:" in head:
            m = _AUDIO_RE.search(head)
            if not m:
                continue
            layout = ""
            m2 = _LAYOUT_RE.search(head)
            if m2:
                layout = m2.group(1)
            channels = {"mono": 1, "stereo": 2}.get(layout, 0)
            info.audio = AudioInfo(codec=m.group(1), sample_rate=int(m.group(2)),
                                   channels=channels, layout=layout)

    if not found_any_stream:
        raise MediaError(f"No streams found in {p.name} - file is likely corrupt.",
                         hint="Run `vibe media verify <file>` for a full decode check.")
    if info.video:
        info.media_type = "video"
        if info.video.fps == 0 and info.duration:
            log.debug("fps unknown for %s; assuming 25", p.name)
            info.video.fps = 25.0
    elif info.audio:
        info.media_type = "audio"
    else:
        # image file: ffmpeg reports video stream for stills usually
        raise MediaError(f"No decodable video or audio stream found in {p.name}")

    if info.media_type == "video" and not info.duration:
        # still images (png_pipe / image2 demuxers) legitimately have no duration
        if info.format and not any(k in info.format.lower() for k in
                                   ("image", "pipe", "bmp", "jpeg", "png",
                                    "tiff", "webp", "gif")):
            raise MediaError(f"Could not determine duration of {p.name} - "
                             "file may be corrupt.")
        info.media_type = "image"
    return info


# ------------------------------------------------------------------ verify

def verify(path: str | Path) -> dict:
    """Full decode integrity check: `ffmpeg -v error -i file -f null -`.

    Returns a report dict; raises MediaError only if the file cannot be
    opened at all. Decode errors are reported, not fatal (partial files).
    """
    p = Path(path)
    if not p.is_file():
        raise InputError(f"File not found: {p}")
    runner = FFmpegRunner()
    cmd = ["-v", "error", "-i", str(p), "-map", "0", "-f", "null", "-"]
    log.info("Verifying (full decode): %s", p.name)
    try:
        res = runner.run(cmd, capture_progress=False)
        ok = res.returncode == 0
        errors = res.stderr_tail
        return {"file": str(p), "ok": ok, "errors": errors or "",
                "message": "Decode OK - no errors." if ok else
                           f"Decode finished with errors:\n{errors}"}
    except Exception as e:
        return {"file": str(p), "ok": False, "errors": str(e),
                "message": f"Failed to decode: {e}"}
