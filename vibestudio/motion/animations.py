"""Animation presets - real keyframe generators.

`expand_animation` converts an `animation` block on a layer into concrete
keyframes (or sub-layers for kinetic typography) before rendering.
"""

from __future__ import annotations

import copy
from pathlib import Path

from vibestudio.core.fonts import resolve_font


def expand_animation(layer: dict, canvas: tuple[int, int], fps: float) -> list[dict]:
    """Return the resolved layer list for a layer with an animation preset."""
    anim = layer.get("animation") or {}
    atype = anim.get("type")
    if not atype or atype == "none":
        return [layer]
    if atype == "kinetic":
        return _kinetic(layer, canvas, anim)
    resolved = copy.deepcopy(layer)
    start = float(resolved.get("start", 0.0))
    dur = anim.get("duration", 0.5)
    delay = float(anim.get("delay", 0.0))
    kf = resolved.setdefault("keyframes", {})
    t0 = start + delay
    pos = _resolve_position(resolved, canvas)

    if atype == "pop":
        kf.setdefault("scale", [
            {"t": t0, "v": 0.0, "ease": "out"},
            {"t": t0 + dur * 0.7, "v": 1.12, "ease": "out"},
            {"t": t0 + dur, "v": 1.0, "ease": "inout"},
        ])
        kf.setdefault("opacity", [{"t": t0, "v": 0.0, "ease": "out"},
                                  {"t": t0 + dur * 0.5, "v": 1.0, "ease": "linear"}])
    elif atype == "fade_in":
        kf.setdefault("opacity", [{"t": t0, "v": 0.0, "ease": "out"},
                                  {"t": t0 + dur, "v": 1.0, "ease": "linear"}])
    elif atype == "fade_out":
        ld = float(resolved.get("duration") or 2.0)
        end = start + ld
        kf.setdefault("opacity", [{"t": 0, "v": 1.0, "ease": "linear"},
                                  {"t": end - dur - delay, "v": 1.0, "ease": "linear"},
                                  {"t": end - delay, "v": 0.0, "ease": "in"}])
    elif atype in ("slide_up", "slide_down", "slide_left", "slide_right"):
        dist = float(anim.get("distance", 120))
        dx, dy = {"slide_up": (0, dist), "slide_down": (0, -dist),
                  "slide_left": (dist, 0), "slide_right": (-dist, 0)}[atype]
        kf.setdefault("position", [
            {"t": t0, "v": [pos[0] + dx, pos[1] + dy], "ease": "expo_out"},
            {"t": t0 + dur, "v": list(pos), "ease": "out"},
        ])
        kf.setdefault("opacity", [{"t": t0, "v": 0.0, "ease": "out"},
                                  {"t": t0 + dur * 0.6, "v": 1.0, "ease": "linear"}])
    elif atype == "spin":
        turns = float(anim.get("turns", 1.0))
        ld = float(resolved.get("duration") or 2.0)
        kf.setdefault("rotation", [{"t": start, "v": 0.0, "ease": "inout"},
                                   {"t": start + ld, "v": 360.0 * turns,
                                    "ease": "linear"}])
    elif atype == "bounce":
        kf.setdefault("scale", [
            {"t": t0, "v": 0.0, "ease": "out"},
            {"t": t0 + dur, "v": 1.0, "ease": "bounce"},
        ])
        kf.setdefault("opacity", [{"t": t0, "v": 0.0, "ease": "out"},
                                  {"t": t0 + dur * 0.3, "v": 1.0, "ease": "linear"}])
    elif atype == "zoom_in":
        kf.setdefault("scale", [{"t": start, "v": 1.0, "ease": "linear"},
                                {"t": start + float(resolved.get("duration") or 2.0),
                                 "v": 1.25, "ease": "linear"}])
    elif atype == "zoom_out":
        kf.setdefault("scale", [{"t": start, "v": 1.25, "ease": "linear"},
                                {"t": start + float(resolved.get("duration") or 2.0),
                                 "v": 1.0, "ease": "linear"}])
    elif atype == "typewriter":
        resolved.setdefault("animation", {"type": "typewriter",
                                          "reveal_s": anim.get("reveal_s", 1.5),
                                          "cursor": anim.get("cursor", True)})
    else:
        raise ValueError(f"Unknown animation type {atype!r}")
    return [resolved]


def _resolve_position(layer: dict, canvas: tuple[int, int]) -> tuple[float, float]:
    from vibestudio.motion.comp import layer_position
    return layer_position(layer, 0.0, canvas)


