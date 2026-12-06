"""High-level VibeImage operations used by the CLI: composites, thumbnails,
Instagram-safe framing with guides, batch processing."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.logs import get_logger
from vibestudio.core.utils import safe_output_path
from vibestudio.image import ops
from vibestudio.image.document import ImageDoc, composite, export

log = get_logger("vibestudio.image")

# Instagram safe zones (fraction of canvas side kept clear of text/logos)
IG_SAFE = {
    "feed-square": {"aspect": "1:1", "res": (1080, 1080), "safe": 0.92},
    "feed-portrait": {"aspect": "4:5", "res": (1080, 1350), "safe": 0.90},
    "reel": {"aspect": "9:16", "res": (1080, 1920), "safe": 0.86},
    "story": {"aspect": "9:16", "res": (1080, 1920), "safe": 0.86},
    "profile": {"aspect": "1:1", "res": (320, 320), "safe": 0.85},
}


def composite_images(images: list[str | Path], output: str | Path, *,
                     canvas: tuple[int, int] | None = None,
                     positions: list | None = None, sizes: list | None = None,
                     opacities: list[float] | None = None,
                     blend_modes: list[str] | None = None,
                     background: str = "#00000000", force: bool = False) -> Path:
    """Stack images with alpha compositing (bottom -> top)."""
    if not images:
        raise UsageError("composite requires at least one input image")
    loaded = []
    for p in images:
        path = Path(p)
        if not path.is_file():
            raise InputError(f"Image not found: {path}")
        loaded.append(ops.load_image(path))
    if canvas is None:
        canvas = (max(i.width for i in loaded), max(i.height for i in loaded))
    doc = ImageDoc.create(canvas[0], canvas[1], background)
    for i, img in enumerate(loaded):
        layer: dict = {"type": "image", "src": str(images[i])}
        if sizes and i < len(sizes) and sizes[i]:
            layer["fit"] = list(sizes[i])
        if positions and i < len(positions) and positions[i]:
            layer["position"] = list(positions[i])
        else:
            layer["position"] = [(canvas[0] - (sizes[i][0] if sizes and sizes[i] else img.width)) // 2,
                                 (canvas[1] - (sizes[i][1] if sizes and sizes[i] else img.height)) // 2]
        if opacities and i < len(opacities) and opacities[i] is not None:
            layer["opacity"] = float(opacities[i])
        if blend_modes and i < len(blend_modes) and blend_modes[i]:
            layer["blend"] = blend_modes[i]
        doc.data["layers"].append(layer)
    out = safe_output_path(output, force)
    return export(doc, out)


def create_thumbnail(input_path: str | Path, output: str | Path, *,
                     preset: str = "reel", title: str | None = None,
                     subtitle: str | None = None, style: str | None = None,
                     accent: str = "#22D3EE", force: bool = False,
                     draw_guides: bool = False) -> Path:
    """Build an Instagram-safe thumbnail from an image + typography."""
    cfg = IG_SAFE.get(preset)
    if not cfg:
        raise UsageError(f"Unknown preset {preset!r}. Available: {', '.join(IG_SAFE)}")
    src = Path(input_path)
    if not src.is_file():
        raise InputError(f"Image not found: {src}")
    img = ops.load_image(src)
    W, H = cfg["res"]
    base = ops.pad_to(img.convert("RGB"), (W, H), color="#0B0F19", fit="cover")
    base = base.convert("RGBA")

    doc = ImageDoc.create(W, H, "#00000000")
    # darkened scrim so text pops (real gradient layer)
    doc.data["layers"].append({
        "type": "gradient", "start": 0,
        "gradient": {"kind": "linear", "from": "#000000", "to": "#000000",
                     "angle": 90, "opacity": 0.35},
        "mask": {"shape": "rect", "feather": int(H * 0.25)},
    })
    # place the image below the scrim
    doc.data["layers"].insert(0, {"type": "image", "src": str(src),
                                  "fit": [W, H], "position": [0, 0]})
    if title:
        doc.data["layers"].append({
            "type": "text", "start": 0,
            "text": {"text": title, "font_size": max(36, W // 12), "bold": True,
                     "color": "#FFFFFF", "stroke_width": 2,
                     "stroke_color": "#000000", "align": "center"},
            "position": "center", "anchor": "center",
        })
    if subtitle:
        doc.data["layers"].append({
            "type": "text", "start": 0,
            "text": {"text": subtitle, "font_size": max(22, W // 22), "bold": False,
                     "color": accent, "align": "center"},
            "position": [W // 2, int(H * 0.62)], "anchor": "center",
        })
    result = composite(doc)

    out = safe_output_path(output, force)
    if draw_guides:
        result = _draw_safe_guides(result, cfg["safe"])
    fmt = out.suffix.lstrip(".").lower()
    if fmt in ("jpg", "jpeg"):
        result.convert("RGB").save(out, "JPEG", quality=92, optimize=True)
    elif fmt == "webp":
        result.save(out, "WEBP", quality=92)
    else:
        result.save(out, "PNG", optimize=True)
    log.info("Thumbnail written: %s (%dx%d, preset %s)", out, W, H, preset)
    return out


def _draw_safe_guides(img: Image.Image, safe_fraction: float) -> Image.Image:
    """Draw Instagram safe-zone guides (for composition checking)."""
    img = img.copy()
    d = ImageDraw.Draw(img)
    W, H = img.size
    mx = int(W * (1 - safe_fraction) / 2)
    my = int(H * (1 - safe_fraction) / 2)
    # inner safe rect
    d.rectangle([mx, my, W - mx - 1, H - my - 1], outline="#22D3EE", width=2)
    # UI hazard zones (top/bottom strips on reels)
    d.rectangle([0, 0, W - 1, int(H * 0.08)], outline="#F43F5E", width=2)
    d.rectangle([0, int(H * 0.88), W - 1, H - 1], outline="#F43F5E", width=2)
    return img


def batch_process(inputs: list[str | Path], output_dir: str | Path, *,
                  ops_spec: dict, suffix: str = "", force: bool = False) -> list[Path]:
    """Apply the same operation spec to many images (batch processing).

    Without an explicit suffix/format the output keeps the input stem but a
    '_vibe' suffix is added so processed files never shadow their sources or
    collide with a second pass into the same folder.
    """
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    fmt = ops_spec.get("format")
    effective_suffix = suffix if suffix else ("" if fmt else "_vibe")
    for p in inputs:
        src = Path(p)
        if not src.is_file():
            raise InputError(f"Image not found: {src}")
        img = ops.load_image(src)
        img = _apply_op_spec(img, ops_spec)
        name = src.stem + effective_suffix + (f".{fmt}" if fmt else src.suffix)
        out = safe_output_path(outdir / name, force)
        fmtkey = (fmt or src.suffix.lstrip(".")).lower()
        if fmtkey in ("jpg", "jpeg"):
            img.convert("RGB").save(out, "JPEG",
                                    quality=int(ops_spec.get("quality", 92)))
        elif fmtkey == "webp":
            img.save(out, "WEBP", quality=int(ops_spec.get("quality", 92)))
        else:
            img.save(out, "PNG", optimize=True)
        written.append(out)
        log.info("batch: %s -> %s", src.name, out.name)
    return written


def _apply_op_spec(img: Image.Image, spec: dict) -> Image.Image:
    """Ordered adjustment pipeline shared by batch and single-image ops."""
    if spec.get("crop"):
        c = spec["crop"]
        img = ops.crop(img, int(c[0]), int(c[1]), int(c[2]), int(c[3]))
    if spec.get("aspect"):
        img = ops.crop_aspect(img, spec["aspect"], spec.get("anchor", "center"))
    if spec.get("resize"):
        img = ops.resize(img, tuple(spec["resize"]), spec.get("resample", "lanczos"))
    if spec.get("rotate"):
        img = img.rotate(-float(spec["rotate"]), expand=True,
                         resample=Image.BICUBIC)
    if spec.get("flip_horizontal"):
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    if spec.get("flip_vertical"):
        img = img.transpose(Image.FLIP_TOP_BOTTOM)
    adj = {k: spec[k] for k in ("brightness", "contrast", "saturation", "gamma",
                                "sharpen", "temp", "hue", "exposure")
           if k in spec}
    if adj:
        # reuse real filter semantics from the video grade engine
        from vibestudio.video.color import eq_filters
        params = dict(adj)
        # emulate via the same math as document.apply_adjustments
        from vibestudio.image.document import apply_adjustments
        img = apply_adjustments(img, params)
    if spec.get("blur"):
        img = ops.blur(img, float(spec["blur"]))
    return img
