"""Render pipeline stages: each stage is a JSON-serializable spec describing
exactly one ffmpeg (or motion-render) step. Specs are content-hashed for
caching and executed by the executor.

Stage kinds:
  clip_video    one media clip -> normalized video-only mp4
                (base clips: letterboxed to canvas; overlay clips: sized
                 for positioning, no padding)
  clip_audio    one media clip -> normalized pcm wav (48k stereo)
  comp_render   a VibeMotion composition JSON -> video mp4 (via motion engine)
  track_video   base-track clips + black fillers -> continuous stream
                (mixed concat/xfade chains)
  track_audio   clip wavs + silence fillers -> one wav (mixed
                concat/acrossfade chains)
  compose       black canvas + overlay of every unit at absolute times
  audio_mix     track wavs -> master mix wav
  export        compose + mix -> final user-facing file
"""

from __future__ import annotations

from pathlib import Path

# Intermediate encoding: fast, low-memory, visually near-lossless.
CRF_INTERMEDIATE = 12
PRESET_INTERMEDIATE = "veryfast"

QUALITY_SETTINGS = {
    #            crf   preset    max_min_side  max_fps
    "preview": (28, "veryfast", 540, 30),
    "medium":  (23, "fast",     None, None),
    "high":    (18, "medium",   None, None),
    "max":     (14, "medium",   None, None),
}


def _even(n: float) -> int:
    n = int(round(n))
    return n - n % 2


def atempo_chain(speed: float) -> list[str]:
    """Build an atempo filter chain covering speed range [0.25, 4]."""
    if abs(speed - 1.0) < 1e-6:
        return []
    s = float(speed)
    factors: list[float] = []
    if s > 1.0:
        while s > 2.0:
            factors.append(2.0)
            s /= 2.0
        factors.append(s)
    else:
        while s < 0.5:
            factors.append(0.5)
            s /= 0.5
        factors.append(s)
    return ["atempo=" + (f"{f:.6f}".rstrip("0").rstrip(".") if "." in f"{f:.6f}" else str(f))
            for f in factors]


def _fps_str(fps: float) -> str:
    if abs(fps - round(fps)) < 1e-6:
        return str(int(round(fps)))
    return f"{fps:.5f}"


def _chain(label_in: str, filters: list[str], label_out: str) -> str:
    return label_in + ",".join(filters) + f"[{label_out}]"


# ---------------------------------------------------------------- clip stages

