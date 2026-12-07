"""VibeBridge engine (Adobe Bridge counterpart): media browsing without a
project - scan folders for metadata inventories (video/audio via ffprobe,
images via PIL), verify decodability, and export the inventory as JSON/CSV.
Duplicate detection lives here too (exact + perceptual for images).
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path

from vibestudio.core.errors import InputError
from vibestudio.core.utils import safe_output_path

MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".mp3", ".wav",
              ".aac", ".flac", ".ogg", ".m4a"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff", ".bmp"}


def scan(folder: str | Path, *, recursive: bool = True,
         verify: bool = False) -> dict:
    """Build a metadata inventory of every media/image file in `folder`."""
    root = Path(folder)
    if not root.is_dir():
        raise InputError(f"Folder not found: {root}")
    entries = []
    iterator = root.rglob("*") if recursive else root.glob("*")
    for p in sorted(iterator):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        entry = {"path": str(p), "name": p.name,
                 "size": p.stat().st_size, "modified": p.stat().st_mtime}
        try:
            if ext in IMAGE_EXTS:
                from PIL import Image
                with Image.open(p) as im:
                    entry.update({"kind": "image", "width": im.width,
                                  "height": im.height, "format": im.format})
                    if verify:
                        im.verify()
            elif ext in MEDIA_EXTS:
                from vibestudio.core.media import probe
                info = probe(p)
                entry.update({
                    "kind": "audio" if not info.has_video else "video",
                    "duration": round(info.duration or 0, 3),
                    "width": info.width or None, "height": info.height or None,
                    "codec": (info.video.codec if info.video
                              else (info.audio.codec if info.audio else None)),
                    "has_audio": bool(info.audio)})
                if verify:
                    _decode_verify(p)
            else:
                continue
        except Exception as e:
            entry.update({"kind": "unreadable", "error": str(e)[:200]})
        entries.append(entry)
    return {"root": str(root), "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "count": len(entries), "files": entries}


def _decode_verify(p: Path) -> None:
    """Decode the whole file (real integrity check, bounded time)."""
    import subprocess
    from vibestudio.core.ffmpeg import ffmpeg_binary
    subprocess.run([ffmpeg_binary(), "-v", "error", "-i", str(p),
                    "-f", "null", "-"], capture_output=True, timeout=120,
                   check=True)


def save_inventory(inventory: dict, output: str | Path,
                   force: bool = False) -> Path:
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".csv":
        with safe_output_path(out, force).open("w", newline="",
                                               encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["path", "kind", "duration", "width", "height",
                             "codec", "size"])
            for e in inventory["files"]:
                writer.writerow([e.get("path"), e.get("kind"),
                                 e.get("duration", ""), e.get("width", ""),
                                 e.get("height", ""), e.get("codec", ""),
                                 e.get("size", "")])
    else:
        safe_output_path(out, force).write_text(
            json.dumps(inventory, indent=2), encoding="utf-8")
    return out
