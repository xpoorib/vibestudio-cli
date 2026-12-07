"""`vibe layout` - VibeLayout engine (Adobe InDesign counterpart).

Multi-page documents rendered through the real VibeImage layer pipeline,
exported to a real multi-page PDF or per-page PNGs. Includes storyboard and
title-card builders for creators.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.cli.helpers import ok
from vibestudio.core.errors import UsageError
from vibestudio.core.utils import parse_resolution


def register(sub) -> None:
    p = sub.add_parser("layout", help="VibeLayout multi-page docs -> PDF (InDesign-style)")
    s = p.add_subparsers(dest="layout_cmd", required=True)

    ps = s.add_parser("create", help="create a layout document")
    ps.add_argument("output", help="document path (.vibelayout json)")
    ps.add_argument("--page-size", default="reel",
                    help="preset reel|story|post|hd|a4 or WxH")
    ps.add_argument("--background", default="#0B0B10")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_create)

    ps = s.add_parser("title-card", help="append a styled title card page")
    ps.add_argument("doc")
    ps.add_argument("--title", required=True)
    ps.add_argument("--subtitle", default="")
    ps.add_argument("--style", default="dark_tech",
                    choices=["dark_tech", "neon", "minimal", "warm"])
    ps.set_defaults(func=cmd_title_card)

    ps = s.add_parser("add-text", help="add a text element to a page")
    ps.add_argument("doc")
    ps.add_argument("--page", type=int, default=-1,
                    help="page index; -1 = last page (created if empty)")
    ps.add_argument("--text", required=True)
    ps.add_argument("--position", required=True, help="x,y or center/top-center")
    ps.add_argument("--size", type=float, default=None, help="font size px")
    ps.add_argument("--color", default="#FFFFFF")
    ps.add_argument("--bold", action="store_true")
    ps.set_defaults(func=cmd_add_text)

    ps = s.add_parser("add-image", help="add an image element to a page")
    ps.add_argument("doc")
    ps.add_argument("--page", type=int, default=-1)
    ps.add_argument("image")
    ps.add_argument("--position", default="0,0")
    ps.add_argument("--fit", default=None, help="WxH resize")
    ps.set_defaults(func=cmd_add_image)

    ps = s.add_parser("storyboard", help="append one page per image (+captions)")
    ps.add_argument("doc")
    ps.add_argument("images", nargs="+")
    ps.add_argument("--captions", default=None, help="pipe-separated: c1|c2|c3")
    ps.set_defaults(func=cmd_storyboard)

    ps = s.add_parser("render", help="export pages (real PDF or PNGs)")
    ps.add_argument("doc")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--format", "-f", default="pdf", choices=["pdf", "png"])
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_render)

    ps = s.add_parser("info", help="document summary")
    ps.add_argument("doc")
    ps.set_defaults(func=cmd_info)


def _doc(args):
    from vibestudio.layout.document import LayoutDoc
    return LayoutDoc.load(args.doc)


def _page_or_new(doc, page: int) -> int:
    if page >= 0:
        if page >= len(doc.data["pages"]):
            raise UsageError(f"page {page} out of range")
        return page
    if not doc.data["pages"]:
        doc.add_page()
    return len(doc.data["pages"]) - 1


def _resolve_size(page_size: str) -> tuple[int, int]:
    from vibestudio.layout.document import PAGE_PRESETS
    if page_size in PAGE_PRESETS:
        return PAGE_PRESETS[page_size]
    return parse_resolution(page_size)


def cmd_create(args) -> int:
    from vibestudio.layout.document import LayoutDoc
    from vibestudio.core.utils import safe_output_path
    size = _resolve_size(args.page_size)
    doc = LayoutDoc.create(size, background=args.background)
    out = safe_output_path(args.output, args.force)
    doc.save(out)
    ok(f"Layout document created: {out} (page {size[0]}x{size[1]})")
    return 0


def cmd_title_card(args) -> int:
    from vibestudio.layout.document import LayoutDoc, title_card
    doc = _doc(args)
    title_card(doc, title=args.title, subtitle=args.subtitle, style=args.style)
    doc.save()
    ok(f"Title card appended (page {len(doc.data['pages'])}): "
       f"'{args.title}' style {args.style}")
    return 0


def cmd_add_text(args) -> int:
    from vibestudio.layout.document import LayoutDoc
    doc = _doc(args)
    idx = _page_or_new(doc, args.page)
    spec = {"size": args.size or int(doc.size[1] * 0.04),
            "color": args.color, "bold": args.bold}
    doc.add_element(idx, {"type": "text", "text": args.text,
                          "position": args.position, "anchor": "center",
                          "spec": spec})
    doc.save()
    ok(f"Text added to page {idx + 1}")
    return 0


def cmd_add_image(args) -> int:
    from vibestudio.layout.document import LayoutDoc
    doc = _doc(args)
    idx = _page_or_new(doc, args.page)
    img_path = Path(args.image).resolve()
    if not img_path.is_file():
        raise UsageError(f"Image not found: {img_path}")
    element = {"type": "image", "src": str(img_path),
               "position": args.position}
    if args.fit:
        element["fit"] = list(parse_resolution(args.fit))
    doc.add_element(idx, element)
    doc.save()
    ok(f"Image added to page {idx + 1}")
    return 0


def cmd_storyboard(args) -> int:
    from vibestudio.layout.document import LayoutDoc, storyboard
    doc = _doc(args)
    captions = (args.captions.split("|") if args.captions else None)
    n = storyboard(doc, args.images, captions=captions)
    doc.save()
    ok(f"Storyboard: {n} page(s) appended -> {len(doc.data['pages'])} total")
    return 0


def cmd_render(args) -> int:
    from vibestudio.layout.document import LayoutDoc, export
    doc = _doc(args)
    out = export(doc, args.output, fmt=args.format, force=args.force)
    if args.format == "png":
        ok(f"Pages written as {args.output.replace('.png', '')}-NN.png "
           f"({len(doc.data['pages'])} pages)")
    else:
        ok(f"PDF written: {out} ({len(doc.data['pages'])} pages, "
           f"{out.stat().st_size / 1024:.0f} KB)")
    return 0


def cmd_info(args) -> int:
    doc = _doc(args)
    ok(f"{doc.path.name}: {len(doc.data['pages'])} page(s), "
       f"page size {doc.size[0]}x{doc.size[1]}")
    for i, pg in enumerate(doc.data["pages"], 1):
        ok(f"  page {i}: {len(pg.get('elements', []))} element(s)")
    return 0