def clip_video_args(spec: dict) -> list[str]:
    """One clip -> video-only mp4.

    - base=True:  contain-fit + black pad to canvas (fills the canvas).
    - base=False: contain-fit into canvas*scale, NO padding (composed at
      absolute position later). scale>1 enlarges beyond the canvas.
    """
    canvas = tuple(spec["canvas"])
    fps = float(spec["fps"])
    dur = float(spec["duration"])
    src_type = spec.get("src_type", "video")
    base = bool(spec.get("base"))
    scale = float(spec.get("scale", 1.0))
    filters: list[str] = []
    args: list[str] = []

    if src_type == "image":
        args += ["-loop", "1", "-t", f"{dur:.6f}", "-i", str(spec["src"])]
    elif src_type == "filler":
        fill = "black" if base else "black@0.0"
        args += ["-f", "lavfi", "-t", f"{dur:.6f}", "-i",
                 f"color=c={fill}:s={canvas[0]}x{canvas[1]}:r={_fps_str(fps)}"]
        args += ["-filter_complex",
                 _chain("[0:v]", [f"fps={_fps_str(fps)}", "setsar=1",
                                  "format=yuv420p"], "vout"),
                 "-map", "[vout]", "-c:v", "libx264", "-crf", str(CRF_INTERMEDIATE),
                 "-preset", PRESET_INTERMEDIATE, "-pix_fmt", "yuv420p"]
        return args
    else:
        src_dur = max(0.04, float(spec["out"]) - float(spec["in"]))
        args += ["-ss", f"{float(spec['in']):.6f}", "-t", f"{src_dur:.6f}",
                 "-i", str(spec["src"])]

    if float(spec.get("speed", 1.0)) != 1.0:
        filters.append(f"setpts=PTS/{float(spec['speed']):.6f}")
    if spec.get("reversed"):
        filters.append("reverse")

    # normalize into the canvas box
    filters.append(f"scale={canvas[0]}:{canvas[1]}:force_original_aspect_ratio=decrease")
    if abs(scale - 1.0) > 1e-6:
        filters.append(f"scale=trunc(iw*{scale:.6f}/2)*2:trunc(ih*{scale:.6f}/2)*2")
    if base:
        w, h = canvas
        filters.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black")
    filters += [f for f in spec.get("filters", []) if f]

    alpha_filters = [f for f in spec.get("alpha_filters", []) if f]
    encode_alpha = bool(spec.get("alpha_out")) and alpha_filters

    if alpha_filters and base:
        # Base clips: keyed pixels must become BLACK (there is nothing below).
        # Build a black-underlay graph instead of a single chain.
        w, h = canvas
        underlay = (f"color=c=black:s={w}x{h}:r={_fps_str(fps)}[bg];"
                    f"[0:v]" + ",".join(filters + alpha_filters) +
                    ",format=yuva420p[fg];"
                    f"[bg][fg]overlay=0:0,eof_action=pass[und];"
                    f"[und]fps={_fps_str(fps)},setsar=1,format=yuv420p,"
                    f"setpts=PTS-STARTPTS[vout]")
        args += ["-filter_complex", underlay, "-map", "[vout]",
                 "-t", f"{dur:.6f}",
                 "-c:v", "libx264", "-crf", str(CRF_INTERMEDIATE),
                 "-preset", PRESET_INTERMEDIATE, "-pix_fmt", "yuv420p",
                 "-r", _fps_str(fps)]
        return args

    if encode_alpha:
        # Overlay clips with alpha-generating effects (chroma key): keep the
        # alpha channel alive with a lossless FFV1 matroska intermediate so
        # the compose stage can overlay transparently.
        filters += alpha_filters
        filters.append("format=yuva420p")
        filters.append(f"fps={_fps_str(fps)}")
        filters.append("setsar=1")
        filters.append("setpts=PTS-STARTPTS")
        args += ["-an", "-filter_complex", _chain("[0:v]", filters, "vout"),
                 "-map", "[vout]", "-t", f"{dur:.6f}",
                 "-c:v", "ffv1", "-pix_fmt", "yuva420p", "-level", "3",
                 "-r", _fps_str(fps)]
        return args

    filters.append(f"fps={_fps_str(fps)}")
    filters.append("setsar=1")
    filters.append("format=yuv420p")
    filters.append("setpts=PTS-STARTPTS")

    args += ["-an", "-filter_complex", _chain("[0:v]", filters, "vout"),
             "-map", "[vout]", "-t", f"{dur:.6f}",
             "-c:v", "libx264", "-crf", str(CRF_INTERMEDIATE),
             "-preset", PRESET_INTERMEDIATE, "-pix_fmt", "yuv420p",
             "-r", _fps_str(fps)]
    return args


def clip_audio_args(spec: dict) -> list[str]:
    """One clip's audio -> pcm wav (48k stereo)."""
    dur = float(spec["duration"])
    if spec.get("src_type") == "silence":
        return ["-f", "lavfi", "-t", f"{dur:.6f}",
                "-i", "anullsrc=r=48000:cl=stereo",
                "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000",
                "-t", f"{dur:.6f}"]

    src_dur = max(0.04, float(spec["out"]) - float(spec["in"]))
    args = ["-ss", f"{float(spec['in']):.6f}", "-t", f"{src_dur:.6f}",
            "-i", str(spec["src"])]
    filters: list[str] = []
    filters += atempo_chain(float(spec.get("speed", 1.0)))
    if spec.get("reversed"):
        filters.append("areverse")
    volume = float(spec.get("volume", 1.0))
    if volume != 1.0:
        filters.append(f"volume={volume:.6f}")
    if float(spec.get("fade_in", 0)) > 0:
        filters.append(f"afade=t=in:st=0:d={float(spec['fade_in']):.6f}")
    if float(spec.get("fade_out", 0)) > 0:
        fd = float(spec["fade_out"])
        st = max(0.0, dur - fd)
        filters.append(f"afade=t=out:st={st:.6f}:d={fd:.6f}")
    filters.append("aformat=sample_fmts=s16:sample_rates=48000:channel_layouts=stereo")

    fc = _chain("[0:a]", filters, "aout")
    args += ["-vn", "-filter_complex", fc, "-map", "[aout]",
             "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000", "-t", f"{dur:.6f}"]
    return args


