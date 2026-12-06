"""Shared utilities: parsing, hashing, atomic writes, path safety."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Iterable

from vibestudio.core.errors import UsageError, InputError


# ---------------------------------------------------------------- parsing

_TIME_RE = re.compile(
    r"^(?:(?P<h>\d+):)?(?:(?P<m>\d+):)?(?P<s>\d+(?:\.\d+)?)$"
)


def parse_time(value: str | float | int, what: str = "time") -> float:
    """Parse '5.5', '1:23.5', '00:01:02.500' or a number into seconds."""
    if isinstance(value, (int, float)):
        v = float(value)
        if v < 0:
            raise UsageError(f"{what} must not be negative, got {value}")
        return v
    s = str(value).strip()
    if not s:
        raise UsageError(f"Invalid {what}: empty value")
    parts = s.split(":")
    try:
        if len(parts) == 1:
            total = float(parts[0])
        elif len(parts) == 2:
            total = int(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            total = int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        else:
            raise ValueError
    except ValueError:
        raise UsageError(
            f"Invalid {what}: {value!r}. Use seconds ('5.5'), 'mm:ss' or "
            f"'hh:mm:ss'.")
    if total < 0:
        raise UsageError(f"{what} must not be negative, got {value}")
    return total


_RES_RE = re.compile(r"^(?P<w>\d{2,5})\s*[xX*]\s*(?P<h>\d{2,5})$")


def parse_resolution(value: str | Iterable[int]) -> tuple[int, int]:
    """Parse '1080x1920' or (1080, 1920) into an even (w, h) tuple."""
    if isinstance(value, str):
        m = _RES_RE.match(value.strip())
        if not m:
            raise UsageError(
                f"Invalid resolution: {value!r}. Expected WxH, e.g. 1080x1920."
            )
        w, h = int(m.group("w")), int(m.group("h"))
    else:
        try:
            w, h = int(value[0]), int(value[1])  # type: ignore[index]
        except (TypeError, ValueError, IndexError):
            raise UsageError(f"Invalid resolution: {value!r}. Expected (w, h).")
    if w <= 0 or h <= 0:
        raise UsageError(f"Resolution must be positive, got {w}x{h}.")
    # Encoders require even dimensions.
    return w - w % 2, h - h % 2


_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def parse_color(value: str, default: str = "#FFFFFF") -> str:
    """Normalize '#RRGGBB' / 'RRGGBB' / named colors into '#RRGGBB'."""
    if not value:
        return default
    v = value.strip()
    if _COLOR_RE.match(v):
        v = v.lstrip("#")
        if len(v) == 8:
            v = v[:6]
        return "#" + v.upper()
    named = {
        "white": "#FFFFFF", "black": "#000000", "red": "#FF0000",
        "green": "#00FF00", "lime": "#00FF00", "blue": "#0000FF",
        "yellow": "#FFFF00", "cyan": "#00FFFF", "magenta": "#FF00FF",
        "orange": "#FFA500", "gray": "#808080", "grey": "#808080",
        "transparent": "#000000",
    }
    if v.lower() in named:
        return named[v.lower()]
    raise UsageError(
        f"Invalid color {value!r}. Use #RRGGBB or a common name (white, black, ...)."
    )


def color_to_rgb_tuple(value: str, default: str = "#FFFFFF") -> tuple[int, int, int]:
    hexv = parse_color(value, default).lstrip("#")
    return int(hexv[0:2], 16), int(hexv[2:4], 16), int(hexv[4:6], 16)


def fmt_time(seconds: float) -> str:
    """Format seconds as H:MM:SS.mmm for display."""
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    if h:
        return f"{h}:{m:02d}:{s:06.3f}"
    return f"{m:02d}:{s:06.3f}"


def human_size(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num_bytes) < 1024 or unit == "TB":
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"


def parse_position(value: str | None, canvas: tuple[int, int],
                   layer_size: tuple[int, int]) -> tuple[int, int]:
    """Resolve a --position spec like 'center', 'top', '40,80', 'top-right'
    into absolute (x, y) pixels on a canvas for a layer of layer_size."""
    if value is None:
        value = "center"
    v = value.strip().lower()
    w, h = canvas
    lw, lh = layer_size
    named = {
        "center": ((w - lw) // 2, (h - lh) // 2),
        "top": ((w - lw) // 2, 0),
        "bottom": ((w - lw) // 2, h - lh),
        "left": (0, (h - lh) // 2),
        "right": (w - lw, (h - lh) // 2),
        "top-left": (0, 0), "topleft": (0, 0),
        "top-right": (w - lw, 0), "topright": (w - lw, 0),
        "bottom-left": (0, h - lh), "bottomleft": (0, h - lh),
        "bottom-right": (w - lw, h - lh), "bottomright": (w - lw, h - lh),
    }
    if v in named:
        return named[v]
    m = re.match(r"^(-?\d+(?:\.\d+)?%?)\s*[,xX ]\s*(-?\d+(?:\.\d+)?%?)$", v)
    if m:
        def conv(part, total, length):
            if part.endswith("%"):
                return int(total * float(part[:-1]) / 100)
            return int(float(part))
        x = conv(m.group(1), w, lw)
        y = conv(m.group(2), h, lh)
        return max(0, min(w - 1, x)), max(0, min(h - 1, y))
    raise UsageError(
        f"Invalid position {value!r}. Use named spots (center, top, bottom-left ...) "
        "or 'x,y' / 'x%,y%'."
    )


# ---------------------------------------------------------------- hashing

def content_hash(path: str | Path, quick_limit: int = 0) -> str:
    """SHA-1 of a file (streamed, low memory). quick_limit>0 hashes only the
    head+tail bytes for speed on huge intermediates (used for cache keys)."""
    h = hashlib.sha1()
    p = Path(path)
    size = p.stat().st_size
    with p.open("rb") as f:
        if quick_limit and size > quick_limit:
            h.update(str(size).encode())
            h.update(f.read(quick_limit))
            f.seek(max(0, size - quick_limit))
            h.update(f.read(quick_limit))
        else:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    return h.hexdigest()


def dict_hash(obj: Any) -> str:
    """Stable hash of a JSON-serializable object (for cache keys / render plans)."""
    return hashlib.sha1(
        json.dumps(obj, sort_keys=True, default=str).encode()
    ).hexdigest()


# ---------------------------------------------------------------- files

def atomic_write_json(path: str | Path, data: Any, indent: int = 2) -> None:
    """Write JSON atomically: temp file + os.replace, never a torn write."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_json(path: str | Path) -> Any:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"File not found: {p}")
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise InputError(f"Invalid JSON in {p}: line {e.lineno}, column {e.colno} - {e.msg}")


