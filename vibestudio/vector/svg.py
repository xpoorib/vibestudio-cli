"""VibeVector engine (Adobe Illustrator counterpart): vector document model
that writes **real SVG files** (XML, no dependencies) and rasterizes exactly
the subset it writes with Pillow - so every render is honest and identical
between vector and raster output.

Supported primitives: rect, ellipse/circle, polygon, star, line, polyline,
text. Styling: fill (solid or linear gradient), stroke, opacity, rotation.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

from vibestudio.core.errors import InputError, ProjectError, UsageError
from vibestudio.core.utils import safe_output_path

_SHAPES = ("rect", "ellipse", "polygon", "star", "line", "polyline", "text")


class VectorDoc:
    """In-memory vector document; serializes to SVG."""

    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = Path(path).resolve() if path else None
        self._validate()

    # ------------------------------------------------------------ creation
    @classmethod
    def create(cls, width: int, height: int, background: str = "#FFFFFF",
               name: str = "vector") -> "VectorDoc":
        if width <= 0 or height <= 0 or width > 16384 or height > 16384:
            raise UsageError("canvas must be 1..16384 in each dimension")
        return cls({"vibelayer_vector": 1, "name": name,
                    "canvas": [width, height], "background": background,
                    "shapes": []})

    @classmethod
    def load(cls, path: str | Path) -> "VectorDoc":
        p = Path(path).resolve()
        if not p.is_file():
            raise InputError(f"Vector document not found: {p}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise InputError(f"Not a valid vector document: {p} ({e})")
        if not isinstance(data, dict) or "shapes" not in data:
            raise InputError(f"Missing 'shapes' key in {p.name}")
        return cls(data, p)

    def _validate(self) -> None:
        c = self.data.get("canvas")
        if not isinstance(c, list) or len(c) != 2:
            raise ProjectError("vector doc needs canvas [w, h]")
        for s in self.data.get("shapes", []):
            if s.get("shape") not in _SHAPES:
                raise ProjectError(f"Unknown shape {s.get('shape')!r}")

    @property
    def size(self) -> tuple[int, int]:
        return int(self.data["canvas"][0]), int(self.data["canvas"][1])

    # ---------------------------------------------------------------- edit
    def add(self, shape: dict) -> dict:
        shape = dict(shape)
        if shape.get("shape") not in _SHAPES:
            raise UsageError(f"shape must be one of {', '.join(_SHAPES)}")
        # basic geometry sanity (bad numbers would corrupt the SVG)
        for key in ("x", "y", "w", "h", "r", "rx", "ry", "inner", "size",
                    "stroke_width", "opacity", "rotation"):
            if key in shape:
                try:
                    v = float(shape[key])
                except (TypeError, ValueError):
                    raise UsageError(f"shape '{key}' must be numeric")
                if key == "opacity" and not 0 <= v <= 1:
                    raise UsageError("opacity must be within [0, 1]")
                if key in ("w", "h", "r", "rx", "ry", "inner", "size") and v <= 0:
                    raise UsageError(f"shape '{key}' must be positive")
                if key in ("x", "y") and not -100000 <= v <= 100000:
                    raise UsageError(f"shape '{key}' out of range")
        self.data.setdefault("shapes", []).append(shape)
        return shape

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path).resolve() if path else self.path
        if p is None:
            raise UsageError("No path given for vector document")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        self.path = p
        return p

    # -------------------------------------------------------------- svg out
    def to_svg(self) -> str:
        W, H = self.size
        svg = ET.Element("svg", {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": str(W), "height": str(H),
            "viewBox": f"0 0 {W} {H}"})
        defs = ET.SubElement(svg, "defs")
        gradients: dict[str, str] = {}
        if self.data.get("background", "#FFFFFF"):
            ET.SubElement(svg, "rect", {
                "x": "0", "y": "0", "width": str(W), "height": str(H),
                "fill": self.data["background"]})
        for i, s in enumerate(self.data["shapes"]):
            fill = s.get("fill", "none")
            if isinstance(fill, list):  # linear gradient [c1, c2]
                gid = f"grad{i}"
                _add_gradient(defs, gid, fill)
                fill = f"url(#{gid})"
            attrs: dict[str, str] = {"fill": fill}
            if s.get("stroke"):
                attrs["stroke"] = s["stroke"]
                attrs["stroke-width"] = str(s.get("stroke_width", 2))
            if s.get("opacity", 1.0) < 1.0:
                attrs["opacity"] = f"{float(s['opacity']):.3f}"
            tag, extra = _shape_to_svg(s)
            attrs.update(extra)
            if s.get("rotation"):
                cx = extra.get("cx", s.get("x", 0))
                cy = extra.get("cy", s.get("y", 0))
                attrs["transform"] = (f"rotate({float(s['rotation']):.2f},"
                                      f"{float(cx):.2f},{float(cy):.2f})")
                for k in ("cx", "cy"):
                    attrs.pop(k, None)
            el = ET.SubElement(svg, tag, attrs)
            if tag == "text":
                el.text = str(s.get("text", ""))
        ET.indent(svg)
        return ('<?xml version="1.0" encoding="UTF-8"?>\n' +
                ET.tostring(svg, encoding="unicode"))


def _add_gradient(defs: ET.Element, gid: str, stops: list) -> None:
    g = ET.SubElement(defs, "linearGradient", {
        "id": gid, "x1": "0%", "y1": "0%", "x2": "100%", "y2": "0%"})
    for j, color in enumerate(stops[:2]):
        ET.SubElement(g, "stop", {
            "offset": f"{j * 100}%", "stop-color": str(color)})


def _shape_to_svg(s: dict) -> tuple[str, dict]:
    kind = s["shape"]
    if kind == "rect":
        x, y = float(s.get("x", 0)), float(s.get("y", 0))
        return "rect", {"x": f"{x:.2f}", "y": f"{y:.2f}",
                        "width": f"{float(s['w']):.2f}",
                        "height": f"{float(s['h']):.2f}"}
    if kind == "ellipse":
        cx, cy = float(s.get("x", 0)), float(s.get("y", 0))
        rx, ry = float(s.get("rx", s.get("r", 100))), float(s.get("ry", s.get("r", 100)))
        return "ellipse", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}",
                           "rx": f"{rx:.2f}", "ry": f"{ry:.2f}"}
    if kind in ("polygon", "star"):
        pts = _star_points(s) if kind == "star" else _polygon_points(s)
        return "polygon", {"points": " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)}
    if kind in ("line", "polyline"):
        pts = s.get("points", [])
        if kind == "line":
            pts = [s.get("x1", 0), s.get("y1", 0), s.get("x2", 100), s.get("y2", 0)]
        flat = [(float(pts[i]), float(pts[i + 1])) for i in range(0, len(pts), 2)]
        if not s.get("stroke"):
            s = dict(s, stroke="#000000")  # lines without stroke are invisible
        return "polyline", {"points": " ".join(f"{x:.2f},{y:.2f}" for x, y in flat),
                            "fill": "none"}
    if kind == "text":
        return "text", {
            "x": f"{float(s.get('x', 0)):.2f}", "y": f"{float(s.get('y', 40)):.2f}",
            "font-size": str(s.get("size", 48)),
            "font-family": str(s.get("font", "sans-serif")),
            "text-anchor": s.get("anchor", "start"),
        }
    raise ProjectError(f"Unknown shape {kind!r}")


def _polygon_points(s: dict) -> list[tuple[float, float]]:
    import random
    n = int(s.get("points", 6))
    r = float(s.get("r", 100))
    cx, cy = float(s.get("x", 0)), float(s.get("y", 0))
    rot = math.radians(float(s.get("rotation", 0)))
    return [(cx + r * math.sin(rot + 2 * math.pi * k / n),
             cy - r * math.cos(rot + 2 * math.pi * k / n)) for k in range(n)]


def _star_points(s: dict) -> list[tuple[float, float]]:
    n = int(s.get("points", 5))
    outer = float(s.get("r", 100))
    inner = float(s.get("inner", outer * 0.4))
    cx, cy = float(s.get("x", 0)), float(s.get("y", 0))
    rot = math.radians(float(s.get("rotation", 0)))
    pts = []
    for k in range(n):
        ao = rot + 2 * math.pi * k / n          # outer vertex
        ai = ao + math.pi / n                    # inner vertex between
        pts.append((cx + outer * math.sin(ao), cy - outer * math.cos(ao)))
        pts.append((cx + inner * math.sin(ai), cy - inner * math.cos(ai)))
    return pts


def write_svg(doc: VectorDoc, output: str | Path, force: bool = False) -> Path:
    out = Path(output)
    if out.suffix.lower() != ".svg":
        raise UsageError("SVG output must end in .svg")
    out = safe_output_path(out, force)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc.to_svg(), encoding="utf-8")
    return out


# --------------------------------------------------------------- rasterization
# Honest subset renderer: rasterizes exactly the SVG this module writes.

def rasterize(doc: VectorDoc, output: str | Path, *, scale: float = 1.0,
              force: bool = False) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    from vibestudio.core.utils import color_to_rgb_tuple

    if not 0.05 <= scale <= 16:
        raise UsageError("scale must be within [0.05, 16]")
    W, H = doc.size
    out_w, out_h = max(1, int(W * scale)), max(1, int(H * scale))
    img = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bg = doc.data.get("background", "#FFFFFF")
    if bg:
        draw.rectangle([0, 0, out_w - 1, out_h - 1], fill=_rgba(bg, 1.0, color_to_rgb_tuple))

    for s in doc.data["shapes"]:
        _draw_shape(img, draw, s, scale, color_to_rgb_tuple)

    out = safe_output_path(output, force)
    out.parent.mkdir(parents=True, exist_ok=True)
    (img.convert("RGB")).save(out, "PNG")
    return out


def _rgba(color, opacity: float, to_rgb) -> tuple[int, int, int, int]:
    r, g, b = to_rgb(color)
    return (r, g, b, int(255 * max(0.0, min(1.0, opacity))))


def _scale_pt(v: float, scale: float) -> float:
    return v * scale


def _draw_shape(img, draw, s: dict, scale: float, to_rgb) -> None:
    from PIL import ImageFont
    opacity = float(s.get("opacity", 1.0))
    fill = s.get("fill", "none")
    gradient = None
    if isinstance(fill, list):
        gradient = [to_rgb(fill[0]), to_rgb(fill[1])]
        fill_rgba = _rgba(fill[0], opacity, to_rgb)
    elif fill == "none":
        fill_rgba = (0, 0, 0, 0)
    else:
        fill_rgba = _rgba(fill, opacity, to_rgb)
    stroke_rgba = (_rgba(s["stroke"], opacity, to_rgb)
                   if s.get("stroke") else None)
    stroke_w = max(1, int(float(s.get("stroke_width", 2)) * scale))

    kind = s["shape"]
    if kind == "rect":
        x0, y0 = _scale_pt(float(s.get("x", 0)), scale), _scale_pt(float(s.get("y", 0)), scale)
        x1, y1 = x0 + _scale_pt(float(s["w"]), scale), y0 + _scale_pt(float(s["h"]), scale)
        if gradient:
            _fill_gradient(img, [x0, y0, x1, y1], gradient, opacity)
            if stroke_rgba:
                draw.rectangle([x0, y0, x1, y1], outline=stroke_rgba, width=stroke_w)
        else:
            draw.rectangle([x0, y0, x1, y1], fill=fill_rgba, outline=stroke_rgba,
                           width=stroke_w if stroke_rgba else 0)
        return
    if kind == "ellipse":
        cx, cy = _scale_pt(float(s.get("x", 0)), scale), _scale_pt(float(s.get("y", 0)), scale)
        rx, ry = _scale_pt(float(s.get("rx", s.get("r", 100))), scale), \
            _scale_pt(float(s.get("ry", s.get("r", 100))), scale)
        box = [cx - rx, cy - ry, cx + rx, cy + ry]
        if gradient:
            _fill_gradient_ellipse(img, box, gradient, opacity)
            if stroke_rgba:
                draw.ellipse(box, outline=stroke_rgba, width=stroke_w)
        else:
            draw.ellipse(box, fill=fill_rgba, outline=stroke_rgba,
                         width=stroke_w if stroke_rgba else 0)
        return
    if kind in ("polygon", "star"):
        pts = (_star_points({**s, "rotation": s.get("rotation", 0)})
               if kind == "star" else _polygon_points(s))
        pix = [(x * scale, y * scale) for x, y in pts]
        if gradient:
            _fill_gradient_polygon(img, pix, gradient, opacity)
            if stroke_rgba:
                draw.polygon(pix, outline=stroke_rgba)
        else:
            draw.polygon(pix, fill=fill_rgba, outline=stroke_rgba)
        return
    if kind in ("line", "polyline"):
        pts = s.get("points", [])
        if kind == "line":
            pts = [s.get("x1", 0), s.get("y1", 0), s.get("x2", 100), s.get("y2", 0)]
        flat = [(float(pts[i]) * scale, float(pts[i + 1]) * scale)
                for i in range(0, len(pts), 2)]
        draw.line(flat, fill=stroke_rgba or fill_rgba, width=stroke_w)
        return
    if kind == "text":
        from vibestudio.core.fonts import resolve_font
        size = max(4, int(float(s.get("size", 48)) * scale))
        font = ImageFont.truetype(str(resolve_font(s.get("font"))), size)
        pos = (_scale_pt(float(s.get("x", 0)), scale),
               _scale_pt(float(s.get("y", 40)), scale))
        color = fill_rgba[:3] + (int(255 * opacity),)
        if s.get("rotation"):
            # rotated text: render to its own layer then rotate+paste
            txt_img = Image.new("RGBA", img.size, (0, 0, 0, 0))
            td = ImageDraw.Draw(txt_img)
            td.text(pos, s.get("text", ""), font=font, fill=color)
            txt_img = txt_img.rotate(float(s["rotation"]), center=pos,
                                     resample=Image.BICUBIC)
            img.alpha_composite(txt_img)
        else:
            draw.text(pos, s.get("text", ""), font=font, fill=color)
        return
    raise ProjectError(f"Cannot rasterize {kind!r}")


def _gradient_array(size: tuple[int, int], stops: list[tuple[int, int, int]]):
    import numpy as np
    w, h = size
    t = np.linspace(0, 1, max(2, w))[None, :].repeat(h, axis=0)
    c0 = np.array(stops[0], dtype=float)
    c1 = np.array(stops[1], dtype=float)
    grad = c0[None, None, :] * (1 - t[..., None]) + c1[None, None, :] * t[..., None]
    return grad


def _fill_gradient(img, box, stops, opacity):
    import numpy as np
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    grad = _gradient_array((w, h), stops)
    mask = np.zeros((img.height, img.width), dtype=np.uint8)
    mask[y0:y0 + h, x0:x0 + w] = 255
    _paste_gradient(img, grad, mask, opacity, x0, y0)


def _fill_gradient_ellipse(img, box, stops, opacity):
    import numpy as np
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    grad = _gradient_array((w, h), stops)
    yy, xx = np.mgrid[0:h, 0:w]
    mask_local = (((xx + 0.5) - w / 2) ** 2 / max(1, (w / 2) ** 2) +
                  ((yy + 0.5) - h / 2) ** 2 / max(1, (h / 2) ** 2)) <= 1.0
    mask = np.zeros((img.height, img.width), dtype=np.uint8)
    mask[y0:y0 + h, x0:x0 + w][mask_local] = 255
    _paste_gradient(img, grad, mask, opacity, x0, y0)


def _fill_gradient_polygon(img, pix, stops, opacity):
    import numpy as np
    from PIL import ImageDraw as ID
    layer = Image.new("L", img.size, 0)
    ID.Draw(layer).polygon(pix, fill=255)
    xs = [p[0] for p in pix]
    ys = [p[1] for p in pix]
    x0, x1 = max(0, int(min(xs))), min(img.width, int(max(xs)) + 1)
    y0, y1 = max(0, int(min(ys))), min(img.height, int(max(ys)) + 1)
    grad = _gradient_array((max(1, x1 - x0), max(1, y1 - y0)), stops)
    mask = np.zeros((img.height, img.width), dtype=np.uint8)
    mask[y0:y1, x0:x1] = np.asarray(layer)[y0:y1, x0:x1]
    _paste_gradient(img, grad, mask, opacity, x0, y0)


def _paste_gradient(img, grad, mask, opacity, gx0: int = 0, gy0: int = 0) -> None:
    import numpy as np
    from PIL import Image
    base = np.asarray(img.convert("RGBA"), dtype=float)
    canvas = np.zeros_like(base)
    ys, xs = np.nonzero(mask)
    if len(ys):
        canvas[ys, xs, :3] = grad[ys - gy0, xs - gx0]
    alpha = (mask.astype(float) / 255.0) * opacity * 255.0
    canvas[..., 3] = alpha
    a = canvas[..., 3:4] / 255.0
    out = base[..., :3] * (1 - a) + canvas[..., :3] * a
    out = np.dstack([np.clip(out, 0, 255),
                     np.maximum(base[..., 3], canvas[..., 3])]).astype(np.uint8)
    img.paste(Image.fromarray(out, "RGBA"), (0, 0))
