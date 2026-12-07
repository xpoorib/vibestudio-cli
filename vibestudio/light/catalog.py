"""VibeLight engine (Adobe Lightroom counterpart): a real photo catalog
(JSON, no daemon), star ratings / flags, develop presets applied with the
VibeImage adjustment pipeline, contact sheets and export.

The catalog lives next to your photos as `.vibe-light/catalog.json`.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.utils import safe_output_path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
CATALOG_DIR = ".vibe-light"
CATALOG_NAME = "catalog.json"

DEVELOP_PRESETS: dict[str, dict] = {
    "natural": {"brightness": 0.02, "contrast": 1.04, "saturation": 1.02},
    "punch": {"brightness": 0.03, "contrast": 1.18, "saturation": 1.25,
              "sharpen": 0.6},
    "warm": {"brightness": 0.04, "contrast": 1.06, "saturation": 1.1,
             "temp": 0.12},
    "cool": {"brightness": 0.02, "contrast": 1.06, "saturation": 1.05,
             "temp": -0.12},
    "moody": {"brightness": -0.04, "contrast": 1.22, "saturation": 0.85},
    "bw": {"saturation": 0.0, "contrast": 1.15},
    "reel_pop": {"brightness": 0.03, "contrast": 1.15, "saturation": 1.3,
                 "sharpen": 0.8},
}


def catalog_root(folder: str | Path) -> Path:
    return Path(folder) / CATALOG_DIR


def catalog_path(folder: str | Path) -> Path:
    return catalog_root(folder) / CATALOG_NAME


def load_catalog(folder: str | Path) -> dict:
    p = catalog_path(folder)
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raise InputError(f"Catalog corrupted: {p}")
    return {"photos": {}}


def save_catalog(folder: str | Path, data: dict) -> Path:
    root = catalog_root(folder)
    root.mkdir(parents=True, exist_ok=True)
    p = root / CATALOG_NAME
    p.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    return p


def _entry_key(path: Path) -> str:
    return str(path.resolve())


def _photo_meta(p: Path) -> dict:
    from PIL import Image
    from vibestudio.core.media import probe
    meta: dict = {"path": _entry_key(p), "name": p.name,
                  "size": p.stat().st_size,
                  "imported_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    ext = p.suffix.lower()
    if ext == ".mp4" or ext == ".mov":
        info = probe(p)
        meta.update({"kind": "video", "duration": round(info.duration or 0, 2)})
        return meta
    with Image.open(p) as im:
        meta.update({"kind": "image", "width": im.width, "height": im.height,
                     "format": im.format})
        exif = im.getexif()
        if exif:
            basics = {271: "make", 272: "model", 306: "datetime"}
            for tag, key in basics.items():
                if exif.get(tag):
                    meta[key] = str(exif.get(tag))
    return meta


def scan_folder(folder: str | Path, *, recursive: bool = False) -> dict:
    folder = Path(folder)
    if not folder.is_dir():
        raise InputError(f"Folder not found: {folder}")
    catalog = load_catalog(folder)
    iterator = folder.rglob("*") if recursive else folder.glob("*")
    found = 0
    for p in sorted(iterator):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
            continue
        if CATALOG_DIR in p.parts:
            continue
        key = _entry_key(p)
        entry = catalog["photos"].get(key, {"rating": 0, "flag": None})
        stat = p.stat()
        cached = entry.get("meta", {})
        # re-probe only when the file changed or is new
        if (cached.get("size") != stat.st_size
                or cached.get("mtime", 0) != stat.st_mtime):
            entry["meta"] = _photo_meta(p)
            entry["meta"]["mtime"] = stat.st_mtime
        catalog["photos"][key] = entry
        found += 1
    save_catalog(folder, catalog)
    return catalog


def rate_photo(folder: str | Path, image: str | Path, *, stars: int = 0,
               flag: str | None = None, clear_flag: bool = False) -> dict:
    folder = Path(folder)
    catalog = load_catalog(folder)
    key = _entry_key(_resolve(folder, image))
    if key not in catalog["photos"]:
        raise InputError(f"Photo not in catalog (run `vibe light catalog`): {image}")
    entry = catalog["photos"][key]
    if not 0 <= stars <= 5:
        raise UsageError("stars must be 0..5")
    entry["rating"] = stars
    if clear_flag:
        entry["flag"] = None
    elif flag:
        if flag not in ("pick", "reject"):
            raise UsageError("flag must be pick|reject")
        entry["flag"] = flag
    catalog["photos"][key] = entry
    save_catalog(folder, catalog)
    return entry


def _resolve(folder: Path, image: str | Path) -> Path:
    p = Path(image).expanduser()
    if not p.is_absolute():
        p = folder / p
    if not p.is_file():
        raise InputError(f"Photo not found: {p}")
    return p


def selection(catalog: dict, *, min_stars: int = 0, picks_only: bool = False,
              folder: Path | None = None) -> list[dict]:
    out = []
    for key, entry in catalog["photos"].items():
        if entry.get("rating", 0) < min_stars:
            continue
        if picks_only and entry.get("flag") != "pick":
            continue
        out.append(entry)
    out.sort(key=lambda e: e["meta"].get("name", ""))
    return out


def develop(folder: str | Path, image: str | Path, output: str | Path, *,
            preset: str | None = None, params: dict | None = None,
            force: bool = False) -> Path:
    """Develop one photo through the real VibeImage adjustment pipeline."""
    folder = Path(folder)
    src = _resolve(folder, image)
    applied: dict = {}
    if preset:
        if preset not in DEVELOP_PRESETS:
            raise UsageError(f"Unknown develop preset {preset!r}. "
                             f"Use one of: {', '.join(sorted(DEVELOP_PRESETS))}")
        applied.update(DEVELOP_PRESETS[preset])
    if params:
        applied.update(params)
    if not applied:
        raise UsageError("Nothing to develop: give --preset or --params")
    from vibestudio.image.document import apply_adjustments
    from PIL import Image
    img = Image.open(src).convert("RGBA")
    out_img = apply_adjustments(img, applied)
    out = safe_output_path(output, force)
    out.parent.mkdir(parents=True, exist_ok=True)
    fmt = "JPEG" if out.suffix.lower() in (".jpg", ".jpeg") else "PNG"
    if fmt == "JPEG":
        out_img.convert("RGB").save(out, fmt, quality=93)
    else:
        out_img.save(out, fmt)
    return out


def contact_sheet(folder: str | Path, output: str | Path, *, cols: int = 4,
                  tile: int = 320, force: bool = False) -> Path:
    """Real thumbnail contact sheet of the catalog selection (all photos)."""
    folder = Path(folder)
    catalog = load_catalog(folder)
    photos = [e for e in catalog["photos"].values() if e["meta"].get("kind") == "image"]
    if not photos:
        raise InputError("Catalog has no photos (run `vibe light catalog` first)")
    from PIL import Image, ImageDraw, ImageFont
    from vibestudio.core.fonts import resolve_font

    rows = (len(photos) + cols - 1) // cols
    pad = 10
    label_h = 22
    W = cols * (tile + pad) + pad
    H = rows * (tile + label_h + pad) + pad
    sheet = Image.new("RGB", (W, H), (18, 18, 22))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(resolve_font("DejaVuSans")), 13)
    for i, entry in enumerate(photos):
        p = Path(entry["meta"]["path"])
        if not p.is_file():
            continue
        im = Image.open(p).convert("RGB")
        im.thumbnail((tile, tile))
        cx = pad + (i % cols) * (tile + pad)
        cy = pad + (i // cols) * (tile + label_h + pad)
        sheet.paste(im, (cx + (tile - im.width) // 2, cy + (tile - im.height) // 2))
        stars = "*" * entry.get("rating", 0)
        draw.text((cx, cy + tile + 3), f"{p.name} {stars}".strip(),
                  font=font, fill=(220, 220, 225))
    out = safe_output_path(output, force)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "JPEG", quality=88)
    return out


def export_photo(folder: str | Path, image: str | Path, output: str | Path, *,
                 max_side: int | None = None, quality: int = 90,
                 fmt: str | None = None, force: bool = False) -> Path:
    """Export pipeline: optional resize + format/quality conversion."""
    from PIL import Image
    folder = Path(folder)
    src = _resolve(folder, image)
    img = Image.open(src)
    if max_side:
        if not 16 <= max_side <= 10000:
            raise UsageError("max_side must be 16..10000")
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    out = Path(output)
    fmt = (fmt or (out.suffix.lstrip(".") or "jpg")).lower()
    fmt = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}.get(fmt)
    if fmt is None:
        raise UsageError("export format must be jpg|png|webp")
    out = safe_output_path(out, force)
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "JPEG":
        img.convert("RGB").save(out, fmt, quality=quality)
    else:
        img.save(out, fmt, quality=quality)
    return out


def content_hash(p: Path, bytes_limit: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        h.update(f.read(bytes_limit))
    return h.hexdigest()


def average_hash(p: Path, size: int = 8) -> str:
    """Perceptual 8x8 average hash for near-duplicate detection."""
    from PIL import Image
    with Image.open(p) as im:
        im = im.convert("L").resize((size, size), Image.LANCZOS)
        px = list(im.getdata())
    avg = sum(px) / len(px)
    bits = "".join("1" if v > avg else "0" for v in px)
    return f"{int(bits, 2):0{size * size // 4}x}"


def find_duplicates(folder: str | Path, *, perceptual: bool = True) -> dict:
    """Group duplicates by exact hash (all files) and perceptual hash (images)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise InputError(f"Folder not found: {folder}")
    exact: dict[str, list[str]] = {}
    percept: dict[str, list[str]] = {}
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or CATALOG_DIR in p.parts:
            continue
        exact.setdefault(content_hash(p), []).append(str(p))
        if perceptual and p.suffix.lower() in IMAGE_EXTS:
            try:
                percept.setdefault(average_hash(p), []).append(str(p))
            except Exception:
                continue
    dup_exact = {h: v for h, v in exact.items() if len(v) > 1}
    dup_percept = {h: v for h, v in percept.items() if len(v) > 1}
    seen = {p for v in dup_exact.values() for p in v}
    dup_percept = {h: v for h, v in dup_percept.items()
                   if not any(p in seen for p in v)}
    return {"exact": dup_exact, "perceptual": dup_percept}