# ---------------------------------------------------------------- track stages
#
# items: list of {"file": "<path or @stage:...>"} or {"filler": seconds}
# links: list of length len(items)-1: None (concat) or {"type","duration"} (xfade)

def track_video_args(spec: dict) -> list[str]:
    """Base track: sequentially combine clips and black fillers.

    items: [{file} or {filler: seconds}], durations aligned with items.
    links: len(items)-1 entries; None = concat, {"type","duration"} = xfade
           (only valid between two directly adjacent real clips).
    """
    items = spec["items"]
    links = spec.get("links") or []
    durations = spec["durations"]
    canvas = tuple(spec["canvas"])
    fps = float(spec["fps"])

    args: list[str] = []
    for it in items:
        if "filler" in it:
            args += ["-f", "lavfi", "-t", f"{float(it['filler']):.6f}", "-i",
                     f"color=c=black:s={canvas[0]}x{canvas[1]}:r={_fps_str(fps)}"]
        else:
            args += ["-i", str(it["file"])]

    parts: list[str] = []
    # normalize every input to a common timebase/framerate before chaining
    # (xfade requires matching timebases across inputs)
    labels: list[str] = []
    for i in range(len(items)):
        lbl = f"n{i}"
        parts.append(f"[{i}:v]settb=AVTB,fps={_fps_str(fps)},setsar=1[{lbl}];")
        labels.append(lbl)
    prev = labels[0]
    stream_len = float(durations[0])
    for i in range(1, len(items)):
        outl = f"c{i}"
        link = links[i - 1] if i - 1 < len(links) else None
        if link is not None and "filler" not in items[i] and "filler" not in items[i - 1]:
            offset = max(0.0, stream_len - float(link["duration"]))
            # xfade needs identical timebases on both inputs; concat resets
            # them, so re-normalize both sides right before the xfade
            a_lbl, b_lbl = f"xa{i}", f"xb{i}"
            parts.append(f"[{prev}]settb=AVTB[{a_lbl}];")
            parts.append(f"[{labels[i]}]settb=AVTB[{b_lbl}];")
            parts.append(f"[{a_lbl}][{b_lbl}]xfade=transition={link['type']}:"
                         f"duration={float(link['duration']):.6f}:offset={offset:.6f}[{outl}];")
            stream_len = stream_len + float(durations[i]) - float(link["duration"])
        else:
            parts.append(f"[{prev}][{labels[i]}]concat=n=2:v=1:a=0[{outl}];")
            stream_len += float(durations[i])
        prev = outl

    if len(items) == 1:
        fc = "".join(parts) + f"[{prev}]null[tv]"
    else:
        parts.append(f"[{prev}]null[tv]")
        fc = "".join(parts)
    if spec.get("alpha_out"):
        # preserve alpha through the chain (FFV1 lossless, matroska)
        fc = fc.replace("null[tv]", "format=yuva420p[tv]")
        args += ["-filter_complex", fc, "-map", "[tv]",
                 "-c:v", "ffv1", "-pix_fmt", "yuva420p", "-level", "3",
                 "-r", _fps_str(fps)]
    else:
        fc = fc.replace("null[tv]", "format=yuv420p[tv]")
        args += ["-filter_complex", fc, "-map", "[tv]",
                 "-c:v", "libx264", "-crf", str(CRF_INTERMEDIATE),
                 "-preset", PRESET_INTERMEDIATE, "-pix_fmt", "yuv420p",
                 "-r", _fps_str(fps)]
    return args


