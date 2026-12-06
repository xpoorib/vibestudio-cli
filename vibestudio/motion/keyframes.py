"""Keyframes and easing - the interpolation core of VibeMotion."""

from __future__ import annotations

import math


def ease(t: float, kind: str = "linear") -> float:
    """Apply an easing curve to t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    if kind in ("linear", "none", None):
        return t
    if kind == "in":
        return t * t
    if kind == "out":
        return 1 - (1 - t) * (1 - t)
    if kind == "inout":
        if t < 0.5:
            return 2 * t * t
        return 1 - 2 * (1 - t) * (1 - t)
    if kind == "sine":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    if kind == "back":
        # easeOutBack: overshoot then settle at 1
        c1, c3 = 1.70158, 2.70158
        u = t - 1
        return 1 + c3 * u * u * u + c1 * u * u
    if kind == "bounce":
        n1, d1 = 7.5625, 2.75
        if t < 1 / d1:
            return n1 * t * t
        if t < 2 / d1:
            t2 = t - 1.5 / d1
            return n1 * t2 * t2 + 0.75
        if t < 2.5 / d1:
            t2 = t - 2.25 / d1
            return n1 * t2 * t2 + 0.9375
        t2 = t - 2.625 / d1
        return n1 * t2 * t2 + 0.984375
    if kind == "elastic":
        if t <= 0:
            return 0
        if t >= 1:
            return 1
        c4 = 2 * math.pi / 3
        return (2 ** (-10 * t)) * math.sin((t * 10 - 0.75) * c4) + 1
    if kind == "expo_out":
        return 1 - (2 ** (-10 * t)) if t < 1 else 1.0
    raise ValueError(f"Unknown easing {kind!r}")


EASINGS = ("linear", "in", "out", "inout", "sine", "back", "bounce",
           "elastic", "expo_out")


def _norm_value(v):
    """Normalize a keyframe value into a tuple of floats."""
    if isinstance(v, (int, float)):
        return (float(v),)
    return tuple(float(x) for x in v)


def eval_keyframes(track: list | None, t: float, default):
    """Evaluate a keyframe track [{t, v, ease}] at time t.

    - No track -> default.
    - t before first -> first value.
    - t after last -> last value.
    - Between keys -> eased interpolation (per-component for vectors).
    """
    if not track:
        return default
    keys = sorted(track, key=lambda k: float(k["t"]))
    if t <= float(keys[0]["t"]):
        v = _norm_value(keys[0]["v"])
        return v[0] if len(v) == 1 else v
    if t >= float(keys[-1]["t"]):
        v = _norm_value(keys[-1]["v"])
        return v[0] if len(v) == 1 else v
    for a, b in zip(keys, keys[1:]):
        ta, tb = float(a["t"]), float(b["t"])
        if ta <= t <= tb:
            span = (tb - ta) or 1e-6
            f = ease((t - ta) / span, a.get("ease", "linear"))
            va, vb = _norm_value(a["v"]), _norm_value(b["v"])
            n = max(len(va), len(vb))
            va = (va * n) if len(va) < n else va
            vb = (vb * n) if len(vb) < n else vb
            out = tuple(a_ + (b_ - a_) * f for a_, b_ in zip(va, vb))
            return out[0] if len(out) == 1 else out
    return _norm_value(keys[-1]["v"])


def make_keyframes(prop_values: list[tuple[float, float]], ease_kind: str = "out") -> list:
    """Helper: [(time, value), ...] -> keyframe track."""
    return [{"t": float(t), "v": v, "ease": ease_kind} for t, v in prop_values]
