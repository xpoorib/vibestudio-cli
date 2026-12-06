"""Render plan builder: project JSON -> ordered list of executable stages.

Timeline semantics (validated, documented):
- The first video track (V1) is the base: a continuous stream (clips +
  black fillers + xfades), letterboxed onto the project canvas.
- Every other video/graphics track contributes overlay UNITS: a unit is a
  single clip or a chain of consecutive clips linked by transitions (real
  xfade). Each unit is overlaid on the composite at its absolute timeline
  window, at the position/scale baked from the clip (picture-in-picture).
- Audio: per-clip wav extraction, per-track concatenation (with silence
  fillers and acrossfade on transitions), then a master mix.
- Transitions consume `duration` seconds of overlap between adjacent clips.
"""

from __future__ import annotations

from pathlib import Path

from vibestudio.core.errors import ProjectError, MediaError
from vibestudio.core.logs import get_logger
from vibestudio.core.utils import parse_position
from vibestudio.video.color import effects_to_filters
from vibestudio.video.chroma import chroma_filter
from vibestudio.rendering.stages import QUALITY_SETTINGS

log = get_logger("vibestudio.render.plan")

EPS = 1e-4


def clip_timeline_duration(clip: dict) -> float:
    src = float(clip["out"]) - float(clip["in"])
    speed = float(clip.get("speed", 1.0)) or 1.0
    return max(0.04, src / speed)


def clip_timeline_end(clip: dict) -> float:
    return float(clip["start"]) + clip_timeline_duration(clip)


def _even_down(n: float) -> int:
    return max(2, int(n) - int(n) % 2)


def _unit_stream_len(unit: list[dict], links: list[dict]) -> float:
    return (sum(clip_timeline_duration(c) for c in unit)
            - sum(l["duration"] for l in links))


def safe_guides_filters(canvas: tuple[int, int],
                        zones: dict) -> list[str]:
    """Real burn-in safe-area guides (semi-transparent boxes + lines).

    zones: {"top": 0.14, "bottom": 0.12, "right": 0.10, "left": 0.0}
    fractions of the canvas; the inner rectangle is the safe area.
    """
    W, H = canvas
    top = float(zones.get("top", 0.0))
    bottom = float(zones.get("bottom", 0.0))
    right = float(zones.get("right", 0.0))
    left = float(zones.get("left", 0.0))
    if min(top, bottom, right, left) < 0 or max(top, bottom) >= 0.9:
        raise ProjectError("safe_zones fractions out of range")
    x0 = round(left * W)
    y0 = round(top * H)
    w = max(2, W - round(left * W) - round(right * W))
    h = max(2, H - round(top * H) - round(bottom * H))
    # dim only the unsafe strips (editor convention: the safe area stays
    # fully visible) + red frame on the boundary
    boxes = []
    if y0 > 0:
        boxes.append(f"drawbox=x=0:y=0:w={W}:h={y0}:color=black@0.45:t=fill")
    yb = y0 + h
    if yb < H:
        boxes.append(f"drawbox=x=0:y={yb}:w={W}:h={H - yb}:color=black@0.45:t=fill")
    if x0 > 0:
        boxes.append(f"drawbox=x=0:y={y0}:w={x0}:h={h}:color=black@0.45:t=fill")
    xr = x0 + w
    if xr < W:
        boxes.append(f"drawbox=x={xr}:y={y0}:w={W - xr}:h={h}:color=black@0.45:t=fill")
    boxes.append(f"drawbox=x={x0}:y={y0}:w={w}:h={h}:color=red@0.8:t=3")
    return [",".join(boxes)]


