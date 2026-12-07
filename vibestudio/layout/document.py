"""VibeLayout engine (Adobe InDesign counterpart): multi-page documents
(title cards, storyboards, one-pagers) rendered with the real VibeImage
layer pipeline and exported to a **real multi-page PDF** (or PNG pages).

Documents are schema-shaped JSON: pages -> elements (text/image/shape/
gradient), reusing the motion/image renderers so output matches what the
rest of the suite produces.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.core.errors import InputError, ProjectError, UsageError
from vibestudio.core.utils import parse_resolution, safe_output_path

PAGE_PRESETS: dict[str, tuple[int, int]] = {
    "reel": (1080, 1920),
    "story": (1080, 1350),
    "post": (1080, 1080),
    "hd": (1920, 1080),
    "a4": (2480, 3508),
}


class LayoutDoc:
    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = Path(path).resolve() if path else None
        self._validate()

    @classmethod
    def create(cls, page_size: tuple[int, int], *, background: str = "#0B0B10",
               name: str = "layout") -> "LayoutDoc":
        w, h = page_size
        return cls({"vibelayer_layout": 1, "name": name,
                    "page": [w, h], "background": background, "pages": []})

    @classmethod
    def load(cls, path: str | Path) -> "LayoutDoc":
        p = Path(path).resolve()
        if not p.is_file():
            raise InputError(f"Layout document not found: {p}")
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "pages" not in data:
            raise InputError(f"Missing 'pages' key in {p.name}")
        return cls(data, p)

    def _validate(self) -> None:
        if not isinstance(self.data.get("page"), list):
            raise ProjectError("layout doc needs page [w, h]")
        for pg in self.data["pages"]:
            for el in pg.get("elements", []):
                if el.get("type") not in ("text", "image", "shape", "gradient"):
                    raise ProjectError(f"Unknown element type {el.get('type')!r}")

    @property
    def size(self) -> tuple[int, int]:
        return tuple(self.data["page"])  # type: ignore[return-value]

    def add_page(self, elements: list[dict] | None = None,
                 background: str | None = None) -> dict:
        page = {"elements": elements or []}
        if background:
            page["background"] = background
        self.data["pages"].append(page)
        return page

    def add_element(self, page_index: int, element: dict) -> dict:
        pages = self.data["pages"]
        if not 0 <= page_index < len(pages):
            raise UsageError(f"page index {page_index} out of range "
                             f"(document has {len(pages)} page(s))")
        pages[page_index].setdefault("elements", []).append(element)
        return element

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path).resolve() if path else self.path
        if p is None:
            raise UsageError("No path given for layout document")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        self.path = p
        return p


def _resolve_element_position(el: dict, canvas: tuple[int, int]) -> None:
    """Turn a friendly 'position' (string or list) into absolute pixels."""
    from vibestudio.core.utils import parse_position
    pos = el.get("position")
    if isinstance(pos, str):
        el["position"] = list(parse_position(pos, canvas, canvas))
    elif isinstance(pos, (list, tuple)) and pos and isinstance(pos[0], str):
        el["position"] = list(parse_position(",".join(str(v) for v in pos),
                                             canvas, canvas))


def render_page(doc: LayoutDoc, page_index: int):
    """Render one page to a PIL Image through the real layer pipeline."""
    from PIL import Image
    from vibestudio.image.document import render_layer

    W, H = doc.size
    page = doc.data["pages"][page_index]
    bg = page.get("background", doc.data.get("background", "#0B0B10"))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    base = {"type": "shape", "shape": {"kind": "rect", "size": [W, H],
                                       "fill": bg},
            "position": [0, 0]}
    img.alpha_composite(render_layer(base, _doc_shim(doc)))
    for el in page.get("elements", []):
        el = dict(el)
        if el.get("type") == "text":
            # friendly form {"text": "...", "spec": {...}} -> renderer form
            spec = dict(el.get("spec", {}) or {})
            spec.setdefault("font_size", spec.pop("size", 48))
            spec.setdefault("color", "#FFFFFF")
            el["text"] = {"text": str(el.get("text", "")), **spec}
            el.setdefault("start", 0)
        if el.get("type") == "gradient":
            spec = dict(el.get("spec", {}) or {})
            direction = spec.pop("direction", "down")
            spec["angle"] = spec.get("angle",
                                     {"down": 90, "up": 270, "right": 0,
                                      "left": 180}.get(direction, 90))
            el["gradient"] = spec
        _resolve_element_position(el, (W, H))
        if el.get("type") == "shape":
            # normalize {"shape":"rectangle","size":..,"fill":..} to the
            # renderer's nested spec form
            el["shape"] = {"kind": el.pop("shape_kind", "rect"),
                           "size": el.pop("size", [300, 120]),
                           "fill": el.pop("fill", "#FFFFFF"),
                           "radius": el.pop("radius", 0),
                           "stroke_color": el.pop("stroke_color", "#FFFFFF"),
                           "stroke_width": el.pop("stroke_width", 0)}
        if el.get("type") == "image":
            el["image"] = {"src": el.get("src", ""),
                           **({"fit_size": el["fit"]} if el.get("fit") else {})}
        img.alpha_composite(render_layer(el, _doc_shim(doc)))
    return img


def _doc_shim(doc: LayoutDoc):
    """ImageDoc-like shim: render_layer needs only .size."""
    class _Shim:
        size = doc.size
    return _Shim()


def export(doc: LayoutDoc, output: str | Path, *, fmt: str = "pdf",
           force: bool = False) -> Path:
    """Export all pages: real multi-page PDF (Pillow) or per-page PNGs."""
    if not doc.data["pages"]:
        raise ProjectError("Layout document has no pages to export")
    out = safe_output_path(output, force)
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "pdf":
        pages = [render_page(doc, i).convert("RGB")
                 for i in range(len(doc.data["pages"]))]
        pages[0].save(out, "PDF", save_all=True,
                      append_images=pages[1:], resolution=150.0)
        return out
    if fmt == "png":
        stem = out.with_suffix("")
        written = []
        for i in range(len(doc.data["pages"])):
            p = Path(f"{stem}-{i + 1:02d}.png")
            render_page(doc, i).convert("RGB").save(p)
            written.append(p)
        return written[0]
    raise UsageError("export format must be pdf|png")


def storyboard(doc: LayoutDoc, images: list[str | Path], *,
               captions: list[str] | None = None) -> int:
    """Append one page per image (contain-fit) with an optional caption bar."""
    from PIL import Image
    W, H = doc.size
    for i, src in enumerate(images):
        p = Path(src)
        if not p.is_file():
            raise InputError(f"Storyboard image not found: {p}")
        with Image.open(p) as im:
            iw, ih = im.size
        fit = min(W / iw, (H * 0.82) / ih)
        dw, dh = int(iw * fit), int(ih * fit)
        caption = (captions[i] if captions and i < len(captions) else None)
        elements = [{"type": "image", "src": str(p.resolve()),
                     "position": [(W - dw) // 2, int((H * 0.82 - dh) / 2)],
                     "fit": [dw, dh]}]
        if caption:
            elements.append({"type": "text", "text": caption,
                             "position": [W // 2, int(H * 0.9)],
                             "spec": {"size": int(H * 0.028),
                                      "color": "#FFFFFF"},
                             "anchor": "center"})
        doc.add_page(elements)
    return len(images)


def title_card(doc: LayoutDoc, *, title: str, subtitle: str = "",
               style: str = "dark_tech") -> None:
    """Append a ready-made title card page (real text + gradient layers)."""
    W, H = doc.size
    styles = {
        "dark_tech": ("#0B0B10", "#22D3EE", "#FFFFFF"),
        "neon": ("#14001F", "#F0F", "#0FF"),
        "minimal": ("#FFFFFF", "#111111", "#666666"),
        "warm": ("#1A0F0A", "#FFB347", "#FFE8D0"),
    }
    if style not in styles:
        raise UsageError(f"style must be one of {', '.join(styles)}")
    bg, accent, text_c = styles[style]
    elements = [
        {"type": "gradient",
         "spec": {"from": bg, "to": accent, "direction": "down",
                  "opacity": 0.35}},
        {"type": "shape", "shape_kind": "rect", "size": [int(W * 0.24), 6],
         "position": [W // 2 - int(W * 0.12), int(H * 0.46)],
         "fill": accent},
        {"type": "text", "text": title,
         "position": [W // 2, int(H * 0.4)], "anchor": "center",
         "spec": {"size": int(H * 0.06), "color": text_c, "bold": True}},
    ]
    if subtitle:
        elements.append({"type": "text", "text": subtitle,
                         "position": [W // 2, int(H * 0.55)], "anchor": "center",
                         "spec": {"size": int(H * 0.028), "color": accent}})
    doc.add_page(elements)
