"""Layer renderers: text, shape, image, video, particles, gradient.

Each renderer draws a layer at a given time into an RGBA PIL image sized to
the canvas (transparent where empty). Transform (position/scale/rotation)
is applied by the renderer loop, effects afterwards.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.fonts import resolve_font
from vibestudio.core.utils import color_to_rgb_tuple


def render_text_layer(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image:
    """Render a text layer. Supports multiline, stroke, weight, tracking.

    `animation: {type: typewriter}` reveals characters over `reveal_s`.
    """
    cfg = layer.get("text", {})
    text = str(cfg.get("text", ""))
    if not text:
        return Image.new("RGBA", canvas, (0, 0, 0, 0))
    font_size = int(cfg.get("font_size", 64))
    bold = bool(cfg.get("bold", False))
    color = color_to_rgb_tuple(cfg.get("color", "#FFFFFF"))
    stroke_w = int(cfg.get("stroke_width", 0))
    stroke_color = color_to_rgb_tuple(cfg.get("stroke_color", "#000000"))
    align = cfg.get("align", "center")
    line_spacing = float(cfg.get("line_spacing", 1.2))
    tracking = float(cfg.get("tracking", 0.0))
    font_path = resolve_font(cfg.get("font", "DejaVu Sans"), bold)
    try:
        font = ImageFont.truetype(str(font_path), font_size)
    except OSError as e:
        raise InputError(f"Cannot load font {font_path}: {e}")

    anim = layer.get("animation") or {}
    shown = text
    if anim.get("type") == "typewriter":
        reveal = float(anim.get("reveal_s", 1.5))
        start = float(layer.get("start", 0.0))
        n = max(0, int(len(text) * min(1.0, max(0.0, (t - start) / reveal))))
        shown = text[:n]
        if anim.get("cursor"):
            shown += "_" if (int((t - start) * 2) % 2 == 0) else ""

    lines = shown.split("\n")
    # measure
    widths = []
    for line in lines:
        if tracking == 0:
            widths.append(font.getbbox(line)[2] - font.getbbox(line)[0] if line else 0)
        else:
            widths.append(int(sum(font.getbbox(ch)[2] - font.getbbox(ch)[0] + tracking
                                  for ch in line)))
    line_h = int(font_size * line_spacing)
    total_h = line_h * len(lines)
    w = max(1, max(widths) + stroke_w * 2 + 4)
    h = max(1, total_h + stroke_w * 2 + 4)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    y = stroke_w
    for line, lw in zip(lines, widths):
        if align == "left":
            x = stroke_w
        elif align == "right":
            x = w - stroke_w - lw
        else:
            x = (w - lw) // 2
        if tracking == 0:
            draw.text((x, y), line, font=font, fill=color + (255,),
                      stroke_width=stroke_w, stroke_fill=stroke_color + (255,))
        else:
            cx = x
            for ch in line:
                draw.text((cx, y), ch, font=font, fill=color + (255,),
                          stroke_width=stroke_w, stroke_fill=stroke_color + (255,))
                cx += font.getbbox(ch)[2] - font.getbbox(ch)[0] + tracking
        y += line_h
    return img


def render_shape_layer(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image:
    cfg = layer.get("shape", {})
    kind = cfg.get("kind", "rect")
    size = cfg.get("size", (300, 120))
    if isinstance(size, (int, float)):
        size = (size, size)
    w, h = int(size[0]), int(size[1])
    w, h = max(1, w), max(1, h)
    fill = color_to_rgb_tuple(cfg.get("fill", "#FFFFFF")) + (255,)
    stroke = color_to_rgb_tuple(cfg.get("stroke_color", "#FFFFFF")) + (255,)
    stroke_w = int(cfg.get("stroke_width", 0))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    radius = int(cfg.get("radius", 0))
    if kind == "rect":
        if radius > 0:
            draw.rounded_rectangle([stroke_w // 2, stroke_w // 2, w - 1 - stroke_w // 2,
                                    h - 1 - stroke_w // 2], radius=radius,
                                   fill=fill if cfg.get("fill") else None,
                                   outline=stroke if stroke_w else None,
                                   width=stroke_w)
        else:
            draw.rectangle([stroke_w // 2, stroke_w // 2, w - 1 - stroke_w // 2,
                            h - 1 - stroke_w // 2],
                           fill=fill if cfg.get("fill") else None,
                           outline=stroke if stroke_w else None, width=stroke_w)
    elif kind == "ellipse":
        draw.ellipse([stroke_w // 2, stroke_w // 2, w - 1 - stroke_w // 2,
                      h - 1 - stroke_w // 2],
                     fill=fill if cfg.get("fill") else None,
                     outline=stroke if stroke_w else None, width=stroke_w)
    elif kind == "line":
        draw.line([0, h // 2, w, h // 2], fill=fill, width=max(1, stroke_w or 2))
    elif kind == "triangle":
        draw.polygon([(w // 2, 0), (w, h), (0, h)], fill=fill)
    elif kind == "progress_bar":
        # real animated progress bar: fill fraction driven by time or keyframes
        from vibestudio.motion.comp import layer_visible
        start = float(layer.get("start", 0.0))
        dur = float(layer.get("duration") or 2.0)
        frac = max(0.0, min(1.0, (t - start) / dur))
        bg = color_to_rgb_tuple(cfg.get("track_color", "#333333")) + (255,)
        draw.rounded_rectangle([0, 0, w - 1, h - 1], radius=radius or h // 2, fill=bg)
        fw = max(2, int(w * frac))
        draw.rounded_rectangle([0, 0, fw - 1, h - 1], radius=radius or h // 2, fill=fill)
    else:
        raise UsageError(f"Unknown shape kind {kind!r} (rect|ellipse|line|triangle|progress_bar)")
    return img


def render_gradient_layer(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image:
    cfg = layer.get("gradient", {})
    kind = cfg.get("kind", "linear")
    c1 = color_to_rgb_tuple(cfg.get("from", "#000000"))
    c2 = color_to_rgb_tuple(cfg.get("to", "#FFFFFF"))
    angle = float(cfg.get("angle", 90))
    w, h = canvas
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    if kind == "radial":
        cx, cy = w / 2, h / 2
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(1.0, min(w, h) / 2)
        d = np.clip(d, 0, 1)
    else:
        rad = math.radians(angle)
        d = (xx * math.cos(rad) + yy * math.sin(rad))
        d = (d - d.min()) / max(1e-6, d.max() - d.min())
    rgb = np.dstack([c1[i] + (c2[i] - c1[i]) * d for i in range(3)])
    alpha = np.full((h, w, 1), float(cfg.get("opacity", 1.0)) * 255)
    arr = np.clip(np.dstack([rgb, alpha]), 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def render_image_layer(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image:
    cfg = layer.get("image", {})
    path = Path(cfg.get("src", ""))
    if not path.is_file():
        raise InputError(f"Image layer source not found: {path}")
    img = Image.open(path).convert("RGBA")
    if cfg.get("fit_size"):
        img = img.resize((int(cfg["fit_size"][0]), int(cfg["fit_size"][1])),
                         Image.LANCZOS)
    return img


def render_video_layer(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image:
    """Video layer: decodes the real frame at t via OpenCV."""
    import cv2
    cfg = layer.get("video", {})
    path = str(cfg.get("src", ""))
    if not Path(path).is_file():
        raise InputError(f"Video layer source not found: {path}")
    start = float(layer.get("start", 0.0))
    local_t = max(0.0, t - start)
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise InputError(f"Cannot open video {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    idx = int(local_t * fps)
    if cfg.get("loop") and n > 0:
        idx = idx % n
    idx = min(idx, max(0, n - 1))
    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return Image.new("RGBA", canvas, (0, 0, 0, 0))
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(rgb).convert("RGBA")
    return img


def render_particles_layer(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image:
    """Deterministic particle simulation (seeded, reproducible)."""
    cfg = layer.get("particles", {})
    count = int(cfg.get("count", 120))
    seed = int(cfg.get("seed", 42))
    speed = float(cfg.get("speed", 40.0))
    gravity = float(cfg.get("gravity", -20.0))
    size_range = cfg.get("size", (2, 6))
    color = color_to_rgb_tuple(cfg.get("color", "#FFFFFF"))
    fade = float(cfg.get("fade", 1.0))
    spawn = cfg.get("spawn", "bottom")   # bottom|center|top|random
    drift = float(cfg.get("drift", 10.0))
    lifetime = float(cfg.get("lifetime", 4.0))
    w, h = canvas
    rng = np.random.default_rng(seed)
    sizes = rng.uniform(size_range[0], size_range[1], count)
    xs = rng.uniform(0, w, count)
    if spawn == "bottom":
        ys0 = rng.uniform(h * 0.9, h, count)
        vy = rng.uniform(0.4, 1.0, count) * speed
        vx = rng.uniform(-drift, drift, count)
    elif spawn == "top":
        ys0 = rng.uniform(0, h * 0.1, count)
        vy = -rng.uniform(0.4, 1.0, count) * speed
        vx = rng.uniform(-drift, drift, count)
    elif spawn == "center":
        ang = rng.uniform(0, 2 * math.pi, count)
        r = rng.uniform(0, min(w, h) / 2)
        xs = cx0 = w / 2 + r * np.cos(ang)
        ys0 = h / 2 + r * np.sin(ang)
        vy = rng.uniform(0.3, 1.0, count) * speed * np.sin(ang)
        vx = rng.uniform(0.3, 1.0, count) * speed * np.cos(ang)
    else:
        ys0 = rng.uniform(0, h, count)
        vy = rng.uniform(-0.3, 0.3, count) * speed
        vx = rng.uniform(-drift, drift, count)
    yy = ys0 + vy * t + 0.5 * gravity * t * t
    xx = xs + vx * t
    life = (t % lifetime) / lifetime
    alpha = int(255 * fade * (1 - life))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if alpha > 4:
        for x, y, s in zip(xx, yy, sizes):
            if 0 <= x < w and 0 <= y < h:
                draw.ellipse([x - s / 2, y - s / 2, x + s / 2, y + s / 2],
                             fill=color + (alpha,))
    return img


def render_adjustment_layer(layer: dict, t: float, base: Image.Image) -> Image.Image:
    """Adjustment layer: applies eq to everything composited below it."""
    from vibestudio.video.color import eq_filters
    from vibestudio.rendering.stages import atempo_chain  # noqa: F401 (unused)
    params = layer.get("adjustments", {})
    filters = eq_filters(params)
    if not filters:
        return base
    # eq filter semantics approximated with PIL/numpy (same math as ffmpeg eq)
    arr = np.asarray(base.convert("RGBA"), dtype=np.float32) / 255.0
    b = float(params.get("brightness", 0.0))
    c = float(params.get("contrast", 1.0))
    g = float(params.get("gamma", 1.0))
    s = float(params.get("saturation", 1.0))
    rgb = arr[..., :3]
    rgb = (rgb - 0.5) * c + 0.5 + b
    rgb = np.clip(rgb, 0, 1)
    if g != 1.0:
        rgb = np.clip(rgb, 0, 1) ** (1.0 / g)
    if s != 1.0:
        gray = rgb.mean(axis=2, keepdims=True)
        rgb = np.clip(gray + (rgb - gray) * s, 0, 1)
    out = np.dstack([rgb * 255, arr[..., 3:4]]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


RENDERERS = {
    "text": render_text_layer,
    "shape": render_shape_layer,
    "gradient": render_gradient_layer,
    "image": render_image_layer,
    "video": render_video_layer,
    "particles": render_particles_layer,
}
