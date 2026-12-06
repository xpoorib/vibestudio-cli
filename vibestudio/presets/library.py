"""Preset library: project presets (with Instagram-safe guides), grade
presets (see video.color), and motion presets (see motion.animations)."""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.core.errors import UsageError

_DATA = Path(__file__).parent / "data"

# Safe-zone reference for creators (documented in every reel preset):
#   top 14%: Instagram UI overlays (username/audio tag)  - keep clear
#   bottom 12%: caption / CTA area                       - keep clear
#   right 10%: action buttons (like/comment/share)       - keep clear
PROJECT_PRESETS = {
    "instagram-reel-1080x1920-30fps": {
        "description": "Instagram Reel 1080x1920 @ 30fps with safe zones",
        "resolution": [1080, 1920], "fps": 30,
        "safe_zones": {"top": 0.14, "bottom": 0.12, "right": 0.10},
        "export": {"format": "mp4", "codec": "h264", "quality": "high",
                   "audio_bitrate": "192k", "normalize_audio": True,
                   "loudness_target": -16.0},
    },
    "instagram-reel-1080x1920-60fps": {
        "description": "Instagram Reel 1080x1920 @ 60fps (smooth motion)",
        "resolution": [1080, 1920], "fps": 60,
        "safe_zones": {"top": 0.14, "bottom": 0.12, "right": 0.10},
        "export": {"format": "mp4", "codec": "h264", "quality": "high",
                   "normalize_audio": True, "loudness_target": -16.0},
    },
    "cinematic-developer": {
        "description": "16:9 cinematic developer vlog, filmic grade",
        "resolution": [1920, 1080], "fps": 24,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "cinematic"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "max"},
    },
    "dark-tech": {
        "description": "Dark tech aesthetic, vertical, cool grade",
        "resolution": [1080, 1920], "fps": 30,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "dark_tech"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "high"},
    },
    "neon-cyberpunk": {
        "description": "Neon cyberpunk vertical: magenta/teal push",
        "resolution": [1080, 1920], "fps": 30,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "neon_cyberpunk"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "high"},
    },
    "ai-product-showcase": {
        "description": "Bright crisp product showcase, 1:1 feed",
        "resolution": [1080, 1080], "fps": 30,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "ai_showcase"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "high"},
    },
    "programming-tutorial": {
        "description": "16:9 tutorial: clean, sharp, readable",
        "resolution": [1920, 1080], "fps": 30,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "minimal_tech"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "high"},
    },
    "kinetic-typography": {
        "description": "Vertical kinetic type reel template",
        "resolution": [1080, 1920], "fps": 30,
        "export": {"format": "mp4", "codec": "h264", "quality": "high"},
    },
    "minimal-tech": {
        "description": "Minimal tech: neutral, soft contrast, vertical",
        "resolution": [1080, 1920], "fps": 30,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "minimal_tech"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "high"},
    },
    "high-retention-short": {
        "description": "Punchy short-form: boosted contrast, -16 LUFS audio",
        "resolution": [1080, 1920], "fps": 30,
        "effects": [{"type": "grade", "target": "timeline",
                     "params": {"preset": "high_retention"}}],
        "export": {"format": "mp4", "codec": "h264", "quality": "high",
                   "normalize_audio": True, "loudness_target": -16.0},
    },
}


def get_project_preset(name: str) -> dict:
    key = name.strip().lower().replace("_", "-").replace(" ", "-")
    if key not in PROJECT_PRESETS:
        raise UsageError(f"Unknown project preset {name!r}. Available: "
                         + ", ".join(sorted(PROJECT_PRESETS)))
    return json.loads(json.dumps(PROJECT_PRESETS[key]))  # deep copy


def list_presets() -> list[dict]:
    rows = []
    for k, v in sorted(PROJECT_PRESETS.items()):
        rows.append({"preset": k,
                     "resolution": f"{v['resolution'][0]}x{v['resolution'][1]}",
                     "fps": v["fps"], "description": v["description"]})
    return rows