def build_plan(project, *, output: str | Path, quality: str | None = None,
               resolution: tuple[int, int] | None = None, fps: float | None = None,
               force: bool = False, skip_export: bool = False,
               safe_guides: dict | None = None) -> dict:
    data = project.data
    canvas = project.resolution
    W, H = canvas
    proj_fps = project.fps
    q = quality or data.get("export", {}).get("quality", "high")
    if q not in QUALITY_SETTINGS:
        raise ProjectError(f"Unknown quality {q!r}. Use preview|medium|high|max.")

    exp_resolution = resolution or data.get("export", {}).get("resolution") or None
    exp_fps = fps or data.get("export", {}).get("fps") or None
    if q == "preview" and exp_resolution is None:
        scale = 540.0 / min(W, H)
        exp_resolution = (_even_down(W * scale), _even_down(H * scale))
    if q == "preview" and exp_fps is None:
        exp_fps = min(proj_fps, 30)
    export_res = tuple(exp_resolution) if exp_resolution else canvas
    export_fps = float(exp_fps) if exp_fps else proj_fps

    stages: list[dict] = []

    def add_stage(kind: str, spec: dict, expected: float,
                  inputs: list[str] | None = None, stage_id: str | None = None) -> str:
        sid = stage_id or f"{kind}_{len(stages):03d}"
        stages.append({"id": sid, "kind": kind, "spec": spec,
                       "expected_seconds": round(expected, 3),
                       "inputs": inputs or []})
        return sid

    def media_path(entry: dict) -> str:
        p = Path(entry["path"])
        if not p.is_file():
            raise MediaError(f"Media file disappeared: {p}")
        if data.get("settings", {}).get("use_proxies"):
            proxy = project.workdir() / "proxies" / f"{p.stem}.proxy.mp4"
            if proxy.is_file():
                log.debug("using proxy for %s", p.name)
                return str(proxy)
        return str(p)

    def clip_filters(clip: dict, track_name: str) -> tuple[list[str], list[str]]:
        """Returns (opaque_filters, alpha_filters). Alpha filters (chroma key)
        are applied in a way that preserves the alpha channel."""
        filters: list[str] = []
        alpha: list[str] = []
        for fx in clip.get("effects", []):
            if fx["type"] == "chroma-key":
                alpha.append(chroma_filter(fx.get("params", {})))
            elif fx["type"] in ("grade", "lut", "eq"):
                filters += effects_to_filters(fx)
            else:
                raise ProjectError(f"Unsupported clip effect {fx['type']!r} on {clip['id']}")
        filters += [f for f in clip.get("filters", []) if f]
        for fx in data.get("effects", []):
            target = fx.get("target", "")
            if target in (track_name, f"track:{track_name}", clip["id"]):
                filters += effects_to_filters(fx)
        return filters, alpha

    trans_by_pair = {(t["clip_a"], t["clip_b"]): t
                     for t in data.get("transitions", [])}

    # --------------------------------------------------------------- helpers

    def overlay_geometry(clip: dict, entry: dict) -> dict:
        """Compute scaled size + absolute position for an overlay clip."""
        s = float(clip.get("scale", 1.0))
        mw = int(entry.get("width") or W)
        mh = int(entry.get("height") or H)
        fit = min(W / mw, H / mh)
        fw, fh = mw * fit, mh * fit
        sw, sh = _even_down(fw * s), _even_down(fh * s)
        px, py = parse_position(clip.get("position"), canvas, (sw, sh))
        return {"scale": s, "px": px, "py": py, "sw": sw, "sh": sh,
                "full_canvas": sw >= W and sh >= H}

    def walk_track(track: dict, kind: str) -> list[list[dict]] | tuple:
        """Sort clips; return units (transition-linked chains). Validates overlaps."""
        clips = sorted(track.get("clips", []), key=lambda c: float(c["start"]))
        if not clips:
            return []
        units: list[list[dict]] = []
        cur_unit: list[dict] = [clips[0]]
        cur_end = clip_timeline_end(clips[0])
        for prev, clip in zip(clips, clips[1:]):
            start = float(clip["start"])
            t = trans_by_pair.get((prev["id"], clip["id"]))
            if start < cur_end - EPS:
                if t and start >= float(prev["start"]) - EPS and \
                        start >= cur_end - float(t["duration"]) - EPS:
                    cur_unit.append(clip)
                    cur_end = clip_timeline_end(clip)
                    continue
                raise ProjectError(
                    f"Overlapping clips on track {track['name']}: {prev['id']} "
                    f"(ends {cur_end:.2f}s) and {clip['id']} (starts {start:.2f}s).",
                    hint="Put overlays on a separate track (V2, G1...) or split the clips.")
            if start > cur_end + EPS or t is None:
                units.append(cur_unit)
                cur_unit = [clip]
            else:
                cur_unit.append(clip)
            cur_end = clip_timeline_end(clip)
        units.append(cur_unit)
        return units

    # ---------------------------------------------------------- track passes

    compose_units: list[dict] = []
    audio_tracks: list[dict] = []

    def emit_audio_track(track: dict, clips: list[dict]) -> None:
        """Build the audio stream stage for one track (fillers inline)."""
        has_any_audio = False
        items: list[dict] = []
        durations: list[float] = []
        links: list[dict] = []
        prev_end = None
        for prev, clip in zip([None] + clips, clips):
            start = float(clip["start"])
            dur = clip_timeline_duration(clip)
            if prev_end is not None:
                t = trans_by_pair.get((prev["id"], clip["id"]))
                gap = start - prev_end
                if gap > EPS:
                    if t and gap >= -float(t["duration"]) - EPS and abs(gap + float(t["duration"])) <= EPS:
                        pass  # transition overlap, no filler
                    else:
                        items.append({"filler": gap})
                        durations.append(gap)
                        links.append(None)
                elif t and abs(gap + float(t["duration"])) <= EPS:
                    links.append({"type": t["type"], "duration": float(t["duration"])})
                else:
                    links.append(None)
            entry = project.media_entry_or_error(clip["media"])
            mtype = entry["type"]
            has_a = (mtype == "video" and bool(entry.get("has_audio"))) or mtype == "audio"
            if has_a:
                has_any_audio = True
            sid = add_stage("clip_audio", {
                "kind": "clip_audio",
                "src": media_path(entry) if mtype != "comp" else "",
                "src_type": "silence" if not has_a else
                            ("audio" if mtype == "audio" else "video"),
                "in": float(clip["in"]), "out": float(clip["out"]),
                "speed": float(clip.get("speed", 1.0)),
                "reversed": bool(clip.get("reversed", False)),
                "volume": float(clip.get("volume", 1.0)),
                "fade_in": float(clip.get("fade_in", 0)),
                "fade_out": float(clip.get("fade_out", 0)),
                "duration": dur,
            }, dur, inputs=[str(entry["path"])] if has_a and mtype != "comp" else [])
            items.append({"file": f"@stage:{sid}"})
            durations.append(dur)
            prev_end = start + dur
        if not has_any_audio:
            return
        stream_dur = sum(durations) - sum(l["duration"] for l in links if l)
        sid = add_stage("track_audio", {
            "kind": "track_audio", "items": items, "durations": durations,
            "links": links, "gain": float(track.get("gain", 1.0)),
            "canvas": list(canvas), "fps": proj_fps,
        }, sum(durations), inputs=[])
        audio_tracks.append({
            "file": f"@stage:{sid}", "shift": float(clips[0]["start"]),
            "gain": float(track.get("gain", 1.0)), "name": track["name"],
            "duration": stream_dur,
        })

    v_tracks = data["tracks"].get("video", [])
    g_tracks = data["tracks"].get("graphics", [])

    for track in v_tracks:
        clips = sorted(track.get("clips", []), key=lambda c: float(c["start"]))
        if not clips:
            continue
        is_base = track is v_tracks[0]
        emit_audio_track(track, clips)
        if is_base:
            # ---- continuous base stream with black fillers + xfades ------
            items: list[dict] = []
            durations: list[float] = []
            links: list[dict] = []
            prev_end = None
            for prev, clip in zip([None] + clips, clips):
                start = float(clip["start"])
                dur = clip_timeline_duration(clip)
                if prev_end is not None:
                    t = trans_by_pair.get((prev["id"], clip["id"]))
                    gap = start - prev_end
                    if t and abs(gap + float(t["duration"])) <= EPS:
                        links.append({"type": t["type"], "duration": float(t["duration"])})
                    else:
                        if gap > EPS:
                            items.append({"filler": gap})
                            durations.append(gap)
                            links.append(None)
                        elif gap < -EPS:
                            raise ProjectError(
                                f"Overlapping clips on base track {track['name']}.",
                                hint="Move overlays to another track.")
                        else:
                            links.append(None)
                sid = _emit_clip_video_stage(add_stage, clip, entry_ok(project, clip),
                                             canvas, proj_fps, base=True,
                                             clip_filters=clip_filters)
                items.append({"file": f"@stage:{sid}"})
                durations.append(dur)
                prev_end = start + dur
            stream_len = sum(durations) - sum(l["duration"] for l in links if l)
            sid = add_stage("track_video", {
                "kind": "track_video", "items": items, "durations": durations,
                "links": links, "canvas": list(canvas), "fps": proj_fps,
                "name": track["name"],
            }, sum(durations), inputs=[])
            compose_units.append({
                "file": f"@stage:{sid}", "start": float(clips[0]["start"]),
                "end": float(clips[0]["start"]) + stream_len,
                "px": 0, "py": 0, "opacity": 1.0, "blend": None,
                "full_canvas": True, "name": track["name"],
            })
        else:
            # ---- overlay track: one unit per transition-linked chain ------
            units = walk_track(track, "video")
            _emit_overlay_units(add_stage, project, units, canvas, proj_fps,
                                compose_units, clip_filters, overlay_geometry,
                                track["name"], media_path)

    for track in g_tracks:
        clips = sorted(track.get("clips", []), key=lambda c: float(c["start"]))
        if not clips:
            continue
        emit_audio_track(track, clips)
        units = walk_track(track, "graphics")
        _emit_overlay_units(add_stage, project, units, canvas, proj_fps,
                            compose_units, clip_filters, overlay_geometry,
                            track["name"], media_path, media_lookup=True)

    # ------------------------------------------------------------ total time

    ends = [u["end"] for u in compose_units] + \
           [t["shift"] + t.get("duration", 0.0) for t in audio_tracks]
    total = max(ends) if ends else 0.0
    proj_dur = float(data["project"].get("duration") or 0)
    if proj_dur > 0:
        total = max(total, proj_dur)
    if total <= 0:
        raise ProjectError("Timeline is empty - nothing to render.",
                           hint="Add clips with `vibe timeline add <media> --track V1`.")

    # ------------------------------------------------------- compose + mix

    c_sid = add_stage("compose", {
        "kind": "compose", "canvas": list(canvas), "fps": proj_fps,
        "total": total, "units": compose_units,
    }, total)
    mix_sid = add_stage("audio_mix", {
        "kind": "audio_mix", "total": total,
        "tracks": [{"file": t["file"], "shift": t["shift"], "gain": t["gain"]}
                   for t in audio_tracks],
    }, total)

    if skip_export:
        return {"stages": stages, "total": total, "canvas": list(canvas),
                "fps": proj_fps}

    # ------------------------------------------------------------- export

    exp = dict(data.get("export", {}))
    fmt = exp.get("format", "mp4")
    codec = exp.get("codec") or {"mp4": "h264", "webm": "vp9", "gif": "gif",
                                 "mkv": "h264", "wav": "pcm", "mp3": "mp3",
                                 "mov": "h264"}.get(fmt, "h264")
    extra_filters: list[str] = []
    for fx in data.get("effects", []):
        if fx.get("target") in ("timeline", "export", "final"):
            extra_filters += effects_to_filters(fx)

    sub_cfg = data.get("subtitles", {})
    subtitles = None
    if sub_cfg.get("burn_in") and sub_cfg.get("cues"):
        srt_path = project.workdir() / "subtitles" / "burn.srt"
        srt_path.parent.mkdir(parents=True, exist_ok=True)
        from vibestudio.video.subtitles import write_srt
        write_srt(sub_cfg["cues"], srt_path)
        fonts_dir = Path(__file__).parent.parent / "assets" / "fonts"
        subtitles = {"srt": str(srt_path), "fontsdir": str(fonts_dir),
                     "style": sub_cfg.get("style", {})}

    export_spec = {
        "kind": "export",
        "video": f"@stage:{c_sid}",
        "audio": f"@stage:{mix_sid}",
        "total": total,
        "canvas": list(canvas),
        "canvas_fps": proj_fps,
        "format": fmt,
        "codec": codec,
        "quality": q,
        "resolution": list(export_res),
        "fps": export_fps,
        "subtitles": subtitles,
        "extra_video_filters": extra_filters + (safe_guides_filters(canvas, safe_guides)
                                                if safe_guides else []),
        "output": str(output),
        "force": bool(force),
        "normalize_audio": bool(exp.get("normalize_audio")),
        "loudness_target": float(exp.get("loudness_target", -16.0)),
    }
    add_stage("export", export_spec, total, inputs=[])
    return {"stages": stages, "total": total, "canvas": list(canvas),
            "fps": proj_fps}


