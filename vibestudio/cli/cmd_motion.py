"""`vibe motion` commands: compositions, text animation, effects, presets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from vibestudio.core.errors import UsageError, InputError, ProjectError
from vibestudio.motion.comp import Comp
from vibestudio.motion.renderer import render_comp_to_file, BLEND_MODES
from vibestudio.motion.effects import apply_effect
from vibestudio.motion.keyframes import EASINGS
from vibestudio.cli.helpers import find_project, output_json, ok


def register(sub) -> None:
    p = sub.add_parser("motion", help="motion graphics (VibeMotion)")
    msub = p.add_subparsers(dest="motion_cmd", required=True)

    ps = msub.add_parser("comp", help="composition operations")
    csub = ps.add_subparsers(dest="comp_cmd", required=True)

    pc = csub.add_parser("create", help="create an empty composition JSON")
    pc.add_argument("output", help="composition .json path")
    pc.add_argument("--resolution", default="1080x1920")
    pc.add_argument("--fps", type=float, default=30.0)
    pc.add_argument("--duration", type=float, required=True)
    pc.add_argument("--background", default="#000000")
    pc.add_argument("--background-image", default=None)
    pc.add_argument("--force", action="store_true", help="overwrite existing file")
    pc.set_defaults(func=cmd_comp_create)

    pc = csub.add_parser("add-layer", help="add a layer to a composition")
    pc.add_argument("comp", help="composition .json path")
    pc.add_argument("--type", choices=["text", "shape", "image", "video",
                                       "particles", "gradient", "adjustment"],
                    required=True)
    pc.add_argument("--name", default=None)
    pc.add_argument("--start", type=float, default=0.0)
    pc.add_argument("--duration", type=float, default=None)
    pc.add_argument("--spec", required=True,
                    help="layer spec as JSON string, e.g. "
                         '\'{"text": {"text": "HI", "font_size": 64}}\'')
    pc.set_defaults(func=cmd_comp_add_layer)

    pc = csub.add_parser("info", help="inspect a composition")
    pc.add_argument("comp")
    pc.set_defaults(func=cmd_comp_info)

    ps = msub.add_parser("text", help="text layer presets")
    tsub = ps.add_subparsers(dest="text_cmd", required=True)

    pt = tsub.add_parser("create", help="animated text composition")
    pt.add_argument("output", help="composition .json to write")
    pt.add_argument("--text", required=True)
    pt.add_argument("--animation", default="kinetic",
                    help="kinetic|pop|fade_in|slide_up|typewriter|bounce|spin")
    pt.add_argument("--resolution", default="1080x1920")
    pt.add_argument("--fps", type=float, default=30.0)
    pt.add_argument("--duration", type=float, default=3.0)
    pt.add_argument("--font-size", type=int, default=None)
    pt.add_argument("--color", default="#FFFFFF")
    pt.add_argument("--background", default="#0A0E1A")
    pt.add_argument("--glow", type=float, default=None,
                    help="glow intensity 0..1")
    pt.add_argument("--force", action="store_true", help="overwrite existing file")
    pt.set_defaults(func=cmd_text_create)

    ps = msub.add_parser("preset", help="built-in motion preset compositions")
    psub = ps.add_subparsers(dest="preset_cmd", required=True)

    pp = psub.add_parser("lower-third", help="animated lower third")
    pp.add_argument("output")
    pp.add_argument("--text", required=True)
    pp.add_argument("--sub", default="")
    pp.add_argument("--resolution", default="1080x1920")
    pp.add_argument("--fps", type=float, default=30.0)
    pp.add_argument("--duration", type=float, default=4.0)
    pp.add_argument("--accent", default="#22D3EE")
    pp.add_argument("--force", action="store_true", help="overwrite existing file")
    pp.set_defaults(func=cmd_preset_lower_third)

    pp = psub.add_parser("intro", help="intro sequence")
    pp.add_argument("output")
    pp.add_argument("--title", required=True)
    pp.add_argument("--subtitle", default="")
    pp.add_argument("--logo", default=None, help="logo image path")
    pp.add_argument("--style", default="dark_tech",
                    choices=["dark_tech", "neon_cyberpunk", "minimal_tech"])
    pp.add_argument("--resolution", default="1080x1920")
    pp.add_argument("--fps", type=float, default=30.0)
    pp.add_argument("--duration", type=float, default=3.5)
    pp.add_argument("--force", action="store_true", help="overwrite existing file")
    pp.set_defaults(func=cmd_preset_intro)

    pp = psub.add_parser("outro", help="outro sequence")
    pp.add_argument("output")
    pp.add_argument("--text", required=True)
    pp.add_argument("--logo", default=None)
    pp.add_argument("--resolution", default="1080x1920")
    pp.add_argument("--fps", type=float, default=30.0)
    pp.add_argument("--duration", type=float, default=3.0)
    pp.add_argument("--accent", default="#22D3EE")
    pp.add_argument("--force", action="store_true", help="overwrite existing file")
    pp.set_defaults(func=cmd_preset_outro)

    pp = psub.add_parser("logo-reveal", help="logo reveal animation")
    pp.add_argument("output")
    pp.add_argument("--image", required=True, help="logo image path")
    pp.add_argument("--resolution", default="1080x1920")
    pp.add_argument("--fps", type=float, default=30.0)
    pp.add_argument("--duration", type=float, default=3.0)
    pp.add_argument("--force", action="store_true", help="overwrite existing file")
    pp.set_defaults(func=cmd_preset_logo_reveal)

    ps = msub.add_parser("effect", help="attach an effect to a layer "
                                        "(also: `vibe motion effect add ...`)")
    ps.add_argument("action", nargs="?", default=None,
                    help=argparse.SUPPRESS)  # accepts literal 'add'
    ps.add_argument("comp", help="composition .json path")
    ps.add_argument("--layer", required=True, help="layer name")
    ps.add_argument("--type", required=True,
                    choices=["glow", "blur", "shadow", "wave", "vignette",
                             "scanlines", "pixelate", "outline"])
    ps.add_argument("--intensity", type=float, default=None,
                    help="glow/vignette intensity 0..1")
    ps.add_argument("--radius", type=float, default=None, help="blur/glow radius")
    ps.add_argument("--params", default=None,
                    help="raw params JSON (overrides flags)")
    ps.add_argument("--remove", action="store_true")
    ps.set_defaults(func=cmd_effect_add)

    ps = msub.add_parser("keyframe", help="add keyframes to a layer property")
    ps.add_argument("comp")
    ps.add_argument("--layer", required=True)
    ps.add_argument("--property", required=True,
                    choices=["position", "scale", "rotation", "opacity"])
    ps.add_argument("keys", nargs="+",
                    help='keyframes as time=value[:ease], e.g. 0=0.0 1.5=1.0:out')
    ps.set_defaults(func=cmd_keyframe)

    ps = msub.add_parser("add-to-timeline", help="register a rendered comp as project media")
    ps.add_argument("comp")
    ps.add_argument("--render", nargs="?", const="auto", default=None,
                    metavar="MP4",
                    help="render the comp to an mp4 first (default output: "
                         "<comp stem>.mp4 next to the composition)")
    ps.add_argument("--start", type=float, default=0.0)
    ps.add_argument("--track", default="G1")
    ps.add_argument("--scale", type=float, default=1.0)
    ps.add_argument("--position", default=None)
    ps.add_argument("--duration", type=float, default=None)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_add_to_timeline)

    ps = msub.add_parser("render", help="render a composition to mp4")
    ps.add_argument("comp")
    ps.add_argument("--output", "-o", required=True)
    ps.add_argument("--force", action="store_true")
    ps.set_defaults(func=cmd_render)


# ---------------------------------------------------------------- comps

def cmd_comp_create(args) -> int:
    from vibestudio.core.utils import parse_resolution
    res = parse_resolution(args.resolution)
    out = Path(args.output)
    if out.exists() and not args.force:
        raise UsageError(f"File exists: {out} (use --force)")
    comp = Comp.create(res, args.fps, args.duration, name=out.stem,
                       background=args.background,
                       motion_blur=0)
    if args.background_image:
        if not Path(args.background_image).is_file():
            raise InputError(f"Background image not found: {args.background_image}")
        comp.data["comp"]["background_image"] = str(Path(args.background_image).resolve())
    comp.data["comp"]["layers"] = []
    comp.save(out)
    ok(f"Composition created: {out} ({res[0]}x{res[1]}@{args.fps:g}, "
       f"{args.duration}s)")
    return 0


def cmd_comp_add_layer(args) -> int:
    try:
        spec = json.loads(args.spec)
    except json.JSONDecodeError as e:
        raise UsageError(f"--spec is not valid JSON: {e}")
    if not isinstance(spec, dict):
        raise UsageError("--spec must be a JSON object")
    comp = Comp.load(args.comp)
    layer = dict(spec)
    layer["type"] = args.type
    layer["start"] = args.start
    if args.duration is not None:
        layer["duration"] = args.duration
    if args.name:
        layer["name"] = args.name
    else:
        layer["name"] = f"{args.type}_{len(comp.layers) + 1}"
    comp.data["comp"]["layers"].append(layer)
    comp.validate()
    comp.save()
    ok(f"Layer '{layer['name']}' added to {args.comp}.")
    return 0


def cmd_comp_info(args) -> int:
    comp = Comp.load(args.comp)
    c = comp.data["comp"]
    if args.json:
        output_json(comp.data)
        return 0
    print(f"Composition: {c.get('name', '(unnamed)')}")
    print(f"  {comp.resolution[0]}x{comp.resolution[1]} @ {comp.fps:g} fps, "
          f"{comp.duration}s ({comp.total_frames} frames)")
    for l in comp.layers:
        kf = list(l.get("keyframes", {}).keys())
        fx = [f["type"] for f in l.get("effects", [])]
        print(f"  - {l.get('name', '?'):16s} {l['type']:10s} "
              f"start={l.get('start', 0):.2f}"
              + (f" dur={l['duration']:.2f}" if l.get("duration") else "")
              + (f" keyframes={','.join(kf)}" if kf else "")
              + (f" effects={','.join(fx)}" if fx else ""))
    return 0


# ---------------------------------------------------------------- text

def cmd_text_create(args) -> int:
    from vibestudio.core.utils import parse_resolution
    from vibestudio.motion.animations import build_kinetic_title
    res = parse_resolution(args.resolution)
    out = Path(args.output)
    if out.exists() and not args.force:
        raise UsageError(f"File exists: {out} (use --force)")
    if args.animation == "kinetic":
        fs = args.font_size or max(48, res[0] // 10)
        spec = build_kinetic_title(args.text, resolution=res, fps=args.fps,
                                   duration=args.duration, color=args.color,
                                   background=args.background, font_size=fs)
    else:
        fs = args.font_size or max(48, res[0] // 10)
        layers = []
        if args.background:
            layers.append({"name": "bg", "type": "gradient", "start": 0,
                           "duration": args.duration,
                           "gradient": {"kind": "radial", "from": args.background,
                                        "to": "#000000"}})
        layers.append({
            "name": "title", "type": "text", "start": 0.1,
            "duration": args.duration - 0.1,
            "text": {"text": args.text, "font_size": fs, "bold": True,
                     "color": args.color, "align": "center"},
            "position": "center",
            "animation": {"type": args.animation, "duration": 0.6},
        })
        if args.glow is not None:
            layers[-1]["effects"] = [{"type": "glow",
                                      "params": {"intensity": args.glow,
                                                 "radius": 10}}]
        spec = {"comp": {"name": "text", "resolution": list(res),
                         "fps": args.fps, "duration": args.duration,
                         "background": None, "layers": layers}}
    comp = Comp(spec)
    comp.save(out)
    ok(f"Text composition saved: {out} (animation={args.animation})")
    ok(f"Render with: vibe motion render {out} --output title.mp4 --force")
    return 0


# ---------------------------------------------------------------- presets

def cmd_preset_lower_third(args) -> int:
    from vibestudio.core.utils import parse_resolution
    from vibestudio.motion.animations import build_lower_third
    res = parse_resolution(args.resolution)
    spec = build_lower_third(args.text, sub=args.sub, resolution=res,
                             fps=args.fps, duration=args.duration,
                             accent=args.accent)
    comp = Comp(spec)
    comp.save(args.output)
    ok(f"Lower third saved: {args.output}")
    return 0


def cmd_preset_intro(args) -> int:
    from vibestudio.core.utils import parse_resolution
    from vibestudio.motion.animations import build_intro
    res = parse_resolution(args.resolution)
    if args.logo and not Path(args.logo).is_file():
        raise InputError(f"Logo not found: {args.logo}")
    spec = build_intro(args.title, subtitle=args.subtitle, logo=args.logo,
                       resolution=res, fps=args.fps, duration=args.duration,
                       style=args.style)
    comp = Comp(spec)
    comp.save(args.output)
    ok(f"Intro saved: {args.output} (style={args.style})")
    return 0


def cmd_preset_outro(args) -> int:
    from vibestudio.core.utils import parse_resolution
    from vibestudio.motion.animations import build_outro
    res = parse_resolution(args.resolution)
    spec = build_outro(args.text, logo=args.logo, resolution=res,
                       fps=args.fps, duration=args.duration, accent=args.accent)
    comp = Comp(spec)
    comp.save(args.output)
    ok(f"Outro saved: {args.output}")
    return 0


def cmd_preset_logo_reveal(args) -> int:
    from vibestudio.core.utils import parse_resolution
    from vibestudio.motion.animations import build_logo_reveal
    res = parse_resolution(args.resolution)
    if not Path(args.image).is_file():
        raise InputError(f"Image not found: {args.image}")
    spec = build_logo_reveal(str(Path(args.image).resolve()), resolution=res,
                             fps=args.fps, duration=args.duration)
    comp = Comp(spec)
    comp.save(args.output)
    ok(f"Logo reveal saved: {args.output}")
    return 0


# ---------------------------------------------------------------- effects

def cmd_effect_add(args) -> int:
    if getattr(args, "action", None) not in (None, "add"):
        raise UsageError(f"Unknown action {args.action!r} "
                         "(usage: vibe motion effect [add] <comp> ...)")
    comp = Comp.load(args.comp)
    layer = _find_layer(comp, args.layer)
    if args.remove:
        layer["effects"] = [fx for fx in layer.get("effects", [])
                            if fx["type"] != args.type]
        comp.save()
        ok(f"Removed {args.type} from layer {layer['name']}.")
        return 0
    params = {}
    if args.params:
        try:
            params = json.loads(args.params)
        except json.JSONDecodeError as e:
            raise UsageError(f"--params is not valid JSON: {e}")
    if args.intensity is not None:
        params.setdefault("intensity", args.intensity)
    if args.radius is not None:
        params.setdefault("radius", args.radius)
    # validate the effect applies without error
    from PIL import Image
    test = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
    apply_effect(test, {"type": args.type, "params": params})
    layer.setdefault("effects", [])
    layer["effects"] = [fx for fx in layer["effects"] if fx["type"] != args.type]
    layer["effects"].append({"type": args.type, "params": params})
    comp.validate()
    comp.save()
    ok(f"Effect {args.type} on layer {layer['name']} "
       f"({json.dumps(params) if params else 'defaults'}).")
    return 0


def _find_layer(comp: Comp, name: str) -> dict:
    for l in comp.layers:
        if l.get("name") == name:
            return l
    raise UsageError(f"No layer named {name!r}. "
                     f"Layers: {', '.join(l.get('name', '?') for l in comp.layers)}")


def cmd_keyframe(args) -> int:
    comp = Comp.load(args.comp)
    layer = _find_layer(comp, args.layer)
    keys = []
    for raw in args.keys:
        try:
            tv, *rest = raw.split(":", 1)
            t_str, v_str = tv.split("=", 1)
            t = float(t_str)
            ease = rest[0] if rest and rest[0] else "linear"
            if ease not in EASINGS:
                raise UsageError(f"Unknown easing {ease!r}. Available: "
                                 f"{', '.join(EASINGS)}")
        except ValueError:
            raise UsageError(
                f"Bad keyframe {raw!r}. Format time=value[:ease] "
                f"e.g. 0=0.0 1.5=1.0:out")
        if args.property == "position":
            v = [float(x) for x in v_str.split(",")]
            if len(v) != 2:
                raise UsageError("position keyframes need x,y values")
        elif args.property == "opacity":
            v = max(0.0, min(1.0, float(v_str)))
        else:
            v = float(v_str)
        keys.append({"t": t, "v": v, "ease": ease})
    if len(keys) < 2 and args.property != "opacity":
        raise UsageError("At least 2 keyframes are needed for interpolation.")
    keys.sort(key=lambda k: k["t"])
    kf = layer.setdefault("keyframes", {})
    kf[args.property] = keys
    comp.validate()
    comp.save()
    ok(f"{len(keys)} {args.property} keyframes on layer {layer['name']}.")
    return 0


# ---------------------------------------------------------------- render/add

def cmd_render(args) -> int:
    comp = Comp.load(args.comp)
    out = render_comp_to_file(comp, args.output, force=True,
                              cancel_check=None)
    from vibestudio.core.media import probe
    info = probe(out)
    ok(f"Rendered {out} ({info.duration:.2f}s, {info.width}x{info.height} "
       f"@ {info.video.fps:g} fps, {out.stat().st_size / 1e6:.1f} MB)")
    return 0


def cmd_add_to_timeline(args) -> int:
    proj = find_project(args.project)
    comp = Comp.load(args.comp)
    comp_path = Path(args.comp).resolve()
    if args.render:
        out = (comp_path.parent / f"{comp_path.stem}.mp4"
               if args.render == "auto" else Path(args.render))
        rendered = render_comp_to_file(comp, out, force=args.force)
        entry = proj.add_media(rendered)
        proj.save()
        ok(f"Rendered and imported as {entry['id']}")
        media_id = entry["id"]
        dur = comp.duration
    else:
        cpath = Path(args.comp).resolve()
        if not cpath.is_file():
            raise InputError(f"Composition not found: {cpath}")
        # register as comp media entry
        existing = [m["id"] for m in proj.data.get("media", [])
                    if m.get("path") == str(cpath)]
        if existing and not args.force:
            raise ProjectError(f"Already imported as {existing[0]}.")
        import time as _time
        entry = {"id": proj._next_media_id(), "path": str(cpath),
                 "type": "comp", "duration": comp.duration,
                 "imported_at": _time.strftime("%Y-%m-%dT%H:%M:%S")}
        proj.data["media"].append(entry)
        media_id = entry["id"]
        dur = comp.duration
        proj.save()
        ok(f"Composition registered as {media_id}")
    track = proj.ensure_track(args.track)
    start = args.start
    d = args.duration or dur
    for c in track["clips"]:
        from vibestudio.rendering.builder import clip_timeline_end
        if start < clip_timeline_end(c) - 1e-4 and start + d > float(c["start"]):
            raise ProjectError(f"Overlap with {c['id']} on {track['name']}.")
    clip = {"id": proj.next_clip_id(), "media": media_id, "track": track["name"],
            "start": start, "in": 0.0, "out": d, "scale": args.scale}
    if args.position:
        clip["position"] = args.position
    track["clips"].append(clip)
    track["clips"].sort(key=lambda c: float(c["start"]))
    proj.autosave()
    proj.save()
    ok(f"Added {clip['id']} (comp) to {track['name']} @ {start:.2f}s")
    return 0