def _kinetic(layer: dict, canvas: tuple[int, int], anim: dict) -> list[dict]:
    """Kinetic typography: per-word pop layers laid out with real font metrics."""
    from PIL import ImageFont
    cfg = layer.get("text", {})
    text = str(cfg.get("text", ""))
    font_size = int(cfg.get("font_size", 96))
    bold = bool(cfg.get("bold", True))
    font_path = resolve_font(cfg.get("font", "DejaVu Sans"), bold)
    font = ImageFont.truetype(str(font_path), font_size)
    line_spacing = float(cfg.get("line_spacing", 1.25))
    start = float(layer.get("start", 0.0))
    stagger = float(anim.get("stagger", 0.12))
    pop_dur = float(anim.get("duration", 0.45))
    color = cfg.get("color", "#FFFFFF")
    stroke_w = int(cfg.get("stroke_width", 0))
    stroke_color = cfg.get("stroke_color", "#000000")

    lines = text.split("\n")
    space_w = font.getbbox(" ")[2] - font.getbbox(" ")[0]
    line_h = int(font_size * line_spacing)

    # layout: compute each word's bbox and line block size (real metrics)
    layout = []  # (line_idx, word, x_offset_in_line)
    line_widths = []
    for li, line in enumerate(lines):
        words = line.split()
        x = 0
        lw = 0
        for w in words:
            bb = font.getbbox(w)
            ww = bb[2] - bb[0]
            layout.append((li, w, x))
            x += ww + space_w
        lw = max(0, x - space_w)
        line_widths.append(lw)
    total_h = line_h * len(lines)

    anchor = layer.get("position")
    if anchor and isinstance(anchor, (list, tuple)) and not isinstance(anchor[0], str):
        ax, ay = float(anchor[0]), float(anchor[1])
    else:
        ax, ay = canvas[0] / 2, canvas[1] / 2

    layers: list[dict] = []
    for i, (li, word, x_off) in enumerate(layout):
        bb = font.getbbox(word)
        word_w = bb[2] - bb[0]
        # word CENTER x: line start + offset + half word width
        lx = ax - line_widths[li] / 2 + x_off + word_w / 2
        ly = ay - total_h / 2 + li * line_h + line_h / 2
        t0 = start + i * stagger
        wl = {
            "name": f"word_{i}",
            "type": "text",
            "start": start,
            "duration": layer.get("duration"),
            "text": {
                "text": word,
                "font_size": font_size,
                "bold": bold,
                "font": cfg.get("font", "DejaVu Sans"),
                "color": color,
                "stroke_width": stroke_w,
                "stroke_color": stroke_color,
                "align": "center",
            },
            "position": [lx, ly],
            "keyframes": {
                "scale": [
                    {"t": t0, "v": 0.0, "ease": "out"},
                    {"t": t0 + pop_dur * 0.7, "v": 1.15, "ease": "out"},
                    {"t": t0 + pop_dur, "v": 1.0, "ease": "inout"},
                ],
                "opacity": [
                    {"t": t0, "v": 0.0, "ease": "out"},
                    {"t": t0 + pop_dur * 0.5, "v": 1.0, "ease": "linear"},
                ],
            },
        }
        for fx in layer.get("effects", []):
            wl.setdefault("effects", []).append(copy.deepcopy(fx))
        layers.append(wl)
    return layers


# ------------------------------------------------------------- comp builders

def build_kinetic_title(text: str, resolution=(1080, 1920), fps=30.0,
                        duration=3.0, color="#FFFFFF", background="#0A0E1A",
                        font_size=110, accent="#22D3EE") -> dict:
    """Kinetic typography title comp."""
    layers = [
        {"name": "bg", "type": "gradient", "start": 0,
         "gradient": {"kind": "radial", "from": background, "to": "#000000",
                      "opacity": 1.0}},
        {"name": "accent_bar", "type": "shape", "start": duration - 0.8,
         "duration": 0.8,
         "shape": {"kind": "rect", "size": (int(resolution[0] * 0.3), 10),
                   "fill": accent, "radius": 5},
         "position": "center",
         "keyframes": {"scale": [{"t": duration - 0.8, "v": 0.0, "ease": "out"},
                                 {"t": duration - 0.4, "v": 1.0, "ease": "inout"}],
                       "opacity": [{"t": duration - 0.8, "v": 0.0, "ease": "out"},
                                   {"t": duration - 0.6, "v": 1.0, "ease": "linear"}]}},
        {"name": "title", "type": "text", "start": 0.15,
         "duration": duration - 0.15,
         "text": {"text": text, "font_size": font_size, "bold": True,
                  "color": color, "stroke_width": 0, "align": "center"},
         "position": "center",
         "animation": {"type": "kinetic", "stagger": 0.10, "duration": 0.45},
         "effects": [{"type": "glow", "params": {"intensity": 0.7, "radius": 10}}]},
    ]
    return {"comp": {"name": "kinetic_title", "resolution": list(resolution),
                     "fps": float(fps), "duration": float(duration),
                     "background": None, "layers": layers}}


