"""`vibe image` commands: compositing, adjustments, background removal,
thumbnails, batch processing."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from vibestudio.core.errors import UsageError, InputError
from vibestudio.image import ops
from vibestudio.image.document import ImageDoc, composite, export
from vibestudio.cli.helpers import output_json, ok


def register(sub) -> None:
    p = sub.add_parser("image", help="image editing (VibeImage)")
    isub = p.add_subparsers(dest="image_cmd", required=True)

    ps = isub.add_parser("composite", help="stack images with blend modes")
    ps.add_argument("inputs", nargs="+", help="images bottom -> top")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--canvas", default=None, help="WxH (default: largest input)")
    ps.add_argument("--positions", default=None,
                    help="JSON list of [x,y] per input (default centered)")
    ps.add_argument("--sizes", default=None, help="JSON list of [w,h] per input")
    ps.add_argument("--opacities", default=None, help="JSON list of floats")
    ps.add_argument("--blend-modes", default=None,
                    help="JSON list: normal|multiply|screen|overlay|...")
    ps.add_argument("--background", default="#00000000")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_composite)

    ps = isub.add_parser("adjust", help="apply adjustments to an image")
    ps.add_argument("input")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--brightness", type=float, default=None)
    ps.add_argument("--contrast", type=float, default=None)
    ps.add_argument("--saturation", type=float, default=None)
    ps.add_argument("--gamma", type=float, default=None)
    ps.add_argument("--temp", type=float, default=None)
    ps.add_argument("--sharpen", type=float, default=None)
    ps.add_argument("--blur", type=float, default=None)
    ps.add_argument("--resize", default=None, help="WxH")
    ps.add_argument("--aspect", default=None, help="crop to aspect, e.g. 1:1")
    ps.add_argument("--rotate", type=float, default=None, help="degrees CCW")
    ps.add_argument("--flip-horizontal", action="store_true")
    ps.add_argument("--flip-vertical", action="store_true")
    ps.add_argument("--format", default=None, help="png|jpg|webp (default: from ext)")
    ps.add_argument("--quality", type=int, default=92)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_adjust)

    ps = isub.add_parser("remove-background", help="remove background (local)")
    ps.add_argument("input")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--model", default="auto", choices=["auto", "rembg", "edge"],
                    help="auto uses rembg if installed, else edge flood-fill")
    ps.add_argument("--tolerance", type=float, default=0.28,
                    help="edge mode tolerance 0..1")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_remove_background)

    ps = isub.add_parser("thumbnail", help="Instagram-safe thumbnail creation")
    ps.add_argument("input")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--preset", default="reel",
                    help="reel|story|feed-square|feed-portrait|profile")
    ps.add_argument("--title", default=None)
    ps.add_argument("--subtitle", default=None)
    ps.add_argument("--accent", default="#22D3EE")
    ps.add_argument("--guides", action="store_true",
                    help="draw safe-zone guides (composition checking)")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_thumbnail)

    ps = isub.add_parser("batch", help="apply the same operations to many images")
    ps.add_argument("inputs", nargs="+")
    ps.add_argument("--output-dir", "-d", required=True)
    ps.add_argument("--spec", required=True,
                    help="JSON spec, e.g. '{\"resize\": [1080,1920], \"aspect\": \"9:16\"}'")
    ps.add_argument("--suffix", default="")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_batch)

    ps = isub.add_parser("doc", help="layered .vibeimage documents")
    dsub = ps.add_subparsers(dest="doc_cmd", required=True)

    pd = dsub.add_parser("create", help="new layered document")
    pd.add_argument("output")
    pd.add_argument("--canvas", required=True, help="WxH")
    pd.add_argument("--background", default="#00000000")
    pd.add_argument("--force", action="store_true")
    pd.set_defaults(func=cmd_doc_create)

    pd = dsub.add_parser("add-layer", help="add a layer")
    pd.add_argument("doc")
    pd.add_argument("--type", choices=["image", "text", "shape", "gradient",
                                       "adjustment"], required=True)
    pd.add_argument("--spec", required=True, help="layer spec JSON")
    pd.add_argument("--name", default=None)
    pd.add_argument("--blend", default="normal")
    pd.add_argument("--opacity", type=float, default=1.0)
    pd.add_argument("--mask", default=None,
                    help='mask JSON, e.g. {"shape": "ellipse"}')
    pd.set_defaults(func=cmd_doc_add_layer)

    pd = dsub.add_parser("render", help="flatten a document to png/jpg")
    pd.add_argument("doc")
    pd.add_argument("--output", "-o", required=True)
    pd.add_argument("--force", action="store_true")
    pd.set_defaults(func=cmd_doc_render)

    pd = dsub.add_parser("info", help="list layers")
    pd.add_argument("doc")
    pd.set_defaults(func=cmd_doc_info)


def _json_or_none(s: str | None, what: str):
    if s is None:
        return None
    try:
        return json.loads(s)
    except json.JSONDecodeError as e:
        raise UsageError(f"{what} is not valid JSON: {e}")


def cmd_composite(args) -> int:
    from vibestudio.image.engine import composite_images
    from vibestudio.core.utils import parse_resolution, safe_output_path
    canvas = parse_resolution(args.canvas) if args.canvas else None
    out = safe_output_path(args.output, args.force)
    r = composite_images(args.inputs, out,
                         canvas=canvas,
                         positions=_json_or_none(args.positions, "--positions"),
                         sizes=_json_or_none(args.sizes, "--sizes"),
                         opacities=_json_or_none(args.opacities, "--opacities"),
                         blend_modes=_json_or_none(args.blend_modes, "--blend-modes"),
                         background=args.background, force=True)
    ok(f"Composited {len(args.inputs)} image(s) -> {r}")
    return 0


def cmd_adjust(args) -> int:
    from vibestudio.core.utils import parse_resolution, safe_output_path
    img = ops.load_image(args.input)
    spec = {}
    for k in ("brightness", "contrast", "saturation", "gamma", "temp",
              "sharpen", "blur", "rotate"):
        v = getattr(args, k)
        if v is not None:
            spec[k] = v
    if args.resize:
        spec["resize"] = list(parse_resolution(args.resize))
    if args.aspect:
        spec["aspect"] = args.aspect
    if args.flip_horizontal:
        spec["flip_horizontal"] = True
    if args.flip_vertical:
        spec["flip_vertical"] = True
    spec["quality"] = args.quality
    if args.format:
        spec["format"] = args.format
    # validate adjustment ranges before touching any files
    from vibestudio.video.color import eq_filters
    eq_filters({k: v for k, v in spec.items()
                if k in ("brightness", "contrast", "saturation", "gamma",
                         "temp", "sharpen")})
    out = safe_output_path(args.output, args.force)
    from vibestudio.image.engine import _apply_op_spec
    img = _apply_op_spec(img, spec)
    fmt = (spec.get("format") or out.suffix.lstrip(".")).lower()
    if fmt in ("jpg", "jpeg"):
        img.convert("RGB").save(out, "JPEG", quality=spec["quality"], optimize=True)
    elif fmt == "webp":
        img.save(out, "WEBP", quality=spec["quality"])
    else:
        img.save(out, "PNG", optimize=True)
    ok(f"Saved {out} ({img.width}x{img.height})")
    return 0


def cmd_remove_background(args) -> int:
    from vibestudio.core.utils import safe_output_path
    img = ops.load_image(args.input)
    out = safe_output_path(args.output, args.force)
    result, mode = ops.remove_background(img, model=args.model,
                                         tolerance=args.tolerance)
    result.save(out, "PNG")
    ok(f"Background removed ({mode}) -> {out}")
    if mode.startswith("edge"):
        ok("Note: edge mode suits uniform backgrounds; install "
           "'pip install vibestudio[rembg]' for AI matting (local model).")
    # report real alpha statistics
    import numpy as np
    a = np.asarray(result)[..., 3]
    ok(f"Alpha: {float((a == 0).mean()) * 100:.1f}% transparent, "
       f"{float((a == 255).mean()) * 100:.1f}% opaque")
    return 0


def cmd_thumbnail(args) -> int:
    from vibestudio.image.engine import create_thumbnail
    from vibestudio.core.utils import safe_output_path
    out = safe_output_path(args.output, args.force)
    r = create_thumbnail(args.input, out, preset=args.preset, title=args.title,
                         subtitle=args.subtitle, accent=args.accent,
                         draw_guides=args.guides)
    ok(f"Thumbnail -> {r} (preset {args.preset})")
    return 0


def cmd_batch(args) -> int:
    from vibestudio.image.engine import batch_process
    spec = _json_or_none(args.spec, "--spec")
    if not isinstance(spec, dict):
        raise UsageError("--spec must be a JSON object")
    written = batch_process(args.inputs, args.output_dir, ops_spec=spec,
                            suffix=args.suffix, force=args.force)
    ok(f"Processed {len(written)} image(s) -> {args.output_dir}")
    return 0


def cmd_doc_create(args) -> int:
    from vibestudio.core.utils import parse_resolution
    from vibestudio.core.utils import safe_output_path
    res = parse_resolution(args.canvas)
    out = safe_output_path(args.output, args.force)
    doc = ImageDoc.create(res[0], res[1], background=args.background,
                          name=out.stem)
    doc.save(out)
    ok(f"Document created: {out} ({res[0]}x{res[1]})")
    return 0


def cmd_doc_add_layer(args) -> int:
    doc = ImageDoc.load(args.doc)
    spec = _json_or_none(args.spec, "--spec")
    if not isinstance(spec, dict):
        raise UsageError("--spec must be a JSON object")
    layer = dict(spec)
    layer["type"] = args.type
    layer["name"] = args.name or f"{args.type}_{len(doc.data['layers']) + 1}"
    layer["blend"] = args.blend
    layer["opacity"] = args.opacity
    if args.mask:
        layer["mask"] = _json_or_none(args.mask, "--mask")
    doc.data["layers"].append(layer)
    doc.save()
    ok(f"Layer '{layer['name']}' added to {args.doc}.")
    return 0


def cmd_doc_render(args) -> int:
    from vibestudio.core.utils import safe_output_path
    doc = ImageDoc.load(args.doc)
    out = safe_output_path(args.output, args.force)
    r = export(doc, out)
    img = composite(doc)
    ok(f"Rendered {r} ({img.width}x{img.height})")
    return 0


def cmd_doc_info(args) -> int:
    doc = ImageDoc.load(args.doc)
    if args.json:
        output_json(doc.data)
        return 0
    print(f"Document: {args.doc} ({doc.size[0]}x{doc.size[1]})")
    for l in doc.data["layers"]:
        print(f"  - {l.get('name', '?'):16s} {l['type']:10s} "
              f"blend={l.get('blend', 'normal')} opacity={l.get('opacity', 1.0)}")
    return 0
