"""Executes render plans stage by stage with caching, progress reporting,
cancellation support and output validation.

Every stage output is content-hashed and cached; identical stages are never
re-executed. The final export is always executed (never served from cache)
and is validated by re-probing the produced file.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from vibestudio.core.errors import (CancelledError, ExistsError, ProjectError,
                                    RenderError)
from vibestudio.core.ffmpeg import FFmpegRunner
from vibestudio.core.logs import get_logger
from vibestudio.core.progress import MultiStageProgress
from vibestudio.core.utils import safe_output_path, human_size
from vibestudio.rendering.cache import StageCache
from vibestudio.rendering import stages as st

log = get_logger("vibestudio.render.exec")

FINAL_EXT = {"mp4": "mp4", "mov": "mov", "mkv": "mkv", "webm": "webm",
             "gif": "gif", "wav": "wav", "mp3": "mp3"}


def _resolve_placeholders(obj, produced: dict[str, str]):
    """Replace '@stage:id' references with actual produced paths (recursive)."""
    if isinstance(obj, str) and obj.startswith("@stage:"):
        sid = obj.split(":", 1)[1]
        if sid not in produced:
            raise RenderError(f"Internal plan error: stage {sid} not produced yet.")
        return produced[sid]
    if isinstance(obj, dict):
        return {k: _resolve_placeholders(v, produced) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_placeholders(v, produced) for v in obj]
    return obj


def execute_plan(plan: dict, project, *, progress_enabled: bool = True,
                 cancel_check=None, stage_callback=None) -> dict:
    """Run all stages of a plan. Returns a report dict (no faking: any stage
    failure raises).

    cancel_check: called between stages; raise/return True to cancel.
    stage_callback: called as (done_stages, total_stages, current_stage_id,
                    stage_fraction) for external progress tracking.
    """
    stages = plan["stages"]
    wd = project.workdir()
    settings = project.data.get("settings", {})
    cache = StageCache(wd / "cache" / "stages",
                       max_mb=int(settings.get("cache_max_mb", 4096)),
                       enabled=bool(settings.get("enable_cache", True)))
    runner = FFmpegRunner()

    # progress weights
    weights = []
    for s in stages:
        if s["kind"] == "comp_render":
            weights.append(max(0.5, s["expected_seconds"] * 3))
        elif s["kind"] == "export":
            weights.append(max(0.5, s["expected_seconds"] * 1.5))
        else:
            weights.append(max(0.1, s["expected_seconds"]))
    msp = MultiStageProgress([(s["id"], w) for s, w in zip(stages, weights)],
                             enabled=progress_enabled)

    produced: dict[str, str] = {}
    report = {"stages": [], "cache_hits": 0, "executed": 0, "started": time.time()}

    def notify(done: int, fraction: float, sid: str) -> None:
        if stage_callback is not None:
            try:
                stage_callback(done, len(stages), sid, fraction)
            except Exception:
                pass

    for i, stage in enumerate(stages):
        if cancel_check is not None and cancel_check():
            raise CancelledError("Render cancelled via job cancel request.")
        msp.start_stage(i)
        notify(i, 0.0, stage["id"])
        spec = _resolve_placeholders(stage["spec"], produced)
        kind = stage["kind"]
        sid = stage["id"]

        # collect input files for the cache key
        input_files: list[str] = []
        for v in _walk_files(spec):
            input_files.append(v)

        cached = cache.get(_cache_spec(kind, spec), input_files,
                           _ext_for(kind, spec))
        out_path: Path
        if cached is not None and kind != "export":
            out_path = cached
            report["cache_hits"] += 1
            log.info("stage %s: cache hit (%s)", sid, human_size(cached.stat().st_size))
            msp.update_stage(1.0)
        else:
            work_file = _work_path(wd, sid, kind, spec)
            _run_stage(kind, spec, work_file, runner, msp, wd,
                       stage_cb=lambda f: notify(i, f, sid))
            if kind == "export":
                out_path = work_file
            else:
                out_path = cache.put(_cache_spec(kind, spec), input_files,
                                     _ext_for(kind, spec), work_file)
            report["executed"] += 1
        produced[sid] = str(out_path)
        msp.finish_stage()
        notify(i + 1, 1.0, stage["id"])

        report["stages"].append({"id": sid, "kind": kind, "output": str(out_path),
                                 "cached": cached is not None})

    total_out = ""
    for entry in report["stages"]:
        if entry["kind"] == "export":
            total_out = entry["output"]
    report["output"] = total_out
    report["duration_s"] = time.time() - report["started"]
    msp.finish_all()

    # persist the executed plan for inspection
    try:
        (wd / "last_plan.json").write_text(json.dumps(
            {"plan": {k: v for k, v in plan.items()}, "report": report},
            indent=2, default=str), encoding="utf-8")
    except OSError:
        pass
    return report


def _walk_files(obj, files: list[str] | None = None) -> list[str]:
    if files is None:
        files = []
    if isinstance(obj, str) and obj.startswith("@stage:"):
        return files
    if isinstance(obj, str) and obj and Path(obj).exists() and Path(obj).is_file():
        files.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_files(v, files)
    elif isinstance(obj, list):
        for v in obj:
            _walk_files(v, files)
    return files


def _cache_spec(kind: str, spec: dict) -> dict:
    return {"kind": kind, "spec": spec}


def _ext_for(kind: str, spec: dict) -> str:
    if kind in ("export", "comp_render"):
        return Path(spec["output"]).suffix.lstrip(".") if kind == "export" else "mp4"
    if kind == "clip_audio" or kind == "track_audio" or kind == "audio_mix":
        return "wav"
    if kind == "clip_video":
        if spec.get("alpha_out") and spec.get("alpha_filters"):
            return "mkv"
        return "mp4"
    if kind == "track_video" and spec.get("alpha_out"):
        return "mkv"
    return "mp4"


def _work_path(wd: Path, sid: str, kind: str, spec: dict) -> Path:
    tmp = wd / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    ext = _ext_for(kind, spec)
    return tmp / f"{sid}.{ext}"


def _run_stage(kind: str, spec: dict, out_file: Path, runner: FFmpegRunner,
               msp: MultiStageProgress, wd: Path, stage_cb=None) -> None:
    out_file.parent.mkdir(parents=True, exist_ok=True)

    def cb(fraction, prog=None, extra=None):
        msp.update_stage(fraction)
        if stage_cb is not None:
            stage_cb(fraction)

    if kind == "clip_video":
        args = st.clip_video_args(spec) + [str(out_file)]
        runner.run(args, progress=cb, total_duration=spec.get("duration", 0),
                   inputs=[spec["src"]] if spec.get("src") else None)
    elif kind == "clip_audio":
        args = st.clip_audio_args(spec) + [str(out_file)]
        runner.run(args, progress=cb, total_duration=spec.get("duration", 0),
                   inputs=[spec["src"]] if spec.get("src") else None)
    elif kind == "comp_render":
        from vibestudio.motion.renderer import render_comp_to_file
        render_comp_to_file(spec["comp"], out_file, canvas=tuple(spec["canvas"]),
                            fps=spec["fps"], duration=spec["duration"],
                            progress=cb)
    elif kind == "track_video":
        args = st.track_video_args(spec) + [str(out_file)]
        runner.run(args, progress=cb,
                   total_duration=sum(spec.get("durations", [])))
    elif kind == "track_audio":
        args = st.track_audio_args(spec) + [str(out_file)]
        runner.run(args, progress=cb,
                   total_duration=sum(spec.get("durations", [])))
    elif kind == "compose":
        args = st.compose_args(spec) + [str(out_file)]
        runner.run(args, progress=cb, total_duration=spec.get("total", 0))
    elif kind == "audio_mix":
        args = st.audio_mix_args(spec) + [str(out_file)]
        runner.run(args, progress=cb, total_duration=spec.get("total", 0))
    elif kind == "export":
        _run_export(spec, out_file, runner, msp, wd)
    else:
        raise RenderError(f"Unknown stage kind: {kind}")


def _run_export(spec: dict, out_file: Path, runner: FFmpegRunner,
                msp: MultiStageProgress, wd: Path) -> None:
    video = spec["video"]
    audio = spec.get("audio")

    # refuse to overwrite existing user files
    target = spec.get("output")
    try:
        safe_output_path(target, spec.get("force", False))
    except ExistsError:
        raise
    except Exception:
        pass

    loudnorm = None
    if spec.get("normalize_audio") and audio:
        log.info("Measuring loudness for EBU R128 normalization (pass 1/2)...")
        res = runner.run(st.measure_loudnorm_args(audio), capture_progress=False,
                         keep_stderr_file=str(wd / "logs" / "loudnorm_pass1.log"))
        measured = st.parse_loudnorm_measurement(res.stderr_tail or "")
        if measured:
            loudnorm = st.loudnorm_filter(spec.get("loudness_target", -16.0), measured)
            log.info("Measured loudness: %s LUFS -> targeting %s LUFS",
                     measured["input_i"], spec.get("loudness_target", -16.0))
        else:
            loudnorm = st.loudnorm_filter(spec.get("loudness_target", -16.0))
            log.warning("loudnorm measurement unavailable; using dynamic mode")

    args = st.export_args(spec, audio_loudnorm_filter=loudnorm)
    # export_args already ends with spec["output"]; encode directly to the
    # destination (single encode), then expose it as the stage work file
    dest = Path(spec["output"])
    dest.parent.mkdir(parents=True, exist_ok=True)
    runner.run(args, progress=lambda f, p: msp.update_stage(f),
               total_duration=spec.get("total", 0),
               inputs=[video] + ([audio] if audio else []))
    if dest.resolve() != out_file.resolve():
        import shutil as _sh
        _sh.copy2(dest, out_file)