def build_lower_third(text: str, sub: str = "", resolution=(1080, 1920), fps=30.0,
                      duration=4.0, accent="#22D3EE", text_color="#FFFFFF") -> dict:
    """Animated lower third: accent bar slides in, text fades up."""
    w, h = resolution
    bar_w, bar_h = int(w * 0.62), 8
    y = int(h * 0.78)
    layers = [
        {"name": "backing", "type": "shape", "start": 0.0, "duration": duration,
         "shape": {"kind": "rect", "size": (int(w * 0.72), 190),
                   "fill": "#101728", "radius": 18},
         "position": [int(w / 2), y - 40],
         "animation": {"type": "slide_up", "duration": 0.5, "distance": 60},
         "effects": [{"type": "shadow", "params": {"blur": 24, "opacity": 0.5}}]},
        {"name": "accent", "type": "shape", "start": 0.25, "duration": duration - 0.25,
         "shape": {"kind": "rect", "size": (bar_w, bar_h), "fill": accent, "radius": 4},
         "position": [int(w / 2), y + 62],
         "animation": {"type": "slide_left", "duration": 0.45, "distance": bar_w}},
        {"name": "title", "type": "text", "start": 0.35, "duration": duration - 0.35,
         "text": {"text": text, "font_size": 64, "bold": True, "color": text_color,
                  "align": "center"},
         "position": [int(w / 2), y - 66],
         "animation": {"type": "slide_up", "duration": 0.4, "distance": 30}},
    ]
    if sub:
        layers.append({
            "name": "sub", "type": "text", "start": 0.55, "duration": duration - 0.55,
            "text": {"text": sub, "font_size": 38, "bold": False,
                     "color": "#B8C4D9", "align": "center"},
            "position": [int(w / 2), y + 8],
            "animation": {"type": "fade_in", "duration": 0.4},
        })
    return {"comp": {"name": "lower_third", "resolution": list(resolution),
                     "fps": float(fps), "duration": float(duration),
                     "background": None, "layers": layers}}