# ---------------------------------------------------------------------------
# small helpers kept module-level for testability

def entry_ok(project, clip: dict) -> dict:
    return project.media_entry_or_error(clip["media"])


def _emit_clip_video_stage(add_stage, clip: dict, entry: dict, canvas,
                           fps: float, base: bool, clip_filters,
                           src_override: str | None = None,
                           src_type_override: str | None = None) -> str:
    mtype = src_type_override or entry["type"]
    src = src_override or entry["path"]
    if mtype == "comp":
        sid = add_stage("comp_render", {
            "kind": "comp_render",
            "comp": entry["path"], "duration": clip_timeline_duration(clip),
            "canvas": list(canvas), "fps": fps,
            "scale": float(clip.get("scale", 1.0)),
            "position": clip.get("position"),
            "opacity": float(clip.get("opacity", 1.0)),
            "base": base,
        }, clip_timeline_duration(clip))
        return sid
    opaque, alpha = clip_filters(clip, clip.get("track", ""))
    spec = {
        "kind": "clip_video",
        "src": str(src),
        "src_type": mtype,
        "in": float(clip["in"]), "out": float(clip["out"]),
        "speed": float(clip.get("speed", 1.0)),
        "reversed": bool(clip.get("reversed", False)),
        "canvas": list(canvas), "fps": fps,
        "fit": "cover" if clip.get("fit") == "cover" else "contain",
        "scale": float(clip.get("scale", 1.0)),
        "rotation": float(clip.get("rotation", 0.0)),
        "base": base,
        "filters": opaque,
        "alpha_filters": alpha,
        "duration": clip_timeline_duration(clip),
    }
    if not base and alpha:
        spec["alpha_out"] = True
    return add_stage("clip_video", spec, clip_timeline_duration(clip),
                     inputs=[str(src)])