def track_audio_args(spec: dict) -> list[str]:
    """Audio track stream: sequentially combine clip wavs and silence fillers."""
    items = spec["items"]
    links = spec.get("links") or []
    durations = spec["durations"]
    gain = float(spec.get("gain", 1.0))

    args: list[str] = []
    for it in items:
        if "filler" in it:
            args += ["-f", "lavfi", "-t", f"{float(it['filler']):.6f}", "-i",
                     "anullsrc=r=48000:cl=stereo"]
        else:
            args += ["-i", str(it["file"])]

    parts: list[str] = []
    prev = "0:a"
    for i in range(1, len(items)):
        outl = f"c{i}"
        link = links[i - 1] if i - 1 < len(links) else None
        if link is not None and "filler" not in items[i] and "filler" not in items[i - 1]:
            parts.append(f"[{prev}][{i}:a]acrossfade=d={float(link['duration']):.6f}"
                         f":c1=tri:c2=tri[{outl}];")
        else:
            parts.append(f"[{prev}][{i}:a]concat=n=2:v=0:a=1[{outl}];")
        prev = outl

    if len(items) == 1:
        fc = "[0:a]aformat=sample_fmts=s16:sample_rates=48000:channel_layouts=stereo"
    else:
        parts.append(f"[{prev}]aformat=sample_fmts=s16:sample_rates=48000:"
                     f"channel_layouts=stereo")
        fc = "".join(parts)
    if gain != 1.0:
        fc = fc[:-4] + f",volume={gain:.6f}" + "[ta]"
    else:
        fc = fc + "[ta]"
    args += ["-filter_complex", fc, "-map", "[ta]",
             "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000"]
    return args


# ---------------------------------------------------------------- compose

def compose_args(spec: dict) -> list[str]:
    """Black canvas + overlay every unit at its absolute timeline window.

    units: ordered bottom->top; each {file, start, end, px, py, opacity,
    blend, full_canvas}
    """
    canvas = tuple(spec["canvas"])
    fps = float(spec["fps"])
    total = float(spec["total"])
    units = spec["units"]

    args = ["-f", "lavfi", "-t", f"{total:.6f}",
            "-i", f"color=c=black:s={canvas[0]}x{canvas[1]}:r={_fps_str(fps)}"]
    for u in units:
        args += ["-i", str(u["file"])]

    parts = ["[0:v]fps=" + _fps_str(fps) + ",format=yuv420p[base];"]
    prev = "base"
    for i, u in enumerate(units):
        shift = float(u["start"])
        end = float(u["end"])
        op = float(u.get("opacity", 1.0))
        out_label = f"vout" if i == len(units) - 1 else f"c{i}"
        chain = f"setpts=PTS-STARTPTS+{shift:.6f}/TB"
        blend = u.get("blend")
        x_expr, y_expr = u.get("x_expr"), u.get("y_expr")
        if blend and u.get("full_canvas"):
            parts.append(f"[{i + 1}:v]{chain}[t{i}];")
            parts.append(f"[{prev}][t{i}]blend=all_mode={blend}:all_opacity={op:.4f}[{out_label}]")
        else:
            if op < 0.999:
                chain += f",format=yuva420p,colorchannelmixer=aa={op:.4f}"
            parts.append(f"[{i + 1}:v]{chain}[t{i}];")
            if x_expr and y_expr:
                # motion-tracked overlay: piecewise-linear position expressions
                pos = (f"x='{x_expr}':y='{y_expr}'")
            else:
                pos = f"{int(u.get('px', 0))}:{int(u.get('py', 0))}"
            parts.append(f"[{prev}][t{i}]overlay={pos}:eof_action=pass:"
                         f"enable='between(t,{shift:.6f},{end:.6f})'[{out_label}]")
        if i < len(units) - 1:
            parts.append(";")
        prev = f"c{i}" if i < len(units) - 1 else "vout"
    fc = "".join(parts)

    args += ["-filter_complex", fc, "-map", "[vout]",
             "-c:v", "libx264", "-crf", str(CRF_INTERMEDIATE),
             "-preset", PRESET_INTERMEDIATE, "-pix_fmt", "yuv420p",
             "-r", _fps_str(fps), "-t", f"{total:.6f}"]
    return args


# ---------------------------------------------------------------- audio mix