def safe_output_path(path: str | Path, force: bool) -> Path:
    """Resolve an output path; refuse to overwrite user files without force."""
    p = Path(path).expanduser()
    if p.exists() and not force:
        raise UsageError(
            f"Output file already exists: {p}\n"
            "Never overwrites user files without explicit permission - "
            "re-run with --force (or pick another --output)."
        )
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def is_ffmpeg_compatible_name(path: str | Path) -> bool:
    """Detect characters that break ffmpeg on some platforms."""
    return "'" not in str(path)


def which(tool: str) -> str | None:
    """Like shutil.which but also accepts tool.exe on Windows."""
    return shutil.which(tool)


def even(n: int) -> int:
    return n - n % 2


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def unique_path(path: str | Path) -> Path:
    """Return a non-existing path by appending -1, -2, ..."""
    p = Path(path)
    if not p.exists():
        return p
    i = 1
    while True:
        cand = p.with_name(f"{p.stem}-{i}{p.suffix}")
        if not cand.exists():
            return cand
        i += 1


# ---------------------------------------------------------------- media types

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".tif", ".psd"}
AUDIO_EXTS = {".wav", ".mp3", ".aac", ".flac", ".ogg", ".m4a", ".opus", ".wma"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".ts",
              ".wmv", ".flv", ".3gp", ".mxf", ".gfv"}
LUT_EXTS = {".cube", ".3dl"}


def guess_media_type(path: str | Path) -> str:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in VIDEO_EXTS:
        return "video"
    return "unknown"
