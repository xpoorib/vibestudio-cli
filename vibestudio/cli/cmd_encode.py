"""`vibe encode` - VibeEncode engine (Adobe Media Encoder counterpart).

Preset-driven batch transcoding of standalone files with progress and a
JSON report. Presets are real FFmpeg encode recipes, outputs re-probed.
"""

from __future__ import annotations

import json
from pathlib import Path

from vibestudio.cli.helpers import ok
from vibestudio.core.errors import UsageError


def register(sub) -> None:
    p = sub.add_parser("encode", help="VibeEncode batch transcode (Media Encoder-style)")
    s = p.add_subparsers(dest="encode_cmd", required=True)

    ps = s.add_parser("presets", help="list transcode presets")
    ps.set_defaults(func=cmd_presets)

    ps = s.add_parser("file", help="transcode one file")
    ps.add_argument("src")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--preset", required=True)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_file)

    ps = s.add_parser("queue", help="transcode many files into a folder")
    ps.add_argument("files", nargs="+")
    ps.add_argument("--output-dir", "-d", required=True)
    ps.add_argument("--preset", required=True)
    ps.add_argument("--force", action="store_true")
    ps.add_argument("--json", action="store_true", dest="as_json")
    ps.set_defaults(func=cmd_queue)


def cmd_presets(args) -> int:
    from vibestudio.encode.queue import ENCODER_PRESETS
    ok("Encode presets:")
    for name, spec in sorted(ENCODER_PRESETS.items()):
        ok(f"  {name:<14} -> .{spec['ext']:<4} {spec['description']}")
    return 0


def cmd_file(args) -> int:
    from vibestudio.encode.queue import transcode
    r = transcode(args.src, args.output, preset=args.preset,
                  force=args.force, progress=_progress())
    ok(f"Encoded {Path(r['input']).name} -> {Path(r['output']).name} "
       f"({r['resolution'] or 'audio'}, {r['size'] / 1024:.0f} KB, "
       f"{r['seconds']}s) [validated]")
    return 0


def cmd_queue(args) -> int:
    from vibestudio.encode.queue import run_queue
    report = run_queue(args.files, args.output_dir, preset=args.preset,
                       force=args.force, progress=_progress())
    if args.as_json:
        print(json.dumps(report, indent=2))
        return 0
    ok(f"Queue complete: {len(report['jobs'])} file(s) in "
       f"{report['total_seconds']}s total")
    for r in report["jobs"]:
        ok(f"  {Path(r['input']).name} -> {Path(r['output']).name} "
           f"({r['size'] / 1024:.0f} KB)")
    ok(f"Report: {args.output_dir}/encode-report-*.json")
    return 0


def _progress():
    """Callable progress callback (fraction) rendering a Progress bar."""
    from vibestudio.core.progress import Progress

    bar = Progress("encode")

    def cb(fraction: float, prog=None) -> None:
        bar.update(fraction)

    return cb
