"""`vibe doctor`: dependency and capability diagnosis."""

from __future__ import annotations

import argparse

from vibestudio.core.ffmpeg import ffmpeg_binary, ffprobe_binary, ffmpeg_version, Capabilities
from vibestudio.core.platforms import user_bin_dir
from vibestudio.cli.helpers import output_json, print_table, ok


def register(sub) -> None:
    p = sub.add_parser("doctor", help="check dependencies and capabilities")
    p.set_defaults(func=cmd_doctor)


def cmd_doctor(args) -> int:
    import sys
    import importlib.util
    checks = []

    def add(name: str, ok_: bool, detail: str = "", required: bool = True) -> None:
        checks.append({"check": name, "ok": ok_, "detail": detail,
                       "required": required})

    v = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    add("python >= 3.10", sys.version_info >= (3, 10), v)

    try:
        ffmpeg_binary()
        add("ffmpeg", True, ffmpeg_version())
    except Exception as e:
        add("ffmpeg", False, str(e), required=True)

    fp = ffprobe_binary()
    add("ffprobe", bool(fp), fp or "not found - ffmpeg parse fallback active "
        "(install for exact metadata; see INSTALL.md)", required=False)

    for mod in ("numpy", "PIL", "cv2", "jsonschema"):
        spec = importlib.util.find_spec(mod)
        if spec:
            m = __import__(mod)
            ver = getattr(m, "__version__", "ok")
            add(f"python:{mod}", True, str(ver))
        else:
            add(f"python:{mod}", False, "missing - pip install -r requirements.txt")

    has_whisper = importlib.util.find_spec("faster_whisper") is not None
    add("python:faster_whisper (optional)", has_whisper,
        "local speech-to-text for subtitles" if has_whisper
        else "pip install 'vibestudio[whisper]' for local captions", required=False)

    has_rembg = importlib.util.find_spec("rembg") is not None
    add("python:rembg (optional)", has_rembg,
        "AI background removal" if has_rembg
        else "pip install 'vibestudio[rembg]' for AI matting", required=False)

    if fp or ffmpeg_binary():
        for filt in ("xfade", "drawtext", "subtitles", "loudnorm", "chromakey",
                     "lut3d", "zoompan"):
            add(f"filter:{filt}", Capabilities.has(filt), "available"
                if Capabilities.has(filt) else "MISSING in this ffmpeg build")

    try:
        from vibestudio.core.fonts import resolve_font
        f = resolve_font(None, False)
        add("fonts", f.is_file(), str(f))
    except Exception as e:
        add("fonts", False, str(e))

    try:
        from vibestudio.core.platforms import user_bin_dir
        d = user_bin_dir()
        add("tool cache dir", True, str(d))
    except Exception as e:
        add("tool cache dir", False, str(e))

    if args.json:
        output_json(checks)
        return 0

    print_table([{k: ("YES" if c["ok"] else "NO") if k == "ok" else c[k]
                  for k in ("check", "ok", "detail", "required")}
                 for c in checks],
                ["check", "ok", "required", "detail"], title="VibeStudio doctor")
    missing_required = [c for c in checks if c["required"] and not c["ok"]]
    if missing_required:
        print("\nREQUIRED DEPENDENCIES MISSING - fix the items marked NO above.")
        return 3
    ok("\nAll required dependencies present.")
    return 0
