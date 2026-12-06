"""`vibe render` / `vibe export` / `vibe plan` / `vibe jobs` commands."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from vibestudio.core.errors import UsageError, ProjectError, CancelledError
from vibestudio.core.utils import parse_resolution, safe_output_path, human_size
from vibestudio.rendering.builder import build_plan
from vibestudio.rendering.executor import execute_plan
from vibestudio.rendering import jobs as J
from vibestudio.core.logs import setup_logging
from vibestudio.cli.helpers import find_project, output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("render", help="render the project timeline (real render)")
    p.add_argument("--output", "-o", default=None,
                   help="output file (default: exports/<name>-<timestamp>.<ext>)")
    p.add_argument("--quality", choices=["preview", "medium", "high", "max"],
                   default=None, help="override export quality")
    p.add_argument("--format", choices=["mp4", "mov", "mkv", "webm", "gif",
                                        "wav", "mp3"], default=None)
    p.add_argument("--codec", choices=["h264", "h265", "vp9", "gif", "pcm",
                                       "mp3", "prores"], default=None)
    p.add_argument("--resolution", default=None, help="export WxH override")
    p.add_argument("--fps", type=float, default=None, help="export fps override")
    p.add_argument("--force", action="store_true",
                   help="overwrite an existing output file")
    p.add_argument("--background", action="store_true",
                   help="run as a background job (survives CLI exit)")
    p.add_argument("--no-cache", action="store_true",
                   help="disable stage cache for this run")
    p.add_argument("--safe-guides", nargs="?", const="1", default=None,
                   metavar="PRESET",
                   help="burn in safe-area guides from a project preset "
                        "(default: instagram-reel-1080x1920-30fps)")
    p.set_defaults(func=cmd_render, kind="render")

    p = sub.add_parser("export", help="export the project (alias of render with "
                                      "explicit format)")
    p.add_argument("--format", "-f", choices=["mp4", "mov", "mkv", "webm", "gif",
                                              "wav", "mp3"], required=True)
    p.add_argument("--codec", choices=["h264", "h265", "vp9", "gif", "pcm",
                                       "mp3", "prores"], default=None)
    p.add_argument("--output", "-o", default=None)
    p.add_argument("--resolution", default=None, help="WxH, e.g. 1080x1920")
    p.add_argument("--fps", type=float, default=None)
    p.add_argument("--quality", choices=["preview", "medium", "high", "max"],
                   default=None)
    p.add_argument("--force", action="store_true")
    p.add_argument("--background", action="store_true")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--safe-guides", nargs="?", const="1", default=None,
                   metavar="PRESET")
    p.set_defaults(func=cmd_render, kind="export")

    p = sub.add_parser("plan", help="show the render plan without executing")
    p.add_argument("--output", "-o", default=None)
    p.add_argument("--quality", default=None)
    p.add_argument("--resolution", default=None)
    p.add_argument("--fps", type=float, default=None)
    p.add_argument("--json", action="store_true", dest="as_json",
                   help="print the full plan as JSON")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("jobs", help="background job management")
    jsub = p.add_subparsers(dest="jobs_cmd", required=True)

    pj = jsub.add_parser("list", help="list jobs")
    pj.set_defaults(func=cmd_jobs_list)

    pj = jsub.add_parser("status", help="one job's status")
    pj.add_argument("job_id")
    pj.add_argument("--wait", action="store_true",
                    help="block until the job finishes")
    pj.add_argument("--timeout", type=int, default=1800)
    pj.set_defaults(func=cmd_jobs_status)

    pj = jsub.add_parser("cancel", help="cancel a running job")
    pj.add_argument("job_id")
    pj.set_defaults(func=cmd_jobs_cancel)

    pj = jsub.add_parser("log", help="show a job's log tail")
    pj.add_argument("job_id")
    pj.add_argument("--lines", type=int, default=30)
    pj.set_defaults(func=cmd_jobs_log)


def _default_output(project, kind: str, fmt: str) -> Path:
    d = project.path.parent / "exports"
    stamp = Path(project.name).name
    from vibestudio.core.utils import unique_path
    return unique_path(d / f"{stamp}.{fmt}")


def _make_plan(args, project):
    fmt = args.format or project.data.get("export", {}).get("format", "mp4")
    if getattr(args, "kind", None) == "export" and args.format:
        fmt = args.format
        if args.codec:
            project.data["export"]["codec"] = args.codec
    if args.format:
        project.data["export"]["format"] = fmt
    if args.codec:
        project.data["export"]["codec"] = args.codec
    if args.quality:
        project.data["export"]["quality"] = args.quality
    output = args.output or str(_default_output(project, getattr(args, "kind", "render"), fmt))
    res = parse_resolution(args.resolution) if args.resolution else None
    if args.resolution:
        project.data["export"]["resolution"] = list(res)
    if args.fps:
        project.data["export"]["fps"] = args.fps
    if args.no_cache:
        project.data.setdefault("settings", {})["enable_cache"] = False
    guides = None
    sg = getattr(args, "safe_guides", None)
    if sg:
        from vibestudio.presets.library import PROJECT_PRESETS
        name = sg if isinstance(sg, str) and sg not in ("1", "true", "yes") \
            else "instagram-reel-1080x1920-30fps"
        if name not in PROJECT_PRESETS:
            raise UsageError(f"Unknown preset {name!r} for --safe-guides. "
                             "Run `vibe presets list` for names.")
        zones = PROJECT_PRESETS[name].get("safe_zones")
        if not zones:
            raise UsageError(f"Preset {name!r} defines no safe_zones.")
        guides = zones
    plan = build_plan(project, output=output, force=args.force,
                      resolution=res, fps=args.fps, safe_guides=guides)
    return plan, Path(output)


def cmd_render(args) -> int:
    project = find_project(args.project)
    project.migrate()
    plan, output = _make_plan(args, project)

    if args.background:
        job = J.create_job(project, ["vibe-render"])
        payload = {
            "plan": plan,
            "project_path": str(project.path),
            "output": str(output),
            "force": bool(args.force),
        }
        payload_file = project.workdir() / "jobs" / f"{job['id']}.payload.json"
        payload_file.write_text(json.dumps(payload, default=str))
        J.update_job(project, job["id"], payload=str(payload_file))
        J.start_job(project, job)
        ok(f"Background job started: {job['id']} (pid {job['pid']})")
        ok(f"  status: vibe jobs status {job['id']}")
        ok(f"  cancel: vibe jobs cancel {job['id']}")
        return 0

    report = execute_plan(plan, project)
    _validate_export(report, output, plan)
    if args.json:
        output_json(report)
        return 0
    ok(f"Render complete: {output} ({human_size(Path(output).stat().st_size)})")
    ok(f"  stages: {report['executed']} executed, {report['cache_hits']} cached, "
       f"{report['duration_s']:.1f}s")
    return 0


def _validate_export(report: dict, output: Path, plan: dict) -> None:
    """Never claim success for a file that is not a real, playable export."""
    if not Path(output).is_file():
        raise ProjectError(f"Export did not produce a file: {output}")
    if Path(output).stat().st_size == 0:
        raise ProjectError(f"Export file is empty: {output}")
    from vibestudio.core.media import probe
    info = probe(Path(output))
    fmt = plan["stages"][-1]["spec"]["format"]
    if fmt in ("mp4", "mov", "mkv", "webm") and not info.has_video:
        raise ProjectError(f"Export has no video stream: {output}")
    if info.duration < 0.1:
        raise ProjectError(f"Export duration suspiciously short: {info.duration}s")
    report["validated"] = {
        "duration": round(info.duration, 3),
        "resolution": f"{info.width}x{info.height}" if info.video else None,
        "fps": info.video.fps if info.video else None,
        "codec": info.video.codec if info.video else None,
        "size": info.size,
    }


def cmd_plan(args) -> int:
    project = find_project(args.project)
    fmt = args.format if hasattr(args, "format") and args.format else \
        project.data.get("export", {}).get("format", "mp4")
    output = args.output or str(_default_output(project, "plan", fmt))
    res = parse_resolution(args.resolution) if getattr(args, "resolution", None) else None
    plan = build_plan(project, output=output, quality=args.quality,
                      resolution=res, fps=args.fps)
    if args.as_json:
        output_json(plan)
        return 0
    ok(f"Render plan: {len(plan['stages'])} stages, timeline "
       f"{plan['total']:.2f}s, canvas {plan['canvas'][0]}x{plan['canvas'][1]}"
       f"@{plan['fps']:g}")
    rows = []
    for s in plan["stages"]:
        spec = s["spec"]
        detail = ""
        if s["kind"] == "clip_video":
            detail = f"{Path(spec['src']).name} {spec['in']:.2f}-{spec['out']:.2f}s"
        elif s["kind"] in ("track_video", "track_audio"):
            detail = f"{len(spec['items'])} items"
        elif s["kind"] == "compose":
            detail = f"{len(spec['units'])} units"
        elif s["kind"] == "export":
            detail = f"{spec['format']}/{spec['codec']} {spec['quality']}"
        rows.append({"stage": s["id"], "kind": s["kind"], "est_s": s["expected_seconds"],
                     "detail": detail})
    print_table(rows, ["stage", "kind", "est_s", "detail"], title="Stages")
    return 0


# ------------------------------------------------------------------ jobs

def cmd_jobs_list(args) -> int:
    project = find_project(args.project)
    jobs = []
    for j in J.list_jobs(project):
        j = J.refresh_status(project, j["id"])
        jobs.append(j)
    if args.json:
        output_json(jobs)
        return 0
    rows = [{
        "id": j["id"], "status": j["status"], "progress": f"{j['progress'] * 100:.0f}%",
        "stages": f"{j['stages_done']}/{j['stages_total']}",
        "output": Path(j["output"]).name if j.get("output") else "-",
        "error": (j.get("error") or "-")[:40],
    } for j in jobs]
    print_table(rows, ["id", "status", "progress", "stages", "output", "error"],
                title="Background jobs")
    return 0


def cmd_jobs_status(args) -> int:
    project = find_project(args.project)
    import time
    deadline = time.time() + max(10, args.timeout)
    while True:
        job = J.refresh_status(project, args.job_id)
        if not args.wait or job["status"] in ("done", "failed", "cancelled") \
                or time.time() > deadline:
            break
        time.sleep(2)
    if args.json:
        output_json(job)
        return 0
    ok(f"{job['id']}: {job['status']} ({job['progress'] * 100:.0f}%, "
       f"stages {job['stages_done']}/{job['stages_total']})")
    if job.get("output"):
        ok(f"  output: {job['output']}")
    if job.get("error"):
        ok(f"  error: {job['error']}")
        if job.get("error_detail"):
            print(job["error_detail"][-800:])
    return 0 if job["status"] == "done" else (4 if job["status"] == "cancelled" else 1)


def cmd_jobs_cancel(args) -> int:
    project = find_project(args.project)
    J.request_cancel(project, args.job_id)
    ok(f"Cancellation requested for {args.job_id}.")
    return 0


def cmd_jobs_log(args) -> int:
    project = find_project(args.project)
    job = J.read_job(project, args.job_id)
    log_path = Path(job["log"])
    if not log_path.is_file():
        ok("(no log yet)")
        return 0
    lines = log_path.read_text(errors="replace").splitlines()
    for line in lines[-args.lines:]:
        print(line)
    return 0


# ------------------------------------------------------- background worker

def run_background_job(job_id: str) -> int:
    """Internal entry for detached job processes (`vibe --internal-run-job <id>`)."""
    import time
    from vibestudio.core.project import Project
    from vibestudio.core.utils import atomic_write_json, load_json
    from vibestudio.rendering.executor import execute_plan
    from vibestudio.rendering.jobs import make_cancel_check

    setup_logging(quiet=True)
    payload = None
    for base in (Path.cwd(), Path.home()):
        for f in sorted(base.glob(f"**/.vibestudio/jobs/{job_id}.payload.json")):
            payload = f
            break
        if payload:
            break
    if payload is None:
        print(f"job payload not found for {job_id}", file=sys.stderr)
        return 1

    try:
        project = Project.load(payload.parent.parent.parent / "project.json")
    except Exception as e:
        print(f"cannot load project for job {job_id}: {e}", file=sys.stderr)
        return 1

    job_file = payload.parent / f"{job_id}.json"

    def set_state(**kw) -> None:
        try:
            data = load_json(job_file)
            data.update(kw)
            atomic_write_json(job_file, data)
        except Exception:
            pass

    data = load_json(payload)
    plan = data["plan"]
    output = Path(data["output"])
    force = bool(data.get("force"))
    set_state(stages_total=len(plan["stages"]))

    def stage_cb(done: int, total: int, sid: str, fraction: float) -> None:
        set_state(stages_done=done, progress=round(done / max(1, total), 4),
                  current_stage=sid, stage_fraction=round(fraction, 4))

    cancel = make_cancel_check(project, job_id)

    # A SIGTERM (e.g. taskkill / external stop) must still land in the job
    # file as "cancelled", not silently kill the worker.
    import signal

    def _sigterm_handler(signum, frame):
        raise CancelledError(f"Worker received signal {signum}")

    try:
        signal.signal(signal.SIGTERM, _sigterm_handler)
    except (ValueError, OSError):
        pass  # not main thread / unsupported

    try:
        report = execute_plan(plan, project, progress_enabled=False,
                              cancel_check=cancel, stage_callback=stage_cb)
        _validate_export(report, output, plan)
        set_state(status="done", progress=1.0, stages_done=len(plan["stages"]),
                  output=str(output), finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                  validated=report.get("validated"))
        return 0
    except CancelledError:
        set_state(status="cancelled",
                  finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        return 4
    except Exception as e:
        set_state(status="failed", error=str(e)[:500],
                  finished_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        return 1
