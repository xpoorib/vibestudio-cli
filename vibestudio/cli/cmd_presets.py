"""`vibe presets` command: list and inspect built-in presets."""

from __future__ import annotations

import argparse

from vibestudio.cli.helpers import output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("presets", help="built-in preset catalog")
    psub = p.add_subparsers(dest="presets_cmd", required=True)

    ps = psub.add_parser("list", help="project presets")
    ps.set_defaults(func=cmd_list)

    ps = psub.add_parser("show", help="show one preset's full JSON")
    ps.add_argument("name")
    ps.set_defaults(func=cmd_show)

    ps = psub.add_parser("grades", help="color grade presets")
    ps.set_defaults(func=cmd_grades)

    ps = psub.add_parser("motion", help="motion preset builders")
    ps.set_defaults(func=cmd_motion_presets)


def cmd_list(args) -> int:
    from vibestudio.presets.library import list_presets
    rows = list_presets()
    if args.json:
        output_json(rows)
        return 0
    print_table(rows, ["preset", "resolution", "fps", "description"],
                title="Project presets")
    ok("\nUse with: vibe init <name> --preset <preset>")
    return 0


def cmd_show(args) -> int:
    from vibestudio.presets.library import get_project_preset
    import json
    preset = get_project_preset(args.name)
    ok(json.dumps(preset, indent=2))
    return 0


def cmd_grades(args) -> int:
    from vibestudio.cli.cmd_video import cmd_grade_list
    return cmd_grade_list(args)


def cmd_motion_presets(args) -> int:
    rows = [
        {"preset": "motion text create", "desc": "kinetic|pop|fade_in|typewriter|bounce titles"},
        {"preset": "motion preset lower-third", "desc": "animated lower third"},
        {"preset": "motion preset intro", "desc": "intro sequence (logo + kinetic title)"},
        {"preset": "motion preset outro", "desc": "outro card"},
        {"preset": "motion preset logo-reveal", "desc": "logo reveal with ring"},
    ]
    if args.json:
        output_json(rows)
        return 0
    print_table(rows, ["preset", "desc"], title="Motion presets")
    return 0
