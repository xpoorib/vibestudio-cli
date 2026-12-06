"""`vibe timeline` commands: multi-track timeline editing."""

from __future__ import annotations

import argparse
from pathlib import Path

from vibestudio.core.errors import UsageError, ProjectError, InputError
from vibestudio.core.media import probe
from vibestudio.core.utils import parse_time
from vibestudio.rendering.builder import clip_timeline_duration, clip_timeline_end
from vibestudio.cli.helpers import find_project, output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("timeline", help="timeline editing (clips, tracks, cuts)")
    tsub = p.add_subparsers(dest="tl_cmd", required=True)

    ps = tsub.add_parser("add", help="add a clip to a track")
    ps.add_argument("media", help="imported media id or file name")
    ps.add_argument("--track", "-t", default="V1", help="track name (created if missing)")
    ps.add_argument("--start", "-s", default="0", help="timeline start (sec or mm:ss)")
    ps.add_argument("--in", "-i", dest="in_pt", default="0",
                    help="source in-point (sec or mm:ss)")
    ps.add_argument("--end", "-e", dest="end_pt", default=None,
                    help="source out-point (default: media end)")
    ps.add_argument("--duration", "-d", type=float, default=None,
                    help="timeline duration in seconds (images/silence)")
    ps.add_argument("--speed", type=float, default=1.0, help="playback speed (0.25-4)")
    ps.add_argument("--reverse", action="store_true", help="play reversed")
    ps.add_argument("--volume", type=float, default=1.0,
                    help="clip audio volume (0-4)")
    ps.add_argument("--fade-in", type=float, default=0.0, help="audio fade-in sec")
    ps.add_argument("--fade-out", type=float, default=0.0, help="audio fade-out sec")
    ps.add_argument("--opacity", type=float, default=1.0,
                    help="overlay opacity 0-1 (non-base tracks)")
    ps.add_argument("--scale", type=float, default=1.0,
                    help="overlay scale (non-base tracks)")
    ps.add_argument("--position", default=None,
                    help="overlay position: center|top|bottom-left|x,y|x%%,y%%")
    ps.add_argument("--fit", choices=["contain", "cover"], default="contain",
                    help="frame fit inside canvas")
    ps.add_argument("--label", default=None, help="human label for the clip")
    ps.set_defaults(func=cmd_add)

    ps = tsub.add_parser("cut", help="split a track at a time point (blade)")
    ps.add_argument("--track", "-t", required=True)
    ps.add_argument("--time", "-T", required=True, help="cut time (sec or mm:ss)")
    ps.set_defaults(func=cmd_cut)

    ps = tsub.add_parser("trim", help="change a clip's source in/out points")
    ps.add_argument("clip", help="clip id (see `vibe timeline list`)")
    ps.add_argument("--start", type=float, default=None,
                    help="new source in-point (seconds)")
    ps.add_argument("--end", type=float, default=None,
                    help="new source out-point (seconds)")
    ps.add_argument("--shift", type=float, default=None,
                    help="move clip on the timeline by N seconds")
    ps.set_defaults(func=cmd_trim)

    ps = tsub.add_parser("remove", help="remove a clip")
    ps.add_argument("clip", help="clip id")
    ps.set_defaults(func=cmd_remove)

    ps = tsub.add_parser("move", help="move a clip to another time/track")
    ps.add_argument("clip", help="clip id")
    ps.add_argument("--track", default=None, help="target track")
    ps.add_argument("--start", type=float, default=None, help="new start time")
    ps.set_defaults(func=cmd_move)

    ps = tsub.add_parser("list", help="list tracks and clips")
    ps.add_argument("--track", default=None, help="filter by track name")
    ps.set_defaults(func=cmd_list)

    ps = tsub.add_parser("track", help="track operations")
    trsub = ps.add_subparsers(dest="track_cmd", required=True)
    pt = trsub.add_parser("add", help="create a track")
    pt.add_argument("name", help="track name (V2, A2, G1...)")
    pt.add_argument("--kind", choices=["video", "audio", "graphics"],
                   default=None, help="explicit kind (default: from name prefix)")
    pt.add_argument("--gain", type=float, default=1.0, help="audio track gain")
    pt.add_argument("--opacity", type=float, default=1.0, help="track opacity")
    pt.add_argument("--blend", default=None,
                    help="blend mode for full-canvas tracks (screen, multiply...)")
    pt.set_defaults(func=cmd_track_add)

    pt = trsub.add_parser("list", help="list tracks")
    pt.set_defaults(func=cmd_track_list)

    ps = tsub.add_parser("retime", help="change a clip's playback speed")
    ps.add_argument("clip", help="clip id")
    ps.add_argument("--speed", type=float, required=True, help="new speed (0.25-4)")
    ps.set_defaults(func=cmd_retime)


