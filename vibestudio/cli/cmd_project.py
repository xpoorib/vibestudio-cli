"""`vibe init` and `vibe project` commands: project lifecycle management."""

from __future__ import annotations

import shutil
import argparse
from pathlib import Path

from vibestudio.core.errors import UsageError, InputError, ExistsError
from vibestudio.core.project import Project
from vibestudio.core.utils import parse_resolution, load_json
from vibestudio.cli.helpers import find_project, output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("init", help="create a new VibeStudio project")
    p.add_argument("name", help="project name (and directory name)")
    p.add_argument("--resolution", "-r", default="1080x1920",
                   help="canvas WxH, e.g. 1080x1920 (default 1080x1920)")
    p.add_argument("--fps", type=float, default=30.0, help="frames per second")
    p.add_argument("--duration", type=float, default=0.0,
                   help="project duration in seconds (0 = derive from timeline)")
    p.add_argument("--preset", default=None,
                   help="start from a project preset (see `vibe presets list`)")
    p.add_argument("--dir", default=None,
                   help="parent directory (default: current directory)")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("project", help="project management")
    psub = p.add_subparsers(dest="project_cmd", required=True)

    ps = psub.add_parser("info", help="show project summary (JSON with --json)")
    ps.add_argument("--media", action="store_true", help="include media list")
    ps.add_argument("--clips", action="store_true", help="include timeline clips")
    ps.set_defaults(func=cmd_info)

    ps = psub.add_parser("validate", help="validate project.json against the schema")
    ps.set_defaults(func=cmd_validate)

    ps = psub.add_parser("set", help="update project properties")
    ps.add_argument("key", help="dot path, e.g. project.name, export.quality, "
                                "export.resolution")
    ps.add_argument("value", help="new value (JSON-parsed if possible)")
    ps.set_defaults(func=cmd_set)

    ps = psub.add_parser("recover", help="restore project.json from autosave/backups")
    ps.set_defaults(func=cmd_recover)

    ps = psub.add_parser("backup", help="write a timestamped backup now")
    ps.set_defaults(func=cmd_backup)


def cmd_init(args) -> int:
    res = parse_resolution(args.resolution)
    if args.fps <= 0 or args.fps > 240:
        raise UsageError("--fps must be within (0, 240]")
    parent = Path(args.dir or ".")
    project_dir = parent / args.name
    template = None
    if args.preset:
        from vibestudio.presets.library import get_project_preset
        template = get_project_preset(args.preset)
    proj = Project.create(project_dir, args.name, res, args.fps, args.duration,
                          template=template)
    ok(f"Created project '{proj.name}' in {project_dir}")
    ok(f"  resolution {res[0]}x{res[1]} @ {args.fps} fps")
    ok(f"  settings  {project_dir}/project.json")
    ok(f"Next: vibe import <file>  |  vibe timeline add <media> --track V1")
    return 0


