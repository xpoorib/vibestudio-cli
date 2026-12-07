"""`vibe bridge` - VibeBridge engine (Adobe Bridge counterpart).

Browse media without a project: metadata inventory of any folder (JSON/CSV),
optional full decode verification, and duplicate detection.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.cli.helpers import ok


def register(sub) -> None:
    p = sub.add_parser("bridge", help="VibeBridge media browsing (Bridge-style)")
    s = p.add_subparsers(dest="bridge_cmd", required=True)

    ps = s.add_parser("scan", help="inventory a folder's media metadata")
    ps.add_argument("folder")
    ps.add_argument("--no-recursive", action="store_true")
    ps.add_argument("--verify", action="store_true",
                    help="full decode check (slower, real integrity test)")
    ps.add_argument("--output", "-o", default=None, help="save JSON/CSV inventory")
    ps.add_argument("--force", action="store_true")
    ps.add_argument("--json", action="store_true", dest="as_json")
    ps.set_defaults(func=cmd_scan)

    ps = s.add_parser("duplicates", help="find duplicate files (exact + perceptual)")
    ps.add_argument("folder")
    ps.add_argument("--json", action="store_true", dest="as_json")
    ps.set_defaults(func=cmd_duplicates)

    ps = s.add_parser("contact-sheet", help="thumbnail grid of folder images")
    ps.add_argument("folder")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--cols", type=int, default=4)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_sheet)


def cmd_scan(args) -> int:
    from vibestudio.bridge.browse import scan, save_inventory
    inv = scan(args.folder, recursive=not args.no_recursive,
               verify=args.verify)
    if args.output:
        out = save_inventory(inv, args.output, force=args.force)
        ok(f"Inventory saved: {out}")
    if args.as_json:
        print(json.dumps(inv, indent=2))
        return 0
    ok(f"Scanned {inv['count']} file(s) under {inv['root']}")
    for e in inv["files"][:40]:
        dims = (f"{e.get('width', '?')}x{e.get('height', '?')}"
                if e.get("kind") in ("image", "video") else "")
        dur = f"{e['duration']}s" if e.get("duration") else ""
        ok(f"  [{e.get('kind', '?'):<10}] {e['name']:<34} {dims:<12} {dur}")
    if inv["count"] > 40:
        ok(f"  ... {inv['count'] - 40} more (use --output for the full list)")
    unreadable = [e for e in inv["files"] if e.get("kind") == "unreadable"]
    if unreadable:
        ok(f"WARNING: {len(unreadable)} unreadable file(s)")
    return 0


def cmd_duplicates(args) -> int:
    from vibestudio.light.catalog import find_duplicates
    res = find_duplicates(args.folder)
    if args.as_json:
        print(json.dumps(res, indent=2))
        return 0
    groups = list(res["exact"].values()) + list(res["perceptual"].values())
    if not groups:
        ok("No duplicates found.")
        return 0
    ok(f"{len(groups)} duplicate group(s):")
    for i, g in enumerate(groups, 1):
        ok(f"  group {i}: " + ", ".join(Path(f).name for f in g))
    return 0


def cmd_sheet(args) -> int:
    from vibestudio.light.catalog import contact_sheet
    out = contact_sheet(args.folder, args.output, cols=args.cols,
                        force=args.force)
    ok(f"Contact sheet -> {out}")
    return 0