def _resolve_media(proj, name: str) -> dict:
    return proj.media_entry_or_error(name)


def _validate_track_for_media(proj, track_name: str, mtype: str) -> tuple[str, dict]:
    found = proj.track_of_kind(track_name)
    if found is None:
        kind = None
        first = track_name[:1].upper()
        kind = {"V": "video", "A": "audio", "G": "graphics"}.get(first, "video")
        t = proj.ensure_track(track_name, kind)
        kind = proj.track_of_kind(track_name)[0]
    else:
        kind, t = found
    if mtype == "audio" and kind == "video":
        raise UsageError(
            f"{track_name} is a video track; audio-only media belongs on an "
            f"audio track (A1).",
            hint="vibe timeline add <media> --track A1")
    if mtype != "audio" and kind == "audio":
        raise UsageError("Audio tracks only accept audio/video (audio) media.")
    return kind, t


def cmd_add(args) -> int:
    if args.speed <= 0 or args.speed > 4:
        raise UsageError("--speed must be within (0, 4]")
    proj = find_project(args.project)
    entry = _resolve_media(proj, args.media)
    if not Path(entry["path"]).is_file():
        raise InputError(f"Media file disappeared: {entry['path']}")
    kind, track = _validate_track_for_media(proj, args.track, entry["type"])
    start = parse_time(args.start, "--start")
    in_pt = parse_time(args.in_pt, "--in")
    info = probe(entry["path"])

    if entry["type"] == "comp":
        src_dur = float(entry.get("duration") or (args.duration or 3.0))
        out_pt = in_pt + src_dur
    elif entry["type"] == "image":
        if args.duration is None:
            raise UsageError("--duration is required for images",
                             hint="e.g. --duration 3 for a 3-second still")
        out_pt = in_pt + args.duration
    else:
        src_end = info.duration
        out_pt = parse_time(args.end_pt, "--end") if args.end_pt else src_end
        if out_pt > src_end + 1e-3:
            raise UsageError(
                f"--end {out_pt:.2f}s exceeds media duration {src_end:.2f}s")
        if out_pt <= in_pt:
            raise UsageError("--end must be greater than --in")

    speed = args.speed
    tl_dur = (out_pt - in_pt) / speed
    if args.duration is not None and entry["type"] != "image":
        tl_dur = args.duration

    # overlap validation against existing clips on this track
    for c in track["clips"]:
        c_end = clip_timeline_end(c)
        if start < c_end - 1e-4 and start + tl_dur > float(c["start"]) + 1e-4:
            raise ProjectError(
                f"New clip overlaps {c['id']} on track {track['name']} "
                f"(existing clip runs {c['start']:.2f}-{c_end:.2f}s).",
                hint="Choose another --start, another track, or cut first.")

    clip = {
        "id": proj.next_clip_id(),
        "media": entry["id"],
        "track": track["name"],
        "start": round(start, 4),
        "in": round(in_pt, 4),
        "out": round(out_pt, 4),
        "speed": speed,
        "volume": args.volume,
        "opacity": args.opacity,
        "scale": args.scale,
        "fit": args.fit,
    }
    if args.reverse:
        clip["reversed"] = True
    if args.fade_in:
        clip["fade_in"] = args.fade_in
    if args.fade_out:
        clip["fade_out"] = args.fade_out
    if args.position:
        clip["position"] = args.position
    if args.label:
        clip["label"] = args.label
    track["clips"].append(clip)
    track["clips"].sort(key=lambda c: float(c["start"]))
    proj.autosave()
    proj.save()
    ok(f"Added {clip['id']}: {entry['id']} -> {track['name']} "
       f"@ {start:.2f}s (source {in_pt:.2f}-{out_pt:.2f}s, "
       f"timeline {tl_dur:.2f}s)")
    return 0