def build_intro(title: str, subtitle: str = "", logo: str | None = None,
                resolution=(1080, 1920), fps=30.0, duration=3.5,
                style: str = "dark_tech") -> dict:
    """Intro sequence: background, logo/logo reveal, kinetic title, subtitle."""
    styles = {
        "dark_tech": {"bg": "#0A0E1A", "accent": "#22D3EE", "text": "#F8FAFC",
                      "particles": "#38BDF8"},
        "neon_cyberpunk": {"bg": "#0B0316", "accent": "#E879F9", "text": "#FDF4FF",
                           "particles": "#22D3EE"},
        "minimal_tech": {"bg": "#0F172A", "accent": "#F59E0B", "text": "#F1F5F9",
                         "particles": "#64748B"},
    }
    s = styles.get(style, styles["dark_tech"])
    w, h = resolution
    layers = [
        {"name": "bg", "type": "gradient", "start": 0, "duration": duration,
         "gradient": {"kind": "linear", "from": s["bg"], "to": "#000000",
                      "angle": 60}},
        {"name": "particles", "type": "particles", "start": 0, "duration": duration,
         "particles": {"count": 90, "speed": 50, "spawn": "bottom", "color": s["particles"],
                       "size": (2, 5), "lifetime": 3.5, "drift": 14}},
    ]
    ly = int(h * 0.42)
    if logo:
        layers.append({
            "name": "logo", "type": "image", "start": 0.2, "duration": duration - 0.2,
            "image": {"src": logo},
            "position": [w // 2, int(h * 0.30)],
            "animation": {"type": "pop", "duration": 0.6},
            "effects": [{"type": "glow", "params": {"intensity": 0.8, "radius": 12}}],
        })
        ly = int(h * 0.55)
    layers.append({
        "name": "title", "type": "text", "start": 0.5, "duration": duration - 0.5,
        "text": {"text": title, "font_size": 88, "bold": True, "color": s["text"],
                 "align": "center"},
        "position": [w // 2, ly],
        "animation": {"type": "kinetic", "stagger": 0.09, "duration": 0.4},
        "effects": [{"type": "glow", "params": {"intensity": 0.6, "radius": 10}}],
    })
    if subtitle:
        layers.append({
            "name": "subtitle", "type": "text", "start": 1.0,
            "duration": duration - 1.0,
            "text": {"text": subtitle, "font_size": 42, "bold": False,
                     "color": "#94A3B8", "align": "center"},
            "position": [w // 2, ly + 130],
            "animation": {"type": "slide_up", "duration": 0.5, "distance": 40},
        })
    layers.append({
        "name": "line", "type": "shape", "start": 1.2, "duration": duration - 1.2,
        "shape": {"kind": "rect", "size": (int(w * 0.5), 6), "fill": s["accent"],
                  "radius": 3},
        "position": [w // 2, ly + 210],
        "animation": {"type": "slide_left", "duration": 0.5,
                      "distance": int(w * 0.5)},
    })
    return {"comp": {"name": "intro", "resolution": list(resolution),
                     "fps": float(fps), "duration": float(duration),
                     "background": None, "layers": layers}}


def build_outro(text: str, logo: str | None = None, resolution=(1080, 1920),
                fps=30.0, duration=3.0, accent="#22D3EE") -> dict:
    w, h = resolution
    layers = [
        {"name": "bg", "type": "gradient", "start": 0, "duration": duration,
         "gradient": {"kind": "radial", "from": "#0A0E1A", "to": "#000000"}},
    ]
    y = int(h * 0.5)
    if logo:
        layers.append({
            "name": "logo", "type": "image", "start": 0.1, "duration": duration - 0.1,
            "image": {"src": logo}, "position": [w // 2, int(h * 0.36)],
            "animation": {"type": "zoom_in", },
            "effects": [{"type": "glow", "params": {"intensity": 0.7, "radius": 12}}],
        })
        y = int(h * 0.58)
    layers.append({
        "name": "text", "type": "text", "start": 0.4, "duration": duration - 0.4,
        "text": {"text": text, "font_size": 60, "bold": True, "color": "#F8FAFC",
                 "align": "center"},
        "position": [w // 2, y],
        "animation": {"type": "fade_in", "duration": 0.6},
    })
    layers.append({
        "name": "bar", "type": "shape", "start": 0.8, "duration": duration - 0.8,
        "shape": {"kind": "rect", "size": (int(w * 0.35), 6), "fill": accent,
                  "radius": 3},
        "position": [w // 2, y + 90],
        "animation": {"type": "slide_left", "duration": 0.5, "distance": int(w * 0.35)},
    })
    return {"comp": {"name": "outro", "resolution": list(resolution),
                     "fps": float(fps), "duration": float(duration),
                     "background": None, "layers": layers}}


def build_logo_reveal(image: str, resolution=(1080, 1920), fps=30.0,
                      duration=3.0) -> dict:
    w, h = resolution
    return {"comp": {
        "name": "logo_reveal", "resolution": list(resolution), "fps": float(fps),
        "duration": float(duration), "background": "#05070D",
        "layers": [
            {"name": "logo", "type": "image", "start": 0.15, "duration": duration - 0.15,
             "image": {"src": image}, "position": [w // 2, h // 2],
             "animation": {"type": "pop", "duration": 0.7},
             "effects": [{"type": "glow", "params": {"intensity": 0.9, "radius": 14}},
                         {"type": "shadow", "params": {"blur": 18, "opacity": 0.6}}]},
            {"name": "ring", "type": "shape", "start": 0.0, "duration": duration,
             "shape": {"kind": "ellipse", "size": (int(w * 0.5), int(w * 0.5)),
                       "stroke_color": "#22D3EE", "stroke_width": 3},
             "position": [w // 2, h // 2],
             "keyframes": {"scale": [{"t": 0.0, "v": 0.3, "ease": "out"},
                                     {"t": 1.2, "v": 1.05, "ease": "inout"}],
                           "opacity": [{"t": 0.0, "v": 0.9, "ease": "linear"},
                                       {"t": 1.2, "v": 0.0, "ease": "linear"}]},
             "animation": {"type": "spin", "turns": 0.5}},
        ]}}
