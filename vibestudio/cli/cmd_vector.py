"""`vibe vector` - VibeVector engine (Adobe Illustrator counterpart).

Create vector documents as real SVG files, add shapes/text, and rasterize
with a renderer that supports exactly the SVG subset this engine writes.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.cli.helpers import ok
from vibestudio.core.errors import InputError
from vibestudio.core.errors import UsageError
from vibestudio.core.utils import parse_resolution


def register(sub) -> None:
    p = sub.add_parser("vector", help="VibeVector vector graphics (Illustrator-style)")
    s = p.add_subparsers(dest="vector_cmd", required=True)

    ps = s.add_parser("create", help="create a new vector document (SVG)")
    ps.add_argument("output", help="document path (.json model kept next to .svg)")
    ps.add_argument("--canvas", default="1080x1080")
    ps.add_argument("--background", default="#FFFFFF")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_create)

    ps = s.add_parser("add", help="add a shape: rect|ellipse|polygon|star|line|polyline")
    ps.add_argument("doc")
    ps.add_argument("--shape", required=True,
                    choices=["rect", "ellipse", "polygon", "star", "line", "polyline"])
    ps.add_argument("--params", required=True,
                    help='JSON, e.g. {"x":100,"y":100,"w":400,"h":200,"fill":"#FF0055"}')
    ps.set_defaults(func=cmd_add)

    ps = s.add_parser("add-text", help="add a text element")
    ps.add_argument("doc")
    ps.add_argument("--text", required=True)
    ps.add_argument("--x", type=float, default=40)
    ps.add_argument("--y", type=float, default=100)
    ps.add_argument("--size", type=float, default=48)
    ps.add_argument("--fill", default="#111111")
    ps.add_argument("--font", default=None, help="bundled font name (see vibe fonts)")
    ps.add_argument("--rotation", type=float, default=0.0)
    ps.add_argument("--opacity", type=float, default=1.0)
    ps.set_defaults(func=cmd_add_text)

    ps = s.add_parser("render", help="rasterize the document to PNG")
    ps.add_argument("doc")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--scale", type=float, default=1.0)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_render)

    ps = s.add_parser("export", help="write the SVG file (real vector output)")
    ps.add_argument("doc")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_export)

    ps = s.add_parser("info", help="show document summary")
    ps.add_argument("doc")
    ps.set_defaults(func=cmd_info)


def _doc(args):
    from vibestudio.vector.svg import VectorDoc
    p = Path(args.doc)
    # accept either the JSON model or the sibling .svg path
    if p.suffix.lower() == ".svg":
        model = p.with_suffix(".json")
        if not model.is_file():
            raise InputError(f"Vector model not found: {model} (it is created "
                             "by `vibe vector create <output>.svg`)")
        return VectorDoc.load(model)
    return VectorDoc.load(p)


def cmd_create(args) -> int:
    from vibestudio.vector.svg import VectorDoc, write_svg
    w, h = parse_resolution(args.canvas)
    doc = VectorDoc.create(w, h, background=args.background)
    json_path = doc.save(_model_path(args.output, args.force))
    svg_path = write_svg(doc, args.output, force=args.force)
    ok(f"Vector document created: {json_path} ({w}x{h})")
    ok(f"SVG written: {svg_path}")
    return 0


def _model_path(svg_out: str, force: bool):
    from vibestudio.core.utils import safe_output_path
    from pathlib import Path
    return safe_output_path(str(Path(svg_out).with_suffix(".json")), force)


def cmd_add(args) -> int:
    from vibestudio.vector.svg import VectorDoc, write_svg
    try:
        params = json.loads(args.params)
    except json.JSONDecodeError as e:
        raise UsageError(f"--params is not valid JSON: {e}")
    if not isinstance(params, dict):
        raise UsageError("--params must be a JSON object")
    doc = _doc(args)
    doc.add({"shape": args.shape, **params})
    doc.save()
    write_svg(doc, _svg_for(doc), force=True)
    ok(f"{args.shape} added -> {len(doc.data['shapes'])} shape(s), SVG updated")
    return 0


def _svg_for(doc):
    if doc.path and doc.path.with_suffix(".svg").is_file():
        return doc.path.with_suffix(".svg")
    if doc.path:
        return doc.path.with_suffix(".svg")
    raise UsageError("Document has no path")


def cmd_add_text(args) -> int:
    from vibestudio.vector.svg import VectorDoc, write_svg
    doc = _doc(args)
    doc.add({"shape": "text", "text": args.text, "x": args.x, "y": args.y,
             "size": args.size, "fill": args.fill,
             **({"font": args.font} if args.font else {}),
             "rotation": args.rotation, "opacity": args.opacity})
    doc.save()
    write_svg(doc, _svg_for(doc), force=True)
    ok(f"Text added -> {len(doc.data['shapes'])} shape(s), SVG updated")
    return 0


def cmd_render(args) -> int:
    from vibestudio.vector.svg import VectorDoc, rasterize
    doc = _doc(args)
    out = rasterize(doc, args.output, scale=args.scale, force=args.force)
    ok(f"Rendered {out} ({int(doc.size[0] * args.scale)}x{int(doc.size[1] * args.scale)})")
    return 0


def cmd_export(args) -> int:
    from vibestudio.vector.svg import VectorDoc, write_svg
    doc = _doc(args)
    out = write_svg(doc, args.output, force=args.force)
    ok(f"SVG exported: {out}")
    return 0


def cmd_info(args) -> int:
    doc = _doc(args)
    W, H = doc.size
    ok(f"{doc.path.name}: {W}x{H}, {len(doc.data['shapes'])} shape(s), "
       f"background {doc.data.get('background')}")
    for i, s in enumerate(doc.data["shapes"]):
        desc = {k: v for k, v in s.items() if k not in ("shape",)}
        ok(f"  [{i}] {s['shape']}  {json.dumps(desc)[:110]}")
    return 0
