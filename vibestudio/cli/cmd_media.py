"""`vibe import` and `vibe media` commands: media library management."""

from __future__ import annotations

import argparse
from pathlib import Path

from vibestudio.core.errors import InputError, ProjectError
from vibestudio.core.media import probe, verify
from vibestudio.cli.helpers import find_project, output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("import", help="register a media file in the project")
    p.add_argument("file", help="video / audio / image file to import")
    p.add_argument("--force", action="store_true",
                   help="re-import (re-probe) even if already registered")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("media", help="media library operations")
    msub = p.add_subparsers(dest="media_cmd", required=True)

    ps = msub.add_parser("list", help="list imported media")
    ps.set_defaults(func=cmd_list)

    ps = msub.add_parser("info", help="probe one media file")
    ps.add_argument("target", help="media id, file name, or path")
    ps.set_defaults(func=cmd_info)

    ps = msub.add_parser("verify", help="full decode integrity check")
    ps.add_argument("target", help="media id, file name, or path")
    ps.set_defaults(func=cmd_verify)

    ps = msub.add_parser("remove", help="unregister media (files are never deleted)")
    ps.add_argument("target", help="media id")
    ps.set_defaults(func=cmd_remove)


def cmd_import(args) -> int:
    proj = find_project(args.project)
    f = Path(args.file).expanduser()
    if not f.is_file():
        raise InputError(f"File not found: {f}")
    existing = proj.find_media_by_name(str(f.resolve())) or proj.find_media_by_name(f.name)
    if existing and not args.force:
        raise ProjectError(
            f"Already imported as {existing['id']}: {f}",
            hint="Use --force to re-probe, or `vibe media info` to inspect.")
    if existing and args.force:
        # refresh the entry in place
        info = probe(f)
        existing.update({"type": info.media_type,
                         "duration": round(info.duration, 3),
                         "size": info.size})
        if info.video:
            existing.update({"width": info.width, "height": info.height,
                             "fps": round(info.video.fps, 3),
                             "codec": info.video.codec,
                             "has_audio": bool(info.audio)})
        proj.save()
        ok(f"Re-imported {f.name} as {existing['id']} "
           f"({info.media_type}, {info.duration:.2f}s)")
        return 0
    entry = proj.add_media(f)
    proj.autosave()
    proj.save()
    info = probe(f)
    extra = ""
    if info.video:
        extra = f", {info.width}x{info.height}@{info.video.fps:g}"
        if info.audio:
            extra += ", audio"
    ok(f"Imported {f.name} as {entry['id']} ({info.media_type}, "
       f"{info.duration:.2f}s{extra})")
    return 0


def cmd_list(args) -> int:
    proj = find_project(args.project)
    if args.json:
        output_json(proj.data.get("media", []))
        return 0
    rows = []
    for m in proj.data.get("media", []):
        rows.append({
            "id": m["id"], "type": m["type"],
            "duration": f"{m.get('duration', 0):.2f}s",
            "resolution": (f"{m.get('width')}x{m.get('height')}" if m.get("width") else "-"),
            "audio": "yes" if m.get("has_audio") else "-",
            "path": m["path"],
        })
    print_table(rows, ["id", "type", "duration", "resolution", "audio", "path"],
                title="Imported media")
    return 0


def _resolve(proj, target: str) -> dict:
    return proj.media_entry_or_error(target)


def cmd_info(args) -> int:
    proj = find_project(args.project)
    entry = _resolve(proj, args.target)
    info = probe(entry["path"])
    if args.json:
        output_json(info.as_dict())
        return 0
    d = info.as_dict()
    rows = [{"key": k, "value": v} for k, v in d.items() if v is not None]
    print_table(rows, ["key", "value"], title=Path(info.path).name)
    return 0


def cmd_verify(args) -> int:
    proj = find_project(args.project)
    entry = _resolve(proj, args.target)
    report = verify(entry["path"])
    if args.json:
        output_json(report)
        return 0
    ok(report["message"])
    if report["errors"]:
        print(report["errors"])
    return 0 if report["ok"] else 5


def cmd_remove(args) -> int:
    proj = find_project(args.project)
    entry = _resolve(proj, args.target)
    proj.data["media"].remove(entry)
    # remove clips referencing this media
    removed_clips = 0
    for kind in ("video", "audio", "graphics"):
        for t in proj.data["tracks"][kind]:
            before = len(t["clips"])
            t["clips"] = [c for c in t["clips"] if c["media"] != entry["id"]]
            removed_clips += before - len(t["clips"])
    proj.data["transitions"] = [
        tr for tr in proj.data.get("transitions", [])
        if not _transition_touches_removed(tr, proj)]
    proj.save()
    ok(f"Unregistered {entry['id']} ({removed_clips} clips removed). "
       f"Source file untouched: {entry['path']}")
    return 0


def _transition_touches_removed(tr: dict, proj) -> bool:
    for cid in (tr["clip_a"], tr["clip_b"]):
        try:
            clip = proj.get_clip(cid)
        except ProjectError:
            return True
        if clip["media"] not in [m["id"] for m in proj.data["media"]]:
            return True
    return False
