"""Chroma key (green screen removal) via FFmpeg's chromakey filter."""

from __future__ import annotations

from vibestudio.core.errors import UsageError
from vibestudio.core.utils import parse_color


def chroma_filter(params: dict) -> str:
    color = parse_color(params.get("color", "#00FF00"))
    similarity = float(params.get("similarity", 0.1))
    blend = float(params.get("blend", 0.02))
    if not 0 <= similarity <= 1:
        raise UsageError("chroma-key similarity must be within [0, 1]")
    if not 0 <= blend <= 1:
        raise UsageError("chroma-key blend must be within [0, 1]")
    # ffmpeg color syntax: 0xRRGGBB
    hexv = color.lstrip("#").lower()
    return f"chromakey=0x{hexv}:{similarity:.4f}:{blend:.4f}"
