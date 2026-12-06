"""`vibe agent`: natural-language editing instructions (fully local)."""

from __future__ import annotations

import argparse
import json

from vibestudio.cli.helpers import find_project, output_json, ok


def register(sub) -> None:
    p = sub.add_parser("agent", help="autonomous editing from natural language "
                                     "(local, no AI API required)")
    p.add_argument("instruction", help='e.g. "Create a cinematic 20-second '
                                       'Instagram Reel about AI programming"')
    p.add_argument("--render", action="store_true", help="render final output")
    p.add_argument("--preview", action="store_true",
                   help="render a fast preview first")
    p.add_argument("--dry-run", action="store_true", help="plan only, no changes")
    p.add_argument("--no-ollama", action="store_true",
                   help="skip the optional local Ollama refinement")
    p.set_defaults(func=cmd_agent)


def cmd_agent(args) -> int:
    from vibestudio.agent.engine import build_agent_plan, try_ollama_refine
    project = find_project(args.project)
    ok(f"Agent: analyzing instruction...")
    plan = build_agent_plan(project, args.instruction,
                            render_preview=args.preview or args.render,
                            render_final=args.render,
                            dry_run=args.dry_run)
    if not args.no_ollama:
        sug = try_ollama_refine(args.instruction, plan)
        if sug:
            ok(f"Agent: local Ollama refinement applied: {json.dumps(sug)}")
    if args.json:
        output_json({
            "instruction": plan.instruction,
            "style": plan.style,
            "aspect": plan.aspect,
            "duration": plan.duration,
            "scenes": plan.scenes,
            "steps": plan.steps,
            "warnings": plan.warnings,
            "media_used": plan.media_used,
            "preview": plan.preview_output,
            "final": plan.final_output,
        })
        return 0
    ok(f"Style: {plan.style} | aspect {plan.aspect} | target {plan.duration:g}s")
    for s in plan.steps:
        ok(f"  [{s['step']:2d}] {s['action']}: {s['detail']}")
    for w in plan.warnings:
        ok(f"  WARNING: {w}")
    if plan.preview_output:
        ok(f"Preview: {plan.preview_output}")
    if plan.final_output:
        ok(f"Final:   {plan.final_output}")
    if not args.render and not args.dry_run:
        ok("\nProject timeline rebuilt. Review with `vibe project info --clips`, "
           "then run `vibe render` or re-run with --render.")
    return 0