def _tracked_position_expr(clip: dict, project, canvas) -> dict | None:
    """Resolve a clip's `track` spec into canvas-space overlay expressions.

    Track points are stored in the SOURCE media's pixel space; they are
    mapped to the canvas assuming that media is displayed full-canvas with
    contain fit (the standard base-clip case).
    """
    spec = clip.get("motion_track")
    if not spec:
        return None
    from vibestudio.video.tracking import (load_track,
                                           points_to_overlay_expr)
    points = spec.get("points")
    if not points and spec.get("file"):
        points = load_track(spec["file"])["points"]
    if not points or len(points) < 2:
        raise ProjectError(
            f"Clip {clip['id']}: track spec needs 'points' (>=2) or 'file'.")
    # map source-space coordinates to canvas space
    src_path = spec.get("media") and project.media_entry_or_error(spec["media"])["path"]
    if src_path:
        from vibestudio.core.media import probe
        info = probe(src_path)
        sw, sh = info.width, info.height
    else:
        # same media as the clip itself
        entry = project.media_entry_or_error(clip["media"])
        sw = int(entry.get("width") or canvas[0])
        sh = int(entry.get("height") or canvas[1])
    W, H = canvas
    fit = min(W / sw, H / sh)
    ox = (W - sw * fit) / 2
    oy = (H - sh * fit) / 2
    mapped = [{"t": pt["t"],
               "x": int(round(pt["x"] * fit + ox)),
               "y": int(round(pt["y"] * fit + oy))}
              for pt in points]
    return points_to_overlay_expr(mapped)


