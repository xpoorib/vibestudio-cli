"""Color grading: preset-based grades, LUT (.cube) support, manual EQ.

All grades compile to real FFmpeg filter chains (eq/colorbalance/curves/
colorchannelmixer/unsharp) that execute during rendering.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.core.errors import UsageError, InputError

_PRESETS_FILE = Path(__file__).parent.parent / "presets" / "data" / "grades.json"


def load_grade_presets() -> dict:
    try:
        return json.loads(_PRESETS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def grade_preset(name: str) -> dict:
    presets = load_grade_presets()
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    if key not in presets:
        raise UsageError(
            f"Unknown grade preset {name!r}. Available: "
            + ", ".join(sorted(presets)))
    return presets[key]


def effects_to_filters(effect: dict) -> list[str]:
    """Convert an effect dict (type: grade|lut|eq) into ffmpeg filters."""
    etype = effect.get("type", "eq")
    params = effect.get("params", {})
    if etype == "grade":
        preset = grade_preset(params.get("preset", "cinematic")
                              if params else "cinematic")
        return list(preset["filters"])
    if etype == "lut":
        path = params.get("path") or effect.get("path")
        if not path:
            raise UsageError("LUT effect requires params.path")
        p = Path(path)
        if not p.is_file():
            raise InputError(f"LUT file not found: {p}")
        if p.suffix.lower() != ".cube":
            raise UsageError("Only .cube LUT files are supported.")
        return [f"lut3d='{str(p).replace(chr(92), '/')}'"]
    if etype == "eq":
        return eq_filters(params)
    raise UsageError(f"Unknown effect type {etype!r} (grade|lut|eq).")


def eq_filters(params: dict) -> list[str]:
    """Manual adjustments -> real ffmpeg filters."""
    out: list[str] = []
    if not params:
        return out
    allowed = ("brightness", "contrast", "saturation", "gamma", "sharpen",
               "temp", "hue", "exposure", "curves")
    unknown = [k for k in params if k not in allowed]
    if unknown:
        raise UsageError(
            f"Unknown eq params: {', '.join(unknown)}. Allowed: {', '.join(allowed)}")
    eq_parts = []
    if "brightness" in params:
        eq_parts.append(f"brightness={_c(params['brightness'], -1.0, 1.0)}")
    if "contrast" in params:
        eq_parts.append(f"contrast={_c(params['contrast'], 0.0, 3.0)}")
    if "saturation" in params:
        eq_parts.append(f"saturation={_c(params['saturation'], 0.0, 3.0)}")
    if "gamma" in params:
        eq_parts.append(f"gamma={_c(params['gamma'], 0.1, 10.0)}")
    if "exposure" in params:
        eq_parts.append(f"exposure={_c(params['exposure'], -3.0, 3.0)}")
    if "hue" in params:
        out.append(f"hue=h={_c(params['hue'], -180, 180)}")
    if "temp" in params:
        t = _c(params["temp"], -1.0, 1.0)
        out.append(f"colorbalance=rs={t * 0.25:.4f}:bs={-t * 0.25:.4f}")
    if eq_parts:
        out.append("eq=" + ":".join(eq_parts))
    if "sharpen" in params:
        amt = _c(params["sharpen"], 0.0, 3.0)
        if amt > 0:
            out.append(f"unsharp=5:5:{amt:.3f}")
    if "curves" in params:
        out.append(curves_filter(params["curves"]))
    return out


def curves_filter(points: list, channel: str = "all") -> str:
    """Tone curve from control points [[in,out],...] (0..255) -> ffmpeg curves."""
    if not isinstance(points, list) or len(points) < 2:
        raise UsageError("curves needs >= 2 [in, out] control points (0..255)")
    mapped = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise UsageError(f"curves point {pt!r} must be [in, out]")
        x, y = _c(pt[0], 0, 255), _c(pt[1], 0, 255)
        mapped.append((x / 255.0, y / 255.0))
    mapped.sort()
    if mapped[0][0] > 0:
        mapped.insert(0, (0.0, mapped[0][1] * 0.0 if mapped[0][1] > 0 else 0.0))
        mapped[0] = (0.0, mapped[1][1] * 0.05)
    if mapped[-1][0] < 1:
        mapped.append((1.0, min(1.0, mapped[-1][1] + (1 - mapped[-1][1]) * 0.05)))
    pts = " ".join(f"{x:.4f}/{y:.4f}" for x, y in mapped)
    if channel not in ("all", "r", "g", "b"):
        raise UsageError("curves channel must be all|r|g|b")
    if channel == "all":
        return f"curves='{pts}'"
    return f"curves={channel}='{pts}'"


def _c(v, lo, hi) -> float:
    v = float(v)
    if v < lo or v > hi:
        raise UsageError(f"Value {v} out of range [{lo}, {hi}]")
    return v