def cmd_cut(args) -> int:
    proj = find_project(args.project)
    found = proj.track_of_kind(args.track)
    if not found:
        raise UsageError(f"Unknown track {args.track!r}. "
                         "See `vibe timeline track list`.")
    kind, track = found
    t = parse_time(args.time, "--time")
    new_clips = []
    cut_count = 0
    for clip in track["clips"]:
        dur = clip_timeline_duration(clip)
        c_start = float(clip["start"])
        c_end = c_start + dur
        if t <= c_start + 0.02 or t >= c_end - 0.02:
            new_clips.append(clip)
            continue
        speed = float(clip.get("speed", 1.0))
        offset_src = (t - c_start) * speed
        src_mid = float(clip["in"]) + offset_src
        a = dict(clip)
        b = dict(clip)
        a["out"] = round(src_mid, 4)
        b["id"] = proj.next_clip_id()
        b["in"] = round(src_mid, 4)
        b["start"] = round(t, 4)
        if a.get("fade_out"):
            b["fade_out"] = a.pop("fade_out")
        if a.get("fade_in"):
            b["fade_in"] = 0.0
        new_clips += [a, b]
        cut_count += 1
    if cut_count == 0:
        raise ProjectError(
            f"No clip crosses {t:.2f}s on track {args.track}.",
            hint="Check `vibe timeline list` for clip boundaries.")
    track["clips"] = new_clips
    proj.autosave()
    proj.save()
    ok(f"Cut {args.track} at {t:.2f}s: {cut_count} clip(s) split.")
    return 0


def cmd_trim(args) -> int:
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    entry = proj.media_entry_or_error(clip["media"])
    info = probe(entry["path"])
    src_end = info.duration or 1e9
    changed = False
    new_in = args.start if args.start is not None else float(clip["in"])
    new_out = args.end if args.end is not None else float(clip["out"])
    if args.start is not None:
        if new_in < 0:
            raise UsageError("--start must be >= 0")
        changed = True
    if args.end is not None:
        if new_out > src_end + 1e-3:
            raise UsageError(f"--end {new_out:.2f} exceeds media duration "
                             f"{src_end:.2f}s")
        changed = True
    if new_out <= new_in:
        raise UsageError(f"trim produces empty clip ({new_in:.2f} .. {new_out:.2f})")
    if changed:
        clip["in"] = round(new_in, 4)
        clip["out"] = round(new_out, 4)
    if args.shift is not None:
        clip["start"] = round(max(0.0, float(clip["start"]) + args.shift), 4)
        changed = True
    if not changed:
        raise UsageError("Nothing to change: pass --start, --end or --shift.")
    proj.autosave()
    proj.save()
    ok(f"Trimmed {clip['id']}: source {clip['in']:.2f}-{clip['out']:.2f}s, "
       f"timeline start {clip['start']:.2f}s")
    return 0


def cmd_remove(args) -> int:
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    for kind in ("video", "audio", "graphics"):
        for t in proj.data["tracks"][kind]:
            if clip in t["clips"]:
                t["clips"].remove(clip)
    proj.data["transitions"] = [
        tr for tr in proj.data.get("transitions", [])
        if tr["clip_a"] != clip["id"] and tr["clip_b"] != clip["id"]]
    proj.save()
    ok(f"Removed {clip['id']} (and any transitions touching it).")
    return 0


