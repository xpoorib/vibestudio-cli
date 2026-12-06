"""`vibe video` and `vibe audio` commands: effects, transitions, subtitles,
scenes, proxies, and audio operations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from vibestudio.core.errors import UsageError, InputError, ProjectError
from vibestudio.core.media import probe
from vibestudio.core.utils import safe_output_path, parse_time
from vibestudio.transitions.types import validate_transition_type
from vibestudio.rendering.builder import clip_timeline_duration
from vibestudio.cli.helpers import find_project, output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("video", help="video effects and clip operations")
    vsub = p.add_subparsers(dest="video_cmd", required=True)

    ps = vsub.add_parser("transition", help="add a transition between two clips")
    ps.add_argument("clip_a", help="first clip id")
    ps.add_argument("clip_b", help="second clip id")
    ps.add_argument("--type", "-T", default="fade",
                    help="fade|dissolve|wipeleft|circleopen|pixelize|... "
                         "(%d types, see `vibe video transitions`)" % 29)
    ps.add_argument("--duration", "-d", type=float, default=0.5,
                    help="transition duration in seconds (default 0.5)")
    ps.set_defaults(func=cmd_transition)

    ps = vsub.add_parser("transitions", help="list available transition types")
    ps.set_defaults(func=cmd_transition_list)

    ps = vsub.add_parser("color-grade", help="apply a color grade to clips/track/timeline")
    ps.add_argument("--preset", "-P", default="cinematic",
                    help="grade preset (see `vibe presets grades`)")
    ps.add_argument("--clip", default=None, help="target clip id")
    ps.add_argument("--track", default=None, help="target track name")
    ps.add_argument("--timeline", action="store_true",
                    help="apply to the whole timeline (final look)")
    ps.add_argument("--remove", action="store_true", help="remove matching grades")
    ps.set_defaults(func=cmd_color_grade)

    ps = vsub.add_parser("grade-list", help="list color grade presets")
    ps.set_defaults(func=cmd_grade_list)

    ps = vsub.add_parser("adjust", help="manual per-clip adjustments (eq)")
    ps.add_argument("--clip", required=True, help="target clip id")
    ps.add_argument("--brightness", type=float, default=None)
    ps.add_argument("--contrast", type=float, default=None)
    ps.add_argument("--saturation", type=float, default=None)
    ps.add_argument("--gamma", type=float, default=None)
    ps.add_argument("--hue", type=float, default=None, help="-180..180")
    ps.add_argument("--temp", type=float, default=None, help="-1..1 warm/cool")
    ps.add_argument("--sharpen", type=float, default=None, help="0..3")
    ps.add_argument("--remove", action="store_true", help="remove adjustments")
    ps.set_defaults(func=cmd_adjust)

    ps = vsub.add_parser("lut", help="attach a .cube LUT to a clip or track")
    ps.add_argument("file", help="path to .cube LUT")
    ps.add_argument("--clip", default=None)
    ps.add_argument("--track", default=None)
    ps.add_argument("--remove", action="store_true")
    ps.set_defaults(func=cmd_lut)

    ps = vsub.add_parser("chroma-key", help="green-screen key a clip")
    ps.add_argument("clip", help="clip id")
    ps.add_argument("--color", default="#00FF00", help="key color (default green)")
    ps.add_argument("--similarity", type=float, default=0.12, help="0..1")
    ps.add_argument("--blend", type=float, default=0.03, help="0..1 edge softness")
    ps.add_argument("--remove", action="store_true")
    ps.set_defaults(func=cmd_chroma)

    ps = vsub.add_parser("speed", help="change playback speed of a clip")
    ps.add_argument("clip", help="clip id")
    ps.add_argument("--factor", type=float, required=True, help="0.25..4 (0.5 = slow-mo)")
    ps.set_defaults(func=cmd_speed)

    ps = vsub.add_parser("reverse", help="toggle reversed playback on a clip")
    ps.add_argument("clip", help="clip id")
    ps.set_defaults(func=cmd_reverse)

    ps = vsub.add_parser("subtitles", help="subtitle workflows")
    ssub = ps.add_subparsers(dest="sub_cmd", required=True)

    pg = ssub.add_parser("generate", help="generate captions (local, no cloud)")
    pg.add_argument("--source", "-S", required=True,
                    help="media id/file containing speech (or any media + transcript)")
    pg.add_argument("--language", default=None,
                    help="language hint for whisper (auto-detect if omitted)")
    pg.add_argument("--transcript", default=None,
                    help="plain-text transcript file (no-AI alignment path)")
    pg.add_argument("--whisper-model", default="small",
                    help="faster-whisper model size (tiny|base|small|medium)")
    pg.add_argument("--output", "-o", default=None, help="output .srt path")
    pg.add_argument("--burn-in", action="store_true",
                    help="also mark subtitles for burn-in at export")
    pg.set_defaults(func=cmd_subtitles_generate)

    ps2 = ssub.add_parser("import", help="import an .srt/.vtt file")
    ps2.add_argument("file", help="subtitle file")
    ps2.add_argument("--burn-in", action="store_true")
    ps2.set_defaults(func=cmd_subtitles_import)

    ps2 = ssub.add_parser("style", help="style burned-in captions")
    ps2.add_argument("--font", default=None)
    ps2.add_argument("--font-size", type=int, default=None)
    ps2.add_argument("--color", default=None)
    ps2.add_argument("--outline-color", default=None)
    ps2.add_argument("--align", type=int, default=None,
                     help="libass alignment (2=bottom, 5=middle, 8=top)")
    ps2.add_argument("--margin-v", type=int, default=None)
    ps2.set_defaults(func=cmd_subtitles_style)

    ps2 = ssub.add_parser("clear", help="remove all cues")
    ps2.set_defaults(func=cmd_subtitles_clear)

    ps = vsub.add_parser("scenes", help="detect scene cuts in a media file")
    ps.add_argument("target", help="media id or path")
    ps.add_argument("--threshold", type=float, default=0.3,
                    help="scene change sensitivity 0..1 (default 0.3)")
    ps.set_defaults(func=cmd_scenes)

    ps = vsub.add_parser("track-motion", help="track a region across frames "
                                              "(template matching, local)")
    ps.add_argument("target", help="media id or path")
    ps.add_argument("--region", required=True, help="x,y,w,h in source pixels")
    ps.add_argument("--start", type=float, default=0.0)
    ps.add_argument("--end", type=float, default=None)
    ps.add_argument("--output", "-o", default=None, help="save track JSON here")
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_track_motion)

    ps = vsub.add_parser("proxy", help="generate a low-res proxy for smooth editing")
    ps.add_argument("target", help="media id or path")
    ps.add_argument("--output", "-o", default=None)
    ps.set_defaults(func=cmd_proxy)

    p = sub.add_parser("audio", help="audio operations")
    asub = p.add_subparsers(dest="audio_cmd", required=True)

    pa = asub.add_parser("normalize", help="EBU R128 loudness normalization")
    pa.add_argument("--file", default=None,
                    help="specific file (default: render the project mix)")
    pa.add_argument("--target", type=float, default=-16.0,
                    help="target LUFS (default -16, Instagram/YouTube loudness)")
    pa.add_argument("--output", "-o", default=None)
    pa.add_argument("--analyze-only", action="store_true")
    pa.set_defaults(func=cmd_audio_normalize)

    pa = asub.add_parser("extract", help="extract audio from a clip/video")
    pa.add_argument("target", help="media id or path")
    pa.add_argument("--format", choices=["wav", "mp3", "aac", "flac"], default="wav")
    pa.add_argument("--output", "-o", required=True)
    pa.add_argument("--force", action="store_true")
    pa.set_defaults(func=cmd_audio_extract)

    pa = asub.add_parser("fade", help="add fade in/out to an audio file")
    pa.add_argument("file")
    pa.add_argument("--fade-in", type=float, default=0.0)
    pa.add_argument("--fade-out", type=float, default=0.0)
    pa.add_argument("--output", "-o", required=True)
    pa.add_argument("--force", action="store_true")
    pa.set_defaults(func=cmd_audio_fade)

    pa = asub.add_parser("volume", help="set clip audio volume automation")
    pa.add_argument("clip", help="clip id")
    pa.add_argument("--volume", type=float, required=True, help="0..4")
    pa.add_argument("--fade-in", type=float, default=None)
    pa.add_argument("--fade-out", type=float, default=None)
    pa.set_defaults(func=cmd_audio_volume)


# ---------------------------------------------------------------- transitions

def cmd_transition(args) -> int:
    if args.duration <= 0 or args.duration > 10:
        raise UsageError("--duration must be within (0, 10]")
    ttype = validate_transition_type(args.type)
    proj = find_project(args.project)
    a = proj.get_clip(args.clip_a)
    b = proj.get_clip(args.clip_b)
    if a["track"] != b["track"]:
        raise UsageError(
            f"Transitions link adjacent clips on the SAME track "
            f"({a['track']} vs {b['track']}).")
    da = clip_end(a) - float(a["start"])
    db = clip_end(b) - float(b["start"])
    if args.duration > min(da, db):
        raise UsageError(
            f"Transition duration {args.duration}s exceeds a clip length "
            f"(A: {da:.2f}s, B: {db:.2f}s).")
    # b must start at the transition-overlap point relative to a's end.
    # Directly adjacent clips (a cut point) are shifted automatically - the
    # way an NLE drops a transition onto a cut.
    a_end = clip_end(a)
    b_start = float(b["start"])
    overlap = a_end - b_start
    if abs(overlap) <= 0.02:
        new_start = round(a_end - args.duration, 3)
        b["start"] = new_start
        ok(f"Auto-shifted {b['id']} to {new_start:.2f}s to make room for the "
           f"{args.duration}s transition.")
    elif abs(overlap - args.duration) > 0.02:
        raise ProjectError(
            f"Clips must overlap by exactly the transition duration. "
            f"Currently clip_b starts {b_start:.2f}s while clip_a ends "
            f"{a_end:.2f}s (overlap {overlap:.2f}s vs needed {args.duration:.2f}s).",
            hint=f"Move clip_b to start at {a_end - args.duration:.2f}s: "
                 f"vibe timeline move {b['id']} --start {a_end - args.duration:.2f}")
    # replace existing transition between the same pair
    proj.data["transitions"] = [
        tr for tr in proj.data.get("transitions", [])
        if not (tr["clip_a"] == a["id"] and tr["clip_b"] == b["id"])]
    tr = {"id": f"tr_{len(proj.data['transitions']) + 1:02d}",
          "clip_a": a["id"], "clip_b": b["id"], "type": ttype,
          "duration": args.duration}
    proj.data["transitions"].append(tr)
    proj.autosave()
    proj.save()
    ok(f"Transition {ttype} ({args.duration}s) between {a['id']} and {b['id']}")
    return 0


def clip_end(clip: dict) -> float:
    from vibestudio.rendering.builder import clip_timeline_end
    return clip_timeline_end(clip)


def cmd_transition_list(args) -> int:
    from vibestudio.transitions.types import VIDEO_TRANSITIONS
    rows = [{"type": t} for t in sorted(VIDEO_TRANSITIONS)]
    if args.json:
        output_json(rows)
        return 0
    print_table(rows, ["type"], title="Transitions (FFmpeg xfade)")
    return 0


# ---------------------------------------------------------------- color

def cmd_color_grade(args) -> int:
    proj = find_project(args.project)
    targets = []
    if args.clip:
        proj.get_clip(args.clip)
        targets.append(args.clip)
    elif args.track:
        if not proj.track(args.track):
            raise UsageError(f"Unknown track {args.track!r}")
        targets.append(args.track)
    elif args.timeline:
        targets.append("timeline")
    else:
        raise UsageError("Choose a target: --clip <id>, --track <name> "
                         "or --timeline.")
    # remove previous matching grades on the same targets
    if args.remove:
        before = len(proj.data["effects"])
        proj.data["effects"] = [
            fx for fx in proj.data["effects"]
            if not (fx["type"] == "grade" and fx.get("target") in targets)]
        removed = before - len(proj.data["effects"])
        proj.save()
        ok(f"Removed {removed} grade effect(s) from {', '.join(targets)}.")
        return 0
    # verify the preset resolves before saving
    from vibestudio.video.color import grade_preset
    preset = grade_preset(args.preset)
    proj.data["effects"].append({
        "id": f"fx_{len(proj.data['effects']) + 1:02d}",
        "type": "grade",
        "target": targets[0],
        "params": {"preset": args.preset},
    })
    proj.autosave()
    proj.save()
    ok(f"Applied grade '{args.preset}' to {targets[0]} "
       f"({preset.get('description', '')})")
    return 0


def cmd_grade_list(args) -> int:
    from vibestudio.video.color import load_grade_presets
    presets = load_grade_presets()
    rows = [{"preset": k, "description": v.get("description", "")}
            for k, v in sorted(presets.items())]
    if args.json:
        output_json(rows)
        return 0
    print_table(rows, ["preset", "description"], title="Color grades")
    return 0


def cmd_adjust(args) -> int:
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    params = {}
    for key in ("brightness", "contrast", "saturation", "gamma", "hue",
                "temp", "sharpen"):
        v = getattr(args, key)
        if v is not None:
            params[key] = v
    if args.remove:
        clip["effects"] = [fx for fx in clip.get("effects", [])
                           if fx["type"] != "eq"]
        proj.save()
        ok(f"Removed adjustments from {clip['id']}.")
        return 0
    if not params:
        raise UsageError("No adjustment values given (brightness, contrast, ...).")
    from vibestudio.video.color import eq_filters
    eq_filters(params)  # validates ranges
    clip.setdefault("effects", [])
    clip["effects"] = [fx for fx in clip["effects"] if fx["type"] != "eq"]
    clip["effects"].append({"type": "eq", "params": params})
    proj.autosave()
    proj.save()
    ok(f"Adjustments set on {clip['id']}: "
       + ", ".join(f"{k}={v}" for k, v in params.items()))
    return 0


def cmd_lut(args) -> int:
    proj = find_project(args.project)
    target = args.clip or args.track
    if not target:
        raise UsageError("Pass --clip <id> or --track <name>.")
    if args.clip:
        proj.get_clip(args.clip)
    elif not proj.track(args.track):
        raise UsageError(f"Unknown track {args.track!r}")
    if args.remove:
        proj.data["effects"] = [fx for fx in proj.data["effects"]
                                if not (fx["type"] == "lut" and fx["target"] == target)]
        proj.save()
        ok(f"Removed LUT from {target}.")
        return 0
    p = Path(args.file)
    if not p.is_file():
        raise InputError(f"LUT file not found: {p}")
    if p.suffix.lower() != ".cube":
        raise UsageError("Only .cube LUT files are supported.")
    proj.data["effects"].append({
        "id": f"fx_{len(proj.data['effects']) + 1:02d}",
        "type": "lut", "target": target, "params": {"path": str(p.resolve())}})
    proj.autosave()
    proj.save()
    ok(f"LUT attached to {target}: {p.name}")
    return 0


def cmd_chroma(args) -> int:
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    if args.remove:
        clip["effects"] = [fx for fx in clip.get("effects", [])
                           if fx["type"] != "chroma-key"]
        proj.save()
        ok(f"Removed chroma key from {clip['id']}.")
        return 0
    if not 0 <= args.similarity <= 1 or not 0 <= args.blend <= 1:
        raise UsageError("--similarity and --blend must be within [0, 1]")
    clip.setdefault("effects", [])
    clip["effects"] = [fx for fx in clip["effects"] if fx["type"] != "chroma-key"]
    clip["effects"].append({"type": "chroma-key", "params": {
        "color": args.color, "similarity": args.similarity, "blend": args.blend}})
    proj.autosave()
    proj.save()
    ok(f"Chroma key on {clip['id']}: color {args.color}, "
       f"similarity {args.similarity}, blend {args.blend}")
    return 0


def cmd_speed(args) -> int:
    if args.factor <= 0 or args.factor > 4:
        raise UsageError("--factor must be within (0, 4] (0.5 = half speed)")
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    old = float(clip.get("speed", 1.0))
    clip["speed"] = args.factor
    proj.autosave()
    proj.save()
    from vibestudio.rendering.builder import clip_timeline_duration as _ctd
    new_dur = _ctd(clip)
    ok(f"{clip['id']}: speed {old:g}x -> {args.factor:g}x "
       f"(timeline duration {new_dur:.2f}s)")
    return 0


def cmd_reverse(args) -> int:
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    clip["reversed"] = not clip.get("reversed", False)
    proj.autosave()
    proj.save()
    state = "reversed" if clip["reversed"] else "forward"
    ok(f"{clip['id']} will play {state} on next render.")
    return 0


# ---------------------------------------------------------------- subtitles

def cmd_subtitles_generate(args) -> int:
    proj = find_project(args.project)
    entry = proj.media_entry_or_error(args.source)
    src = Path(entry["path"])
    out = Path(args.output) if args.output else proj.workdir() / "subtitles" / f"{src.stem}.srt"
    info = probe(src)
    if not info.has_audio:
        raise InputError(f"{src.name} has no audio to caption.")
    audio_src = src
    if entry["type"] == "video":
        from vibestudio.audio.mix import extract_audio
        audio_src = proj.workdir() / "tmp" / f"{src.stem}_audio.wav"
        audio_src.parent.mkdir(parents=True, exist_ok=True)
        extract_audio(src, audio_src, format="wav", force=True)

    language = None if (args.language or "").lower() in ("", "auto") else args.language
    if args.transcript:
        from vibestudio.video.subtitles import generate_from_transcript
        cues = generate_from_transcript(audio_src, args.transcript, out)
        method = "transcript alignment (silence detection)"
    else:
        from vibestudio.video.subtitles import generate_with_whisper
        cues = generate_with_whisper(audio_src, out, model_size=args.whisper_model,
                                     language=language)
        method = f"faster-whisper local ({args.whisper_model})"
    proj.data.setdefault("subtitles", {"cues": [], "style": {}, "burn_in": False})
    proj.data["subtitles"]["cues"] = cues
    proj.data["subtitles"]["source_srt"] = str(out)
    if args.burn_in:
        proj.data["subtitles"]["burn_in"] = True
    proj.autosave()
    proj.save()
    ok(f"Generated {len(cues)} cues via {method} -> {out}")
    if args.burn_in:
        ok("Captions marked burn_in=true; they will be rendered into exports.")
    return 0


def cmd_subtitles_import(args) -> int:
    from vibestudio.video.subtitles import load_cues, validate_cues
    proj = find_project(args.project)
    cues = load_cues(args.file)
    validate_cues(cues)
    proj.data.setdefault("subtitles", {"cues": [], "style": {}, "burn_in": False})
    proj.data["subtitles"]["cues"] = cues
    proj.data["subtitles"]["source_srt"] = str(Path(args.file).resolve())
    if args.burn_in:
        proj.data["subtitles"]["burn_in"] = True
    proj.autosave()
    proj.save()
    ok(f"Imported {len(cues)} cues from {args.file}.")
    return 0


def cmd_subtitles_style(args) -> int:
    proj = find_project(args.project)
    style = proj.data.setdefault("subtitles", {}).setdefault("style", {})
    for k in ("font", "color", "outline_color"):
        v = getattr(args, k.replace("-", "_"))
        if v:
            style[k] = v
    if args.font_size:
        style["font_size"] = args.font_size
    if args.align:
        style["align"] = args.align
    if args.margin_v is not None:
        style["margin_v"] = args.margin_v
    proj.save()
    ok(f"Subtitle style: {json.dumps(style)}")
    return 0


def cmd_subtitles_clear(args) -> int:
    proj = find_project(args.project)
    proj.data["subtitles"] = {"cues": [], "style": {}, "burn_in": False}
    proj.save()
    ok("Subtitles cleared.")
    return 0


# ---------------------------------------------------------------- scenes/proxy

def cmd_scenes(args) -> int:
    from vibestudio.video.scenes import detect_scenes
    proj = find_project(args.project)
    entry = proj.media_entry_or_error(args.target)
    scenes = detect_scenes(entry["path"], threshold=args.threshold)
    if args.json:
        output_json(scenes)
        return 0
    rows = [{"start": f"{s['start']:.2f}", "end": f"{s['end']:.2f}",
             "duration": f"{s['end'] - s['start']:.2f}"} for s in scenes]
    print_table(rows, ["start", "end", "duration"], title="Detected scenes")
    return 0


def cmd_track_motion(args) -> int:
    from vibestudio.video.tracking import (parse_region, track_region,
                                           save_track, points_to_overlay_expr)
    from vibestudio.core.utils import safe_output_path
    proj = find_project(args.project)
    entry = proj.media_entry_or_error(args.target)
    region = parse_region(args.region)
    ok(f"Tracking region {region} in {Path(entry['path']).name} "
       f"(template matching)...")
    track = track_region(entry["path"], region, start=args.start, end=args.end)
    lost = track["lost_frames"]
    exprs = points_to_overlay_expr(track["points"])
    ok(f"Tracked {track['total_frames']} frames "
       f"({track['lost_frames']} below confidence, held last position).")
    out = (Path(args.output) if args.output
           else proj.workdir() / "tracks" / f"{entry['id']}_track.json")
    saved = save_track(track, out, force=True)
    ok(f"Track saved: {saved}")
    ok(f"Attach to an overlay clip: add the overlay to V2, then set its "
       f"'motion_track' object in project.json to "
       f'{{"file": "{saved}", "media": "{entry["id"]}}}')
    return 0


def cmd_proxy(args) -> int:
    from vibestudio.video.proxy import generate_proxy
    proj = find_project(args.project)
    entry = proj.media_entry_or_error(args.target)
    out = Path(args.output) if args.output else \
        proj.workdir() / "proxies" / f"{Path(entry['path']).stem}.proxy.mp4"
    r = generate_proxy(entry["path"], out, force=True)
    ok(f"Proxy: {r['proxy']} ({r['resolution'][0]}x{r['resolution'][1]})")
    ok("Enable proxy usage: vibe project set settings.use_proxies true")
    return 0


# ---------------------------------------------------------------- audio cmds

def cmd_audio_normalize(args) -> int:
    from vibestudio.audio.mix import analyze_loudness, normalize
    proj = find_project(args.project)
    if args.analyze_only:
        target = args.file
        if not target:
            raise UsageError("--file is required with --analyze-only")
        entry = proj.media_entry_or_error(target)
        r = analyze_loudness(entry["path"])
        if args.json:
            output_json(r)
        else:
            ok(f"{Path(r['file']).name}: {r['integrated_lufs']} LUFS, "
               f"peak {r['true_peak_dbtp']} dBTP, LRA {r['lra_lu']} LU")
        return 0
    if args.file:
        entry = proj.media_entry_or_error(args.file)
        src = Path(entry["path"])
        out = Path(args.output) if args.output else src.with_suffix(".normalized.wav")
        r = normalize(src, out, target_i=args.target, force=True)
        ok(f"Normalized -> {r['output']} (target {r['target_lufs']} LUFS)")
    else:
        # normalize the project mix at export time
        exp = proj.data.setdefault("export", {})
        exp["normalize_audio"] = True
        exp["loudness_target"] = args.target
        proj.save()
        ok(f"Export-time loudness normalization enabled "
           f"(target {args.target} LUFS).")
    return 0


def cmd_audio_extract(args) -> int:
    from vibestudio.audio.mix import extract_audio
    proj = find_project(args.project)
    entry = proj.media_entry_or_error(args.target)
    out = extract_audio(entry["path"], args.output, format=args.format,
                        force=args.force)
    ok(f"Audio extracted -> {out}")
    return 0


def cmd_audio_fade(args) -> int:
    from vibestudio.audio.mix import audio_fade
    if args.fade_in <= 0 and args.fade_out <= 0:
        raise UsageError("Give --fade-in and/or --fade-out (> 0).")
    out = audio_fade(args.file, args.output, fade_in=args.fade_in,
                     fade_out=args.fade_out, force=args.force)
    ok(f"Faded audio -> {out}")
    return 0


def cmd_audio_volume(args) -> int:
    if not 0 <= args.volume <= 4:
        raise UsageError("--volume must be within [0, 4]")
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    clip["volume"] = args.volume
    if args.fade_in is not None:
        if args.fade_in < 0:
            raise UsageError("--fade-in must be >= 0")
        clip["fade_in"] = args.fade_in
    if args.fade_out is not None:
        if args.fade_out < 0:
            raise UsageError("--fade-out must be >= 0")
        clip["fade_out"] = args.fade_out
    proj.autosave()
    proj.save()
    fi = clip.get("fade_in", 0)
    fo = clip.get("fade_out", 0)
    ok(f"{clip['id']}: volume {args.volume:g} (fades {fi:.2f}s in / {fo:.2f}s out)")
    return 0
