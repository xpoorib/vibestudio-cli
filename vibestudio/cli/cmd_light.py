"""`vibe light` - VibeLight engine (Adobe Lightroom counterpart).

Photo catalog + ratings/flags, develop presets (real adjustment pipeline),
contact sheets and export. Catalog lives in `<folder>/.vibe-light/`.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.cli.helpers import ok
from vibestudio.core.errors import UsageError


def register(sub) -> None:
    p = sub.add_parser("light", help="VibeLight photo catalog & develop (Lightroom-style)")
    s = p.add_subparsers(dest="light_cmd", required=True)

    ps = s.add_parser("catalog", help="scan a folder into the photo catalog")
    ps.add_argument("folder")
    ps.add_argument("--recursive", action="store_true")
    ps.set_defaults(func=cmd_catalog)

    ps = s.add_parser("list", help="list catalog photos (with ratings/flags)")
    ps.add_argument("folder")
    ps.add_argument("--min-stars", type=int, default=0)
    ps.add_argument("--picks-only", action="store_true")
    ps.add_argument("--json", action="store_true", dest="as_json")
    ps.set_defaults(func=cmd_list)

    ps = s.add_parser("rate", help="set stars (0-5) and/or pick/reject flag")
    ps.add_argument("folder")
    ps.add_argument("image")
    ps.add_argument("--stars", type=int, default=0)
    ps.add_argument("--flag", choices=["pick", "reject"], default=None)
    ps.add_argument("--clear-flag", action="store_true")
    ps.set_defaults(func=cmd_rate)

    ps = s.add_parser("presets", help="list develop presets")
    ps.set_defaults(func=cmd_presets)

    ps = s.add_parser("develop", help="apply develop preset/params to one photo")
    ps.add_argument("folder")
    ps.add_argument("image")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--preset", default=None,
                    help="natural|punch|warm|cool|moody|bw|reel_pop")
    ps.add_argument("--params", default=None, help="JSON overrides")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_develop)

    ps = s.add_parser("batch-develop", help="develop every selected photo")
    ps.add_argument("folder")
    ps.add_argument("--output-dir", "-d", required=True)
    ps.add_argument("--preset", default=None)
    ps.add_argument("--params", default=None)
    ps.add_argument("--min-stars", type=int, default=0)
    ps.add_argument("--picks-only", action="store_true")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_batch_develop)

    ps = s.add_parser("contact-sheet", help="thumbnail grid of the catalog")
    ps.add_argument("folder")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--cols", type=int, default=4)
    ps.add_argument("--tile", type=int, default=320)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_sheet)

    ps = s.add_parser("export", help="export/resize/convert a photo")
    ps.add_argument("folder")
    ps.add_argument("image")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--max-side", type=int, default=None)
    ps.add_argument("--quality", type=int, default=90)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_export)

    ps = s.add_parser("duplicates", help="find exact/near duplicate photos")
    ps.add_argument("folder")
    ps.add_argument("--json", action="store_true", dest="as_json")
    ps.set_defaults(func=cmd_duplicates)


def cmd_catalog(args) -> int:
    from vibestudio.light.catalog import scan_folder
    cat = scan_folder(args.folder, recursive=args.recursive)
    ok(f"Catalog: {len(cat['photos'])} photo(s) in "
       f"{Path(args.folder) / '.vibe-light' / 'catalog.json'}")
    return 0


def cmd_list(args) -> int:
    from vibestudio.light.catalog import load_catalog, selection
    cat = load_catalog(args.folder)
    rows = selection(cat, min_stars=args.min_stars, picks_only=args.picks_only)
    if args.as_json:
        print(json.dumps(rows, indent=2))
        return 0
    ok(f"{len(rows)} photo(s):")
    for e in rows:
        m = e["meta"]
        dims = f"{m.get('width', '?')}x{m.get('height', '?')}" if m.get("kind") == "image" \
            else f"video {m.get('duration', '?')}s"
        flag = f" [{e['flag']}]" if e.get("flag") else ""
        ok(f"  {'*' * e.get('rating', 0):<5} {m['name']:<30} {dims}{flag}")
    return 0


def cmd_rate(args) -> int:
    from vibestudio.light.catalog import rate_photo
    entry = rate_photo(args.folder, args.image, stars=args.stars,
                       flag=args.flag, clear_flag=args.clear_flag)
    ok(f"{Path(entry['meta']['name']).name}: {entry['rating']} star(s)"
       + (f", flag {entry['flag']}" if entry.get("flag") else ""))
    return 0


def cmd_presets(args) -> int:
    from vibestudio.light.catalog import DEVELOP_PRESETS
    ok("Develop presets:")
    for name, params in sorted(DEVELOP_PRESETS.items()):
        ok(f"  {name:<10} {json.dumps(params)}")
    return 0


def cmd_develop(args) -> int:
    from vibestudio.light.catalog import develop
    params = json.loads(args.params) if args.params else None
    out = develop(args.folder, args.image, args.output, preset=args.preset,
                  params=params, force=args.force)
    ok(f"Developed -> {out}")
    return 0


def cmd_batch_develop(args) -> int:
    from vibestudio.light.catalog import load_catalog, selection, develop
    cat = load_catalog(args.folder)
    rows = selection(cat, min_stars=args.min_stars, picks_only=args.picks_only)
    if not rows:
        raise UsageError("No photos match the selection")
    params = json.loads(args.params) if args.params else None
    outdir = Path(args.output_dir)
    written = []
    for e in rows:
        src = Path(e["meta"]["path"])
        out = develop(args.folder, src, outdir / f"{src.stem}_developed{src.suffix}",
                      preset=args.preset, params=params, force=args.force)
        written.append(out)
    ok(f"Developed {len(written)} photo(s) -> {outdir}")
    return 0


def cmd_sheet(args) -> int:
    from vibestudio.light.catalog import contact_sheet
    out = contact_sheet(args.folder, args.output, cols=args.cols,
                        tile=args.tile, force=args.force)
    ok(f"Contact sheet -> {out}")
    return 0


def cmd_export(args) -> int:
    from vibestudio.light.catalog import export_photo
    out = export_photo(args.folder, args.image, args.output,
                       max_side=args.max_side, quality=args.quality,
                       force=args.force)
    ok(f"Exported -> {out}")
    return 0


def cmd_duplicates(args) -> int:
    from vibestudio.light.catalog import find_duplicates
    res = find_duplicates(args.folder)
    groups = list(res["exact"].values()) + \
        [v for v in res["perceptual"].values()]
    if args.as_json:
        print(json.dumps(res, indent=2))
        return 0
    if not groups:
        ok("No duplicates found.")
        return 0
    ok(f"{len(groups)} duplicate group(s):")
    for i, g in enumerate(groups, 1):
        ok(f"  group {i}:")
        for f in g:
            ok(f"    {f}")
    return 0