def _emit_overlay_units(add_stage, project, units, canvas, proj_fps,
                        compose_units, clip_filters, overlay_geometry,
                        track_name: str, media_path, media_lookup: bool = False) -> None:
    W, H = canvas
    for unit in units:
        first = unit[0]
        entry = project.media_entry_or_error(first["media"])
        geom = overlay_geometry(first, entry)

        # consistency within a transition-linked unit
        if len(unit) > 1:
            for c in unit[1:]:
                if (float(c.get("scale", 1.0)) != geom["scale"]
                        or c.get("position") != first.get("position")):
                    raise ProjectError(
                        f"Clips linked by a transition on track {track_name} must "
                        "share the same scale/position (clip "
                        f"{first['id']} vs {c['id']}).")

        unit_links: list[dict] = []
        for a, b in zip(unit, unit[1:]):
            t = project.data.get("transitions", [])
            match = [x for x in t if x["clip_a"] == a["id"] and x["clip_b"] == b["id"]]
            if match:
                unit_links.append({"type": match[0]["type"],
                                   "duration": float(match[0]["duration"])})
            else:
                unit_links.append(None)

        if len(unit) == 1:
            clip = first
            if entry["type"] == "comp":
                sid = _emit_clip_video_stage(add_stage, clip, entry, canvas,
                                             proj_fps, base=False, clip_filters=clip_filters)
            else:
                sid = _emit_clip_video_stage(add_stage, clip, entry, canvas,
                                             proj_fps, base=False, clip_filters=clip_filters)
            unit_file = f"@stage:{sid}"
            unit_len = clip_timeline_duration(clip)
        else:
            items = []
            durations = []
            unit_has_alpha = False
            for clip in unit:
                e2 = project.media_entry_or_error(clip["media"])
                sid = _emit_clip_video_stage(add_stage, clip, e2, canvas,
                                             proj_fps, base=False, clip_filters=clip_filters)
                items.append({"file": f"@stage:{sid}"})
                durations.append(clip_timeline_duration(clip))
            sid = add_stage("track_video", {
                "kind": "track_video", "items": items, "durations": durations,
                "links": unit_links, "canvas": list(canvas), "fps": proj_fps,
                "name": f"{track_name}-unit",
                "alpha_out": unit_has_alpha,
            }, sum(durations), inputs=[])
            unit_file = f"@stage:{sid}"
            unit_len = sum(durations) - sum(l["duration"] for l in unit_links if l)

        unit_start = float(first["start"])
        unit_entry = {
            "file": unit_file, "start": unit_start,
            "end": unit_start + unit_len,
            "px": geom["px"], "py": geom["py"],
            "opacity": float(first.get("opacity", 1.0)),
            "blend": first.get("blend"),
            "full_canvas": geom["full_canvas"],
            "name": track_name,
        }
        track_exprs = _tracked_position_expr(first, project, canvas)
        if track_exprs:
            # tracked overlays follow the mapped position expression
            unit_entry["x_expr"] = track_exprs["x_expr"]
            unit_entry["y_expr"] = track_exprs["y_expr"]
        compose_units.append(unit_entry)