def cmd_move(args) -> int:
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    dur = clip_timeline_duration(clip)

    new_track_name = args.track or clip["track"]
    kind_found = proj.track_of_kind(new_track_name)
    if kind_found is None:
        proj.ensure_track(new_track_name)
        kind_found = proj.track_of_kind(new_track_name)
    kind, target = kind_found

    entry = proj.media_entry_or_error(clip["media"])
    _validate_track_for_media(proj, new_track_name, entry["type"])

    new_start = args.start if args.start is not None else float(clip["start"])
    if new_start < 0:
        raise UsageError("--start must be >= 0")
    for c in target["clips"]:
        if c is clip:
            continue
        c_end = clip_timeline_end(c)
        if new_start < c_end - 1e-4 and new_start + dur > float(c["start"]) + 1e-4:
            raise ProjectError(
                f"Move would overlap {c['id']} on {target['name']} "
                f"({c['start']:.2f}-{c_end:.2f}s).")

    if target["name"] != clip["track"]:
        old_kind = {"V": "video", "A": "audio", "G": "graphics"}.get(
            clip["track"][:1].upper(), "video")
        for t2 in proj.data["tracks"][old_kind]:
            if clip in t2["clips"]:
                t2["clips"].remove(clip)
        clip["track"] = target["name"]
        target["clips"].append(clip)
    clip["start"] = round(new_start, 4)
    for kind in ("video", "audio", "graphics"):
        for t in proj.data["tracks"][kind]:
            t["clips"].sort(key=lambda c: float(c["start"]))
    proj.autosave()
    proj.save()
    ok(f"Moved {clip['id']} -> {clip['track']} @ {clip['start']:.2f}s")
    return 0


def cmd_retime(args) -> int:
    if args.speed <= 0 or args.speed > 4:
        raise UsageError("--speed must be within (0, 4]")
    proj = find_project(args.project)
    clip = proj.get_clip(args.clip)
    old = float(clip.get("speed", 1.0))
    clip["speed"] = args.speed
    # keep the same timeline start; duration changes automatically
    proj.autosave()
    proj.save()
    new_dur = clip_timeline_duration(clip)
    ok(f"Retime {clip['id']}: {old:g}x -> {args.speed:g}x "
       f"(timeline duration now {new_dur:.2f}s)")
    return 0


def cmd_list(args) -> int:
    proj = find_project(args.project)
    rows = []
    for c in proj.all_clips():
        if args.track and c.get("track", "").lower() != args.track.lower():
            continue
        dur = clip_timeline_duration(c)
        rows.append({
            "id": c["id"], "track": c.get("track", ""), "media": c["media"],
            "start": f"{c['start']:.2f}", "end": f"{c['start'] + dur:.2f}",
            "src_in": f"{c['in']:.2f}", "src_out": f"{c['out']:.2f}",
            "speed": f"{c.get('speed', 1.0):g}x",
            "rev": "yes" if c.get("reversed") else "",
        })
    if args.json:
        output_json(rows)
        return 0
    print_table(rows, ["id", "track", "media", "start", "end", "src_in",
                       "src_out", "speed", "rev"], title="Timeline clips")
    return 0


def cmd_track_add(args) -> int:
    proj = find_project(args.project)
    if proj.track(args.name):
        raise ProjectError(f"Track {args.name!r} already exists.")
    t = proj.ensure_track(args.name, args.kind)
    if args.gain != 1.0:
        t["gain"] = args.gain
    if args.opacity != 1.0:
        t["opacity"] = args.opacity
    if args.blend:
        t["blend"] = args.blend
    proj.autosave()
    proj.save()
    kind = proj.track_of_kind(args.name)[0]
    ok(f"Created {kind} track {t['name']}")
    return 0


def cmd_track_list(args) -> int:
    proj = find_project(args.project)
    rows = []
    for kind in ("video", "audio", "graphics"):
        for t in proj.data["tracks"][kind]:
            rows.append({
                "track": t["name"], "kind": kind,
                "clips": len(t["clips"]),
                "gain": t.get("gain", 1.0),
                "opacity": t.get("opacity", 1.0),
                "blend": t.get("blend", "-"),
            })
    if args.json:
        output_json(rows)
        return 0
    print_table(rows, ["track", "kind", "clips", "gain", "opacity", "blend"],
                title="Tracks")
    return 0