def cmd_info(args) -> int:
    proj = find_project(args.project)
    data = proj.data
    missing = proj.validate_media()
    summary = {
        "path": str(proj.path),
        "name": proj.name,
        "resolution": f"{proj.resolution[0]}x{proj.resolution[1]}",
        "fps": proj.fps,
        "declared_duration": proj.duration,
        "media_count": len(data.get("media", [])),
        "tracks": {kind: [t["name"] for t in data["tracks"][kind] if t["clips"]]
                   for kind in ("video", "audio", "graphics")},
        "clip_count": len(proj.all_clips()),
        "transitions": len(data.get("transitions", [])),
        "effects": len(data.get("effects", [])),
        "subtitles": len(data.get("subtitles", {}).get("cues", [])),
        "export": data.get("export", {}),
        "missing_media": missing,
        "timeline_end": _timeline_end(proj),
    }
    if args.json:
        output_json(summary)
        return 0
    print_table([
        {"key": "name", "value": summary["name"]},
        {"key": "path", "value": summary["path"]},
        {"key": "resolution", "value": summary["resolution"]},
        {"key": "fps", "value": summary["fps"]},
        {"key": "timeline_end", "value": f"{summary['timeline_end']:.2f}s"},
        {"key": "declared_duration", "value": f"{summary['declared_duration']}s"},
        {"key": "media", "value": summary["media_count"]},
        {"key": "clips", "value": summary["clip_count"]},
        {"key": "transitions", "value": summary["transitions"]},
        {"key": "effects", "value": summary["effects"]},
        {"key": "subtitle cues", "value": summary["subtitles"]},
        {"key": "export", "value": f"{summary['export'].get('format')} / "
                                   f"{summary['export'].get('codec')} / "
                                   f"{summary['export'].get('quality')}"},
    ], ["key", "value"], title=f"Project: {proj.name}")
    for m in missing:
        print(f"  MISSING MEDIA: {m}")
    if args.media:
        rows = [{"id": m["id"], "type": m["type"], "duration": m.get("duration", ""),
                 "resolution": (f"{m.get('width', '')}x{m.get('height', '')}"
                                if m.get("width") else ""),
                 "path": m["path"]} for m in data.get("media", [])]
        print_table(rows, ["id", "type", "duration", "resolution", "path"],
                    title="Media")
    if args.clips:
        rows = []
        for c in proj.all_clips():
            rows.append({"id": c["id"], "track": c.get("track", ""),
                         "media": c["media"], "start": c["start"],
                         "in": c["in"], "out": c["out"],
                         "speed": c.get("speed", 1.0)})
        print_table(rows, ["id", "track", "media", "start", "in", "out", "speed"],
                    title="Timeline clips")
    return 0


def _timeline_end(proj: Project) -> float:
    from vibestudio.rendering.builder import clip_timeline_end
    ends = [clip_timeline_end(c) for c in proj.all_clips()]
    return max(ends) if ends else 0.0


def cmd_validate(args) -> int:
    proj = find_project(args.project)
    proj.validate()
    missing = proj.validate_media()
    ok(f"Project schema OK ({proj.path})")
    for m in missing:
        print(f"  WARNING: {m}")
    return 0


def cmd_set(args) -> int:
    proj = find_project(args.project)
    parts = args.key.split(".")
    node = proj.data
    for key in parts[:-1]:
        if not isinstance(node, dict) or key not in node:
            raise UsageError(f"Unknown project key path {args.key!r}")
        node = node[key]
    leaf = parts[-1]
    if leaf not in node:
        known = ", ".join(node.keys())
        raise UsageError(f"Unknown key {leaf!r} (known: {known})")
    # parse value as JSON when possible, else string
    try:
        value = json.loads(args.value)
    except (json.JSONDecodeError, ValueError):
        value = args.value
    old = node[leaf]
    node[leaf] = value
    proj.validate()
    proj.backup()
    proj.save()
    ok(f"Set {args.key}: {old!r} -> {value!r}")
    return 0



def cmd_recover(args) -> int:
    proj_path = args.project
    if not proj_path:
        cwd = Path.cwd()
        for d in (cwd, *cwd.parents):
            if (d / "project.json").is_file():
                proj_path = d
                break
    if not proj_path:
        raise ProjectError("No project found.")
    p = Path(proj_path)
    f = p / "project.json" if p.is_dir() else p
    wd = f.parent / ".vibestudio"
    candidates = [wd / "project.autosave.json"]
    backups = sorted((wd / "backups").glob("project-*.json")) if (wd / "backups").is_dir() else []
    candidates += list(reversed(backups))
    for cand in candidates:
        if cand.is_file():
            try:
                data = load_json(cand)
                probe = Project(data, f)
                probe.validate()
                shutil.copy2(cand, f)
                ok(f"Recovered project.json from {cand}")
                return 0
            except Exception as e:
                print(f"  candidate {cand.name} unusable: {e}")
    raise ProjectError("No usable autosave or backup found.")


def cmd_backup(args) -> int:
    proj = find_project(args.project)
    b = proj.backup()
    ok(f"Backup written: {b}")
    return 0
