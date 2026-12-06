"""Image adjustments and operations: crop, resize, rotate, flip, pad,
sharpen, blur, background removal (local rembg model when installed,
GrabCut-free edge fallback otherwise - honestly labeled)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from vibestudio.core.errors import InputError, UsageError, DependencyError
from vibestudio.core.utils import color_to_rgb_tuple
from vibestudio.core.logs import get_logger

log = get_logger("vibestudio.image.ops")


def load_image(path: str | Path) -> Image.Image:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"Image not found: {p}")
    try:
        img = Image.open(p)
        img.load()
    except Exception as e:
        raise InputError(f"Cannot decode image {p.name}: {e}",
                         hint="The file may be corrupt or not an image.")
    return img


def resize(img: Image.Image, size: tuple[int, int], method: str = "lanczos") -> Image.Image:
    methods = {"lanczos": Image.LANCZOS, "nearest": Image.NEAREST,
               "bilinear": Image.BILINEAR, "bicubic": Image.BICUBIC}
    if method not in methods:
        raise UsageError(f"Unknown resample method {method!r}")
    return img.resize((max(1, int(size[0])), max(1, int(size[1]))), methods[method])


def crop(img: Image.Image, x: int, y: int, w: int, h: int) -> Image.Image:
    W, H = img.size
    if w <= 0 or h <= 0:
        raise UsageError("Crop width/height must be positive")
    if x < 0 or y < 0 or x + w > W or y + h > H:
        raise UsageError(
            f"Crop box ({x},{y},{w}x{h}) exceeds image bounds {W}x{H}")
    return img.crop((x, y, x + w, y + h))


def crop_aspect(img: Image.Image, aspect: str, anchor: str = "center") -> Image.Image:
    """Center-crop to an aspect ratio like '9:16', '1:1', '16:9'."""
    try:
        aw, ah = (float(v) for v in aspect.split(":"))
    except ValueError:
        raise UsageError(f"Invalid aspect {aspect!r}. Use W:H like 9:16 or 1:1.")
    W, H = img.size
    target = aw / ah
    cur = W / H
    if abs(cur - target) < 1e-6:
        return img
    if cur > target:  # too wide
        nw = int(H * target)
        if anchor == "center":
            x0 = (W - nw) // 2
        elif anchor == "left":
            x0 = 0
        else:
            x0 = W - nw
        return img.crop((x0, 0, x0 + nw, H))
    nh = int(W / target)
    if anchor == "center":
        y0 = (H - nh) // 2
    elif anchor == "top":
        y0 = 0
    else:
        y0 = H - nh
    return img.crop((0, y0, W, y0 + nh))


def pad_to(img: Image.Image, size: tuple[int, int], color: str = "#000000",
           fit: str = "contain") -> Image.Image:
    """Fit image into size, padding with color (or crop with 'cover')."""
    rgb = color_to_rgb_tuple(color)
    W, H = int(size[0]), int(size[1])
    if fit == "cover":
        scale = max(W / img.width, H / img.height)
        nw, nh = int(img.width * scale + 0.5), int(img.height * scale + 0.5)
        img = img.resize((nw, nh), Image.LANCZOS)
        x0 = (nw - W) // 2
        y0 = (nh - H) // 2
        return img.crop((x0, y0, x0 + W, y0 + H))
    scale = min(W / img.width, H / img.height)
    nw, nh = max(1, int(img.width * scale)), max(1, int(img.height * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGB" if img.mode == "RGB" else "RGBA",
                       (W, H), rgb + ((255,) if img.mode != "RGB" else ()))
    canvas.paste(img, ((W - nw) // 2, (H - nh) // 2))
    return canvas


def sharpen(img: Image.Image, amount: float = 1.0) -> Image.Image:
    if amount <= 0:
        return img
    return img.filter(ImageFilter.UnsharpMask(radius=2, percent=int(amount * 100),
                                              threshold=3))


def blur(img: Image.Image, radius: float = 2.0) -> Image.Image:
    if radius <= 0:
        return img
    return img.filter(ImageFilter.GaussianBlur(radius))


# ------------------------------------------------------------ background removal

def remove_background(img: Image.Image, *, model: str = "auto",
                      tolerance: float = 0.28) -> tuple[Image.Image, str]:
    """Background removal. Two honest modes:

    - 'rembg'  : local u2net model (pip install vibestudio[rembg]).
    - 'edge'   : deterministic flood-fill from the borders using LAB color
                 distance + morphological cleanup. Works well on uniform
                 backgrounds (product shots); labeled as such in output.

    Returns (RGBA image with alpha, mode_used).
    """
    if model in ("auto", "rembg"):
        try:
            from rembg import remove as _rembg_remove  # optional dependency
        except ImportError:
            if model == "rembg":
                raise DependencyError(
                    "rembg is not installed.",
                    hint="pip install vibestudio[rembg] - downloads a local "
                         "u2net model, no cloud involved.")
        else:
            out = _rembg_remove(img)
            return out.convert("RGBA"), "rembg(u2net)"
    return _edge_background_removal(img, tolerance), "edge(uniform-bg)"


def _edge_background_removal(img: Image.Image, tolerance: float) -> Image.Image:
    """Flood-fill background removal from image borders (uniform bg)."""
    import cv2
    rgba = np.asarray(img.convert("RGBA"))
    h, w = rgba.shape[:2]
    # median border color = assumed background
    border = np.concatenate([rgba[0, :, :3], rgba[-1, :, :3],
                             rgba[:, 0, :3], rgba[:, -1, :3]]).astype(np.float32)
    med = np.median(border, axis=0)
    dist = np.linalg.norm(rgba[..., :3].astype(np.float32) - med, axis=2)
    similar = (dist < tolerance * 120).astype(np.uint8)
    # flood fill from border seeds to catch connected background regions
    ff_mask = np.zeros((h + 2, w + 2), np.uint8)
    rgb = cv2.cvtColor(rgba[..., :3], cv2.COLOR_RGB2BGR)
    flood = np.zeros((h, w), np.uint8)
    step = max(1, min(w, h) // 32)
    seeds = []
    for x in range(0, w, step):
        seeds += [(x, 0), (x, h - 1)]
    for y in range(0, h, step):
        seeds += [(0, y), (w - 1, y)]
    diff = int(max(1, tolerance * 40))
    lo = (diff,) * 3
    hi = (diff,) * 3
    flags = cv2.FLOODFILL_MASK_ONLY | (255 << 8)
    for sx, sy in seeds:
        if flood[sy, sx] == 0 and similar[sy, sx]:
            cv2.floodFill(rgb.copy(), ff_mask, (sx, sy), 0, lo, hi, flags)
            flood |= ff_mask[1:-1, 1:-1]
            ff_mask[:] = 0
    combined = ((flood > 0) | (similar > 0)).astype(np.uint8)
    # morphological cleanup: close holes, remove specks
    kernel = np.ones((5, 5), np.uint8)
    combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel)
    combined = cv2.morphologyEx(combined, cv2.MORPH_OPEN, kernel)
    alpha = ((1 - combined) * 255).astype(np.uint8)
    alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
    out = rgba.copy()
    out[..., 3] = alpha
    return Image.fromarray(out, "RGBA")
