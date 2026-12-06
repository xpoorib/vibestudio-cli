"""VibeImage document model: layers, masks, blend modes, compositing.

A .vibeimage JSON file describes a stack of layers (image / text / shape /
gradient / adjustment) composited with real Pillow operations. Masks are
grayscale images (or generated shapes) multiplied into layer alpha.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from vibestudio.core.errors import InputError, UsageError, ProjectError
from vibestudio.core.fonts import resolve_font
from vibestudio.core.utils import (
    load_json, atomic_write_json, parse_color, color_to_rgb_tuple,
)

BLEND_MODES = (
    "normal", "multiply", "screen", "overlay", "darken", "lighten",
    "color-dodge", "color-burn", "hard-light", "soft-light", "difference",
    "exclusion",
)


class ImageDoc:
    """Layered image document."""

    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = path
        self._validate()

    @classmethod
    def create(cls, width: int, height: int, background: str = "#00000000",
               name: str = "untitled") -> "ImageDoc":
        return cls({
            "format": "vibeimage", "version": 1, "name": name,
            "canvas": {"width": int(width), "height": int(height),
                       "background": parse_color(background, "#00000000")},
            "layers": [],
        })

    @classmethod
    def load(cls, path: str | Path) -> "ImageDoc":
        p = Path(path)
        if not p.is_file():
            raise InputError(f"Image document not found: {p}")
        data = load_json(p)
        return cls(data, p)

    def _validate(self) -> None:
        c = self.data.get("canvas")
        if not c or int(c.get("width", 0)) <= 0 or int(c.get("height", 0)) <= 0:
            raise ProjectError("canvas.width/height must be positive")
        for i, layer in enumerate(self.data.get("layers", [])):
            if layer.get("type") not in ("image", "text", "shape", "gradient",
                                         "adjustment"):
                raise ProjectError(f"Layer {i}: unknown type {layer.get('type')!r}")
            if layer.get("blend") and layer["blend"] not in BLEND_MODES:
                raise ProjectError(
                    f"Layer {i}: unknown blend {layer['blend']!r}. "
                    f"Available: {', '.join(BLEND_MODES)}")

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path) if path else self.path
        if p is None:
            raise ProjectError("Document has no path; pass one to save().")
        atomic_write_json(p, self.data)
        return p

    @property
    def size(self) -> tuple[int, int]:
        c = self.data["canvas"]
        return int(c["width"]), int(c["height"])


# --------------------------------------------------------------- layer render

def _hex_alpha(color: str) -> tuple[int, int, int, int]:
    v = parse_color(color, "#FFFFFF").lstrip("#")
    # allow #RRGGBBAA via 8-digit input
    raw = str(color).strip().lstrip("#")
    if len(raw) == 8:
        return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16), int(v[6:8], 16)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16), 255


def _load_mask(spec: dict, size: tuple[int, int]) -> Image.Image:
    """Mask: file path or generated shape ('rect','ellipse','rounded')."""
    w, h = size
    if spec.get("file"):
        p = Path(spec["file"])
        if not p.is_file():
            raise InputError(f"Mask file not found: {p}")
        m = Image.open(p).convert("L")
        if m.size != (w, h):
            m = m.resize((w, h), Image.LANCZOS)
        return m
    if spec.get("shape"):
        shape = spec["shape"]
        img = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(img)
        inset = int(spec.get("feather", 0))
        box = [inset, inset, w - 1 - inset, h - 1 - inset]
        if shape == "ellipse":
            d.ellipse(box, fill=255)
        elif shape == "rounded":
            d.rounded_rectangle(box, radius=int(spec.get("radius", min(w, h) // 8)),
                                fill=255)
        else:
            d.rectangle(box, fill=255)
        if spec.get("feather"):
            img = img.filter(ImageFilter.GaussianBlur(float(spec["feather"])))
        return img
    raise UsageError("Mask needs 'file' or 'shape'.")


def render_layer(layer: dict, doc: ImageDoc) -> Image.Image:
    """Render one layer at full canvas size (RGBA)."""
    W, H = doc.size
    ltype = layer["type"]
    if ltype == "image":
        src = Path(layer.get("src", ""))
        if not src.is_file():
            raise InputError(f"Image layer source not found: {src}")
        img = Image.open(src).convert("RGBA")
        if layer.get("fit"):
            img = img.resize((int(layer["fit"][0]), int(layer["fit"][1])),
                             Image.LANCZOS)
        if layer.get("flip_horizontal"):
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if layer.get("flip_vertical"):
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        px, py = layer.get("position", [0, 0])
        out.alpha_composite(img, (int(px), int(py)))
        return out
    if ltype == "text":
        from vibestudio.motion.layers import render_text_layer
        layer = dict(layer)
        layer.setdefault("start", 0)
        txt = render_text_layer(layer, 0.0, (W, H))
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        pos = layer.get("position", [W // 2, H // 2])
        if isinstance(pos, str):
            from vibestudio.core.utils import parse_position
            px, py = parse_position(pos, (W, H), txt.size)
        elif isinstance(pos, (list, tuple)) and pos and isinstance(pos[0], str):
            from vibestudio.core.utils import parse_position
            px, py = parse_position(",".join(str(v) for v in pos), (W, H), txt.size)
        else:
            px, py = int(pos[0]), int(pos[1])
            if layer.get("anchor", "center") == "center":
                px -= txt.width // 2
                py -= txt.height // 2
        out.alpha_composite(txt, (int(px), int(py)))
        return out
    if ltype == "shape":
        from vibestudio.motion.layers import render_shape_layer
        layer = dict(layer)
        layer.setdefault("start", 0)
        sh = render_shape_layer(layer, 0.0, (W, H))
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if sh.size != (W, H):
            px, py = layer.get("position", [0, 0])
            out.alpha_composite(sh, (int(px), int(py)))
        else:
            out.alpha_composite(sh)
        return out
    if ltype == "gradient":
        from vibestudio.motion.layers import render_gradient_layer
        return render_gradient_layer(layer, 0.0, (W, H))
    if ltype == "adjustment":
        return Image.new("RGBA", (W, H), (0, 0, 0, 0))
    raise UsageError(f"Unknown layer type {ltype!r}")


def _apply_blend(bottom: np.ndarray, top_rgba: np.ndarray, mode: str) -> np.ndarray:
    """Perceptually-correct alpha compositing with a blend function."""
    tb = top_rgba.astype(np.float32)
    bb = bottom.astype(np.float32)
    ta = tb[..., 3:4] / 255.0
    b_rgb = bb[..., :3] / 255.0
    t_rgb = tb[..., :3] / 255.0
    if mode == "multiply":
        blended = b_rgb * t_rgb
    elif mode == "screen":
        blended = 1 - (1 - b_rgb) * (1 - t_rgb)
    elif mode == "overlay":
        blended = np.where(b_rgb <= 0.5, 2 * b_rgb * t_rgb,
                           1 - 2 * (1 - b_rgb) * (1 - t_rgb))
    elif mode == "darken":
        blended = np.minimum(b_rgb, t_rgb)
    elif mode == "lighten":
        blended = np.maximum(b_rgb, t_rgb)
    elif mode == "color-dodge":
        blended = b_rgb / np.clip(1 - t_rgb, 1e-4, 1)
    elif mode == "color-burn":
        blended = 1 - (1 - b_rgb) / np.clip(t_rgb, 1e-4, 1)
    elif mode == "hard-light":
        blended = np.where(t_rgb <= 0.5, 2 * b_rgb * t_rgb,
                           1 - 2 * (1 - b_rgb) * (1 - t_rgb))
    elif mode == "soft-light":
        blended = np.where(t_rgb <= 0.5,
                           b_rgb - (1 - 2 * t_rgb) * b_rgb * (1 - b_rgb),
                           2 * b_rgb * t_rgb + b_rgb ** 2 * (1 - 2 * t_rgb) - b_rgb)
    elif mode == "difference":
        blended = np.abs(b_rgb - t_rgb)
    elif mode == "exclusion":
        blended = b_rgb + t_rgb - 2 * b_rgb * t_rgb
    else:
        blended = t_rgb
    blended = np.clip(blended, 0, 1)
    out_rgb = (b_rgb * (1 - ta) + blended * ta) * 255
    out_a = np.clip(bb[..., 3:4] + tb[..., 3:4] * (1 - bb[..., 3:4] / 255.0), 0, 255)
    return np.dstack([np.clip(out_rgb, 0, 255), out_a]).astype(np.uint8)


def apply_adjustments(img: Image.Image, params: dict) -> Image.Image:
    """Real pixel adjustments (levels/curves equivalents) via numpy."""
    from vibestudio.video.color import eq_filters
    filters = eq_filters(params)
    if not filters:
        return img
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
    rgb = arr[..., :3]
    b = float(params.get("brightness", 0.0))
    c = float(params.get("contrast", 1.0))
    g = float(params.get("gamma", 1.0))
    s = float(params.get("saturation", 1.0))
    rgb = (rgb - 0.5) * c + 0.5 + b
    rgb = np.clip(rgb, 0, 1)
    if g != 1.0:
        rgb = np.clip(rgb, 0, 1) ** (1.0 / g)
    if s != 1.0:
        gray = rgb.mean(axis=2, keepdims=True)
        rgb = np.clip(gray + (rgb - gray) * s, 0, 1)
    if params.get("curves"):
        # monotone cubic-ish interpolation of control points (numpy LUT)
        pts = sorted((p[0] / 255.0, p[1] / 255.0) for p in params["curves"])
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if xs[0] > 0:
            xs.insert(0, 0.0); ys.insert(0, ys[0] * 0.05)
        if xs[-1] < 1:
            xs.append(1.0); ys.append(min(1.0, ys[-1] + (1 - ys[-1]) * 0.05))
        lut = np.interp(np.linspace(0, 1, 256), xs, ys)
        lut = np.clip(lut, 0, 1)
        idx = (rgb * 255).astype(np.int32).clip(0, 255)
        rgb = lut[idx]
    out = np.dstack([np.clip(rgb, 0, 1) * 255, arr[..., 3:4] * 255]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def composite(doc: ImageDoc) -> Image.Image:
    """Composite all layers bottom-to-top with masks, opacity, blends."""
    W, H = doc.size
    bg = doc.data["canvas"].get("background", "#00000000")
    base = Image.new("RGBA", (W, H), _hex_alpha(bg))
    for layer in doc.data.get("layers", []):
        if layer.get("visible") is False:
            continue
        if layer["type"] == "adjustment":
            # adjustment layer affects everything below (flattened so far)
            params = layer.get("adjustments", {})
            base = apply_adjustments(base, params)
            continue
        img = render_layer(layer, doc)
        op = float(layer.get("opacity", 1.0))
        if op < 1.0:
            a = img.split()[3].point(lambda v: int(v * op))
            img.putalpha(a)
        mask = layer.get("mask")
        if mask:
            m = _load_mask(mask, (W, H))
            a = img.split()[3]
            # mask (0-255) modulates layer alpha; mask strength in [0,1]
            strength = float(mask.get("strength", 1.0))
            m = m.point(lambda v, s=strength: int(v * s))
            from PIL import ImageChops
            img.putalpha(ImageChops.multiply(a, m))
        blend = layer.get("blend", "normal")
        if blend != "normal":
            base_np = _apply_blend(np.asarray(base), np.asarray(img), blend)
            base = Image.fromarray(base_np, "RGBA")
        else:
            base.alpha_composite(img)
    return base


def export(doc: ImageDoc, output: str | Path, format_hint: str | None = None,
           quality: int = 95) -> Path:
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    img = composite(doc)
    fmt = (format_hint or out.suffix.lstrip(".")).lower()
    aliases = {"jpg": "jpeg", "tif": "tiff", "webp": "webp"}
    fmt = aliases.get(fmt, fmt or "png")
    if fmt == "jpeg":
        img = img.convert("RGB")
        img.save(out, "JPEG", quality=quality, optimize=True)
    elif fmt == "png":
        img.save(out, "PNG", optimize=True)
    elif fmt == "webp":
        img.save(out, "WEBP", quality=quality)
    else:
        img.save(out, fmt.upper())
    return out