def audio_mix_args(spec: dict) -> list[str]:
    """Mix all track wavs into one master wav (absolute timeline positions)."""
    total = float(spec["total"])
    tracks = spec["tracks"]  # [{file, shift, gain}]
    args: list[str] = []

    if not tracks:
        args = ["-f", "lavfi", "-t", f"{total:.6f}", "-i", "anullsrc=r=48000:cl=stereo"]
        args += ["-map", "0:a", "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000",
                 "-t", f"{total:.6f}"]
        return args

    for t in tracks:
        args += ["-i", str(t["file"])]

    parts = []
    labels = []
    for i, t in enumerate(tracks):
        shift_ms = int(round(float(t["shift"]) * 1000))
        gain = float(t.get("gain", 1.0))
        chain = f"adelay={shift_ms}|{shift_ms}"
        if gain != 1.0:
            chain += f",volume={gain:.6f}"
        parts.append(f"[{i}:a]{chain}[a{i}];")
        labels.append(f"[a{i}]")
    parts.append("".join(labels) +
                 f"amix=inputs={len(tracks)}:normalize=0:dropout_transition=0,"
                 f"apad=whole_dur={total:.6f}[out]")
    fc = "".join(parts)

    args += ["-filter_complex", fc, "-map", "[out]",
             "-c:a", "pcm_s16le", "-ac", "2", "-ar", "48000",
             "-t", f"{total:.6f}"]
    return args


# ---------------------------------------------------------------- export

def subtitles_style_string(style: dict) -> str:
    """Map a simple style dict onto a libass force_style string."""
    def ass_color(hexcol: str, alpha: float = 0.0) -> str:
        hexv = hexcol.lstrip("#")
        r, g, b = hexv[0:2], hexv[2:4], hexv[4:6]
        a = int(alpha * 255)
        return f"&H{a:02X}{b}{g}{r}"
    parts = []
    if style.get("font"):
        parts.append(f"FontName={style['font']}")
    if style.get("font_size"):
        parts.append(f"FontSize={int(style['font_size'])}")
    if style.get("color"):
        parts.append(f"PrimaryColour={ass_color(style['color'])}")
    if style.get("outline_color"):
        parts.append(f"OutlineColour={ass_color(style['outline_color'])}")
        parts.append("BorderStyle=1")
        parts.append(f"Outline={style.get('outline', 2)}")
    if style.get("shadow") is not None:
        parts.append(f"Shadow={style['shadow']}")
    if style.get("bold") is not None:
        parts.append(f"Bold={-1 if style['bold'] else 0}")
    if style.get("align"):
        parts.append(f"Alignment={style['align']}")
    if style.get("margin_v") is not None:
        parts.append(f"MarginV={int(style['margin_v'])}")
    return ",".join(parts)


