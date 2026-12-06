"""Layer effects implemented with NumPy + Pillow (glow, blur, shadow, wave,
vignette, scanlines, pixelate, outline). All operate on RGBA frames."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter


def apply_effect(img: Image.Image, fx: dict) -> Image.Image:
    etype = fx["type"]
    params = fx.get("params", {})
    if etype == "glow":
        return glow(img, float(params.get("intensity", 0.7)),
                    float(params.get("radius", 8)))
    if etype == "blur":
        return img.filter(ImageFilter.GaussianBlur(float(params.get("radius", 4))))
    if etype == "shadow":
        return drop_shadow(img, float(params.get("offset_x", 6)),
                           float(params.get("offset_y", 6)),
                           float(params.get("blur", 8)),
                           float(params.get("opacity", 0.6)))
    if etype == "wave":
        return wave(img, float(params.get("amplitude", 6)),
                    float(params.get("wavelength", 60)),
                    float(params.get("speed", 1.0)), params.get("t", 0.0))
    if etype == "vignette":
        return vignette(img, float(params.get("strength", 0.5)))
    if etype == "scanlines":
        return scanlines(img, int(params.get("spacing", 4)),
                         float(params.get("opacity", 0.25)))
    if etype == "pixelate":
        return pixelate(img, int(params.get("block", 12)))
    if etype == "outline":
        return outline(img, params.get("color", "#FFFFFF"),
                       int(params.get("width", 3)))
    if etype == "chroma-key":
        return chroma_key(img, params.get("color", "#00FF00"),
                          float(params.get("similarity", 0.12)),
                          float(params.get("blend", 0.03)))
    raise ValueError(f"Unknown layer effect {etype!r}")


def chroma_key(img: Image.Image, color: str = "#00FF00",
               similarity: float = 0.12, blend: float = 0.03) -> Image.Image:
    """Per-frame chroma keying on RGBA (real keying, alpha output)."""
    from vibestudio.core.utils import color_to_rgb_tuple
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    key = np.array(color_to_rgb_tuple(color), dtype=np.float32)
    dist = np.linalg.norm(arr[..., :3] - key[None, None, :], axis=2) / 441.67
    soft = np.clip((dist - similarity) / max(1e-4, blend + similarity), 0, 1)
    arr[..., 3] = np.clip(arr[..., 3] * soft, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def glow(img: Image.Image, intensity: float = 0.7, radius: float = 8) -> Image.Image:
    """Bloom: blurred bright-pass added back over the image."""
    intensity = max(0.0, min(1.0, intensity))
    rgba = np.asarray(img.convert("RGBA"), dtype=np.float32)
    # bright pass on RGB weighted by alpha
    lum = rgba[..., :3].mean(axis=2) * (rgba[..., 3] / 255.0)
    bright = np.clip((lum - 90) / 165.0, 0, 1)[..., None] * rgba[..., :3]
    bright_img = Image.fromarray(np.dstack([bright.astype(np.uint8),
                                            (rgba[..., 3:4] * 0.9).astype(np.uint8)[..., 0]]),
                                 "RGBA")
    halo = bright_img.filter(ImageFilter.GaussianBlur(radius))
    halo_np = np.asarray(halo, dtype=np.float32)
    a = (halo_np[..., 3:4] / 255.0) * intensity
    out_rgb = np.clip(rgba[..., :3] + halo_np[..., :3] * a, 0, 255)
    out_a = np.clip(rgba[..., 3] + halo_np[..., 3] * intensity, 0, 255)
    out = np.dstack([out_rgb, out_a[..., None]]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def drop_shadow(img: Image.Image, offset_x: float = 6, offset_y: float = 6,
                blur: float = 8, opacity: float = 0.6) -> Image.Image:
    w, h = img.size
    canvas = Image.new("RGBA", (w + int(abs(offset_x)) + 2 * int(blur) + 4,
                                h + int(abs(offset_y)) + 2 * int(blur) + 4),
                       (0, 0, 0, 0))
    alpha = img.split()[3]
    shadow = Image.new("RGBA", img.size, (0, 0, 0, int(255 * opacity)))
    shadow.putalpha(alpha.point(lambda a: int(a * opacity)))
    ox = int(blur) + 2 + max(0, int(offset_x))
    oy = int(blur) + 2 + max(0, int(offset_y))
    canvas.alpha_composite(shadow, (ox, oy))
    canvas = canvas.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(img, (int(blur) + 2 + min(0, int(offset_x)),
                                 int(blur) + 2 + min(0, int(offset_y))))
    return canvas


def wave(img: Image.Image, amplitude: float = 6, wavelength: float = 60,
         speed: float = 1.0, t: float = 0.0) -> Image.Image:
    """Sinusoidal horizontal displacement (real distortion via remap)."""
    arr = np.asarray(img.convert("RGBA"))
    h, w = arr.shape[:2]
    ys = np.arange(h)[:, None].astype(np.float32)
    phase = 2 * np.pi * t * speed
    dx = amplitude * np.sin(2 * np.pi * ys / max(1.0, wavelength) + phase)
    xs = np.arange(w)[None, :].astype(np.float32) + dx
    xs = np.clip(xs, 0, w - 1)
    x0 = np.floor(xs).astype(int)
    x1 = np.clip(x0 + 1, 0, w - 1)
    frac = (xs - x0)[..., None]
    out = arr[:, x0] * (1 - frac) + arr[:, x1] * frac
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def vignette(img: Image.Image, strength: float = 0.5) -> Image.Image:
    strength = max(0.0, min(1.0, strength))
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = (w - 1) / 2, (h - 1) / 2
    d = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2) / np.sqrt(2)
    mask = 1.0 - strength * np.clip(d, 0, 1) ** 2
    arr[..., :3] = np.clip(arr[..., :3] * mask[..., None], 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def scanlines(img: Image.Image, spacing: int = 4, opacity: float = 0.25) -> Image.Image:
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32)
    h, w = arr.shape[:2]
    dark = 1.0 - opacity
    rows = (np.arange(h) % spacing == 0)
    arr[rows, :3] *= dark
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def pixelate(img: Image.Image, block: int = 12) -> Image.Image:
    w, h = img.size
    small = img.resize((max(1, w // max(1, block)), max(1, h // max(1, block))),
                       Image.NEAREST)
    return small.resize((w, h), Image.NEAREST)


def outline(img: Image.Image, color: str = "#FFFFFF", width: int = 3) -> Image.Image:
    from vibestudio.core.utils import color_to_rgb_tuple
    rgb = color_to_rgb_tuple(color)
    alpha = img.split()[3]
    stroke = alpha.filter(ImageFilter.MaxFilter(width * 2 + 1))
    layer = Image.new("RGBA", img.size, rgb + (0,))
    layer.putalpha(stroke)
    layer.alpha_composite(img)
    return layer
