"""Transition type catalog - real FFmpeg xfade / acrossfade implementations."""

from __future__ import annotations

# Video transitions mapped 1:1 onto ffmpeg `xfade` transition names.
VIDEO_TRANSITIONS = {
    "fade": "fade",
    "dissolve": "dissolve",
    "wipeleft": "wipeleft",
    "wiperight": "wiperight",
    "wipeup": "wipeup",
    "wipedown": "wipedown",
    "slideleft": "slideleft",
    "slideright": "slideright",
    "slideup": "slideup",
    "slidedown": "slidedown",
    "circleopen": "circleopen",
    "circleclose": "circleclose",
    "radial": "radial",
    "pixelize": "pixelize",
    "hblur": "hblur",
    "smoothleft": "smoothleft",
    "smoothright": "smoothright",
    "smoothup": "smoothup",
    "smoothdown": "smoothdown",
    "distance": "distance",
    "diagtl": "diagtl",
    "diagtr": "diagtr",
    "diagbl": "diagbl",
    "diagbr": "diagbr",
    "hlwind": "hlwind",
    "hrwind": "hrwind",
    "squeezev": "squeezev",
    "squeezeh": "squeezeh",
    "zoomin": "zoomin",
}


def validate_transition_type(name: str) -> str:
    n = (name or "").strip().lower()
    if n not in VIDEO_TRANSITIONS:
        raise ValueError(
            f"Unknown transition type {name!r}. Available: {', '.join(sorted(VIDEO_TRANSITIONS))}")
    return n


# Audio crossfade curves used by `acrossfade`.
AUDIO_CURVES = ("tri", "qtri", "log", "ipar", "quo", "sinc", "qsin", "qs2", "tri")