def export_args(spec: dict, audio_loudnorm_filter: str | None = None) -> list[str]:
    """Final export: real encoder settings per format/codec/quality."""
    fmt = spec["format"]
    codec = spec["codec"]
    quality = spec.get("quality", "high")
    crf, preset, _, _ = QUALITY_SETTINGS.get(quality, QUALITY_SETTINGS["high"])
    res = spec.get("resolution") or tuple(spec["canvas"])
    fps = float(spec.get("fps") or spec["canvas_fps"])
    total = float(spec["total"])
    out = str(spec["output"])
    video = str(spec["video"])
    audio = spec.get("audio")

    args: list[str] = ["-i", video]
    if audio and fmt != "gif":
        args += ["-i", str(audio)]

    vf: list[str] = []
    if spec.get("subtitles"):
        sub = spec["subtitles"]
        srt = str(sub["srt"]).replace("\\", "/").replace(":", r"\:")
        style = subtitles_style_string(sub.get("style", {}))
        f = f"subtitles=filename={srt}"
        if sub.get("fontsdir"):
            fd = str(sub["fontsdir"]).replace("\\", "/").replace(":", r"\:")
            f += f":fontsdir={fd}"
        if style:
            f += f":force_style='{style}'"
        vf.append(f)
    for f in spec.get("extra_video_filters", []):
        vf.append(f)
    if tuple(res) != tuple(spec["canvas"]):
        vf.append(f"scale={_even(res[0])}:{_even(res[1])}:flags=lanczos")
    if abs(fps - float(spec["canvas_fps"])) > 1e-6:
        vf.append(f"fps={_fps_str(fps)}")

    if fmt == "gif":
        filt = ("split[s0][s1];[s0]palettegen=max_colors=128:reserve_transparent=0[p];"
                "[s1][p]paletteuse=dither=bayer")
        gif_fps = min(fps, 15.0)
        gif_w = min(res[0], 480)
        pre = f"[0:v]fps={_fps_str(gif_fps)},scale={_even(gif_w)}:-2:flags=lanczos"
        args += ["-filter_complex", f"{pre},{filt}", "-loop", "0", "-t", f"{total:.6f}", out]
        return args

    if fmt in ("wav", "mp3"):
        if not audio:
            raise ValueError("Audio export requires an audio track in the timeline.")
        args += ["-vn", "-map", "1:a"]
        if audio_loudnorm_filter:
            args += ["-af", audio_loudnorm_filter]
        if fmt == "wav":
            args += ["-c:a", "pcm_s16le", "-ar", "48000", "-t", f"{total:.6f}", out]
        else:
            args += ["-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100",
                     "-t", f"{total:.6f}", out]
        return args

    vcodec_args: dict[str, list[str]] = {
        "h264": ["-c:v", "libx264", "-crf", str(crf), "-preset", preset,
                 "-profile:v", "high", "-pix_fmt", "yuv420p"],
        "h265": ["-c:v", "libx265", "-crf", str(crf + 2), "-preset", preset,
                 "-pix_fmt", "yuv420p", "-tag:v", "hvc1"],
        "vp9":  ["-c:v", "libvpx-vp9", "-crf", str(crf + 4), "-b:v", "0"],
        "prores": ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"],
    }
    args += vcodec_args[codec]
    if vf:
        args += ["-vf", ",".join(vf)]

    if codec == "prores":
        args += ["-c:a", "pcm_s16le"]
    else:
        acodec = {"mp4": ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"],
                  "mov": ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"],
                  "mkv": ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"],
                  "webm": ["-c:a", "libopus", "-b:a", "160k", "-ar", "48000"]}.get(fmt)
        if acodec:
            args += acodec

    if fmt == "mp4":
        args += ["-movflags", "+faststart"]
    if audio:
        args += ["-map", "0:v", "-map", "1:a?"]
        if audio_loudnorm_filter and codec != "prores":
            args += ["-af", audio_loudnorm_filter]
    args += ["-t", f"{total:.6f}", out]
    return args


def loudnorm_filter(target_i: float = -16.0, measured: dict | None = None) -> str:
    if measured and _measured_usable(measured):
        return (f"loudnorm=I={target_i}:TP=-1.5:LRA=11"
                f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
                f":measured_LRA={measured['input_lra']}"
                f":measured_thresh={measured['input_thresh']}"
                f":offset={measured['target_offset']}:linear=true")
    # Degenerate measurement (digital silence, clipped stats) - loudnorm
    # rejects out-of-range measured_* values; fall back to dynamic mode.
    return f"loudnorm=I={target_i}:TP=-1.5:LRA=11"


def _measured_usable(m: dict) -> bool:
    """loudnorm's linear mode needs finite, in-range measured stats."""
    import math
    ranges = {"input_i": (-70.0, -5.0), "input_tp": (-70.0, 10.0),
              "input_lra": (0.0, 51.0), "input_thresh": (-70.0, 0.0),
              "target_offset": (-30.0, 30.0)}
    for k, (lo, hi) in ranges.items():
        try:
            v = float(m[k])
        except (KeyError, TypeError, ValueError):
            return False
        if not math.isfinite(v) or v < lo or v > hi:
            return False
    return True


def parse_loudnorm_measurement(stderr_text: str) -> dict | None:
    """Extract loudnorm JSON measurement from a -f null - analysis run."""
    import json as _json
    idx = stderr_text.rfind("{")
    if idx == -1:
        return None
    end = stderr_text.find("}", idx)
    if end == -1:
        return None
    try:
        m = _json.loads(stderr_text[idx:end + 1])
        for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
            if k not in m:
                return None
        return m
    except Exception:
        return None


def measure_loudnorm_args(audio_path: str) -> list[str]:
    """First pass of two-pass loudnorm: measure input loudness."""
    # loudnorm prints its JSON measurement at INFO log level
    return ["-loglevel", "info", "-i", str(audio_path), "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-"]
