"""Motion tracking via OpenCV template matching (real, local, deterministic).

`track_region` follows a rectangular region across frames of a video and
returns per-frame positions. The result can be attached to an overlay clip
so it follows the tracked point (picture-in-picture that sticks to a face,
logo, or object) - implemented as piecewise-linear FFmpeg `overlay`
expressions, so the final render is real.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from vibestudio.core.errors import InputError, UsageError
from vibestudio.core.logs import get_logger
from vibestudio.core.media import probe
from vibestudio.core.utils import safe_output_path

log = get_logger("vibestudio.tracking")


def parse_region(region: str) -> tuple[int, int, int, int]:
    """Parse 'x,y,w,h'."""
    try:
        x, y, w, h = (int(round(float(v))) for v in region.replace(" ", "").split(","))
    except ValueError:
        raise UsageError(f"Invalid region {region!r}. Use x,y,w,h (pixels).")
    if w <= 0 or h <= 0:
        raise UsageError("Region width/height must be positive")
    return x, y, w, h


def track_region(media_path: str | Path, region: tuple[int, int, int, int],
                 *, start: float = 0.0, end: float | None = None,
                 search_margin: float = 1.8, confidence_threshold: float = 0.34,
                 progress=None) -> dict:
    """Track `region` (x, y, w, h) through the video with template matching.

    Returns {points: [{t, x, y, confidence}], method, region}.
    Coordinates are the region's top-left per frame (absolute pixels).
    """
    p = Path(media_path)
    if not p.is_file():
        raise InputError(f"Media not found: {p}")
    info = probe(p)
    if not info.has_video:
        raise InputError(f"No video stream in {p.name}")
    x, y, w, h = region
    if x < 0 or y < 0 or x + w > info.width or y + h > info.height:
        raise UsageError(
            f"Region {region} exceeds frame size {info.width}x{info.height}")

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        raise InputError(f"Cannot open video {p.name}")
    fps = info.video.fps or 25.0
    end_t = end if end is not None else info.duration
    start_f = max(0, int(start * fps))
    end_f = min(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) - 1, int(end_t * fps))

    cap.set(cv2.CAP_PROP_POS_FRAMES, start_f)
    ok, frame = cap.read()
    if not ok:
        cap.release()
        raise InputError(f"Cannot read frames from {p.name}")
    template = frame[y:y + h, x:x + w]
    tw = int(w * search_margin)
    th = int(h * search_margin)

    points = [{"t": round(start_f / fps, 4), "x": x, "y": y, "confidence": 1.0}]
    template_std = float(template.std())
    lost_since = None
    use_blob = template_std < 10.0  # flat target -> color-blob tracking
    if use_blob:
        method = ("color-blob tracking (template is flat; centroid of "
                  "matching pixels in a search window)")
        ref_color = template.reshape(-1, 3).mean(axis=0)
    else:
        method = "template-matching (cv2.matchTemplate, TM_SQDIFF_NORMED)"
    for f_idx in range(start_f + 1, end_f + 1):
        ok, frame = cap.read()
        if not ok:
            break
        t = f_idx / fps
        last = points[-1]
        lx, ly = last["x"], last["y"]
        x0 = max(0, lx - (tw - w) // 2)
        y0 = max(0, ly - (th - h) // 2)
        x1 = min(frame.shape[1], x0 + tw)
        y1 = min(frame.shape[0], y0 + th)
        search = frame[y0:y1, x0:x1]
        if search.shape[0] < h or search.shape[1] < w:
            points.append({"t": round(t, 4), "x": lx, "y": ly,
                           "confidence": 0.0})
            continue
        if use_blob:
            # centroid of pixels near the reference color (BGR frame vs RGB ref)
            dist = np.linalg.norm(
                search[..., ::-1].astype(np.float32) - ref_color[None, None, :],
                axis=2)
            mask = dist < 60.0
            frac = float(mask.mean())
            if frac < 0.02:
                points.append({"t": round(t, 4), "x": lx, "y": ly,
                               "confidence": round(frac * 5, 3)})
                continue
            ys, xs = np.nonzero(mask)
            # top-left of the bounding box of the matched blob
            nx = x0 + int(xs.min())
            ny = y0 + int(ys.min())
            conf = min(1.0, frac * 3)
            points.append({"t": round(t, 4), "x": nx, "y": ny,
                           "confidence": round(conf, 3)})
            continue
        # degenerate scene guard: normalized correlation of flat patches is
        # undefined; hold the last position instead of snapping somewhere
        if search.std() < 6.0:
            points.append({"t": round(t, 4), "x": lx, "y": ly,
                           "confidence": 0.0})
            continue
        # NOTE: OpenCV 5.1's TM_CCOEFF_NORMED misreports matches (regression);
        # TM_SQDIFF_NORMED is reliable: 0 = exact match.
        res = cv2.matchTemplate(search, template, cv2.TM_SQDIFF_NORMED)
        min_val, _, min_loc, _ = cv2.minMaxLoc(res)
        confidence = max(0.0, 1.0 - float(min_val))
        if confidence < confidence_threshold:
            # lost: hold last position
            points.append({"t": round(t, 4), "x": lx, "y": ly,
                           "confidence": round(confidence, 3)})
            if lost_since is None:
                lost_since = t
            continue
        lost_since = None
        nx, ny = x0 + min_loc[0], y0 + min_loc[1]
        points.append({"t": round(t, 4), "x": int(nx), "y": int(ny),
                       "confidence": round(confidence, 3)})
        # update the template slowly to follow appearance changes, but only
        # if the patch still has structure (avoid flat-template degeneracy)
        if confidence > 0.75:
            patch = frame[ny:ny + h, nx:nx + w]
            if float(patch.std()) > 10.0:
                template = patch
        if progress is not None and (f_idx - start_f) % 15 == 0:
            progress((f_idx - start_f) / max(1, end_f - start_f))
    cap.release()

    if len(points) < 2:
        raise InputError(f"Tracking produced no points for {p.name}")
    lost = sum(1 for pt in points[1:] if pt["confidence"] < confidence_threshold)
    return {"points": points, "method": method,
            "region": list(region), "lost_frames": lost,
            "total_frames": len(points)}


def points_to_overlay_expr(points: list[dict], max_keys: int = 24) -> dict:
    """Convert track points into piecewise-linear FFmpeg overlay expressions.

    Long tracks are down-sampled to max_keys anchors (t + position), which
    keeps the generated expression compact and exact at anchors.
    """
    if len(points) < 2:
        raise UsageError("Need at least 2 track points")
    pts = points
    if len(pts) > max_keys:
        idxs = np.unique(np.linspace(0, len(pts) - 1, max_keys).astype(int))
        pts = [pts[i] for i in idxs]
    x_parts = []
    y_parts = []
    for i in range(len(pts) - 1):
        t0, t1 = pts[i]["t"], pts[i + 1]["t"]
        x0, x1 = pts[i]["x"], pts[i + 1]["x"]
        y0, y1 = pts[i]["y"], pts[i + 1]["y"]
        span = max(1e-6, t1 - t0)
        cond = f"between(t,{t0:.4f},{t1:.4f})*"
        x_parts.append(f"{cond}({x0}+({x1}-{x0})*(t-{t0:.4f})/{span:.6f})")
        y_parts.append(f"{cond}({y0}+({y1}-{y0})*(t-{t0:.4f})/{span:.6f})")
    t_end = pts[-1]["t"]
    x_parts.append(f"gte(t,{t_end:.4f})*{pts[-1]['x']}")
    y_parts.append(f"gte(t,{t_end:.4f})*{pts[-1]['y']}")
    x_expr = "+".join(x_parts)
    y_expr = "+".join(y_parts)
    return {"x_expr": x_expr, "y_expr": y_expr, "anchors": len(pts)}


def save_track(track: dict, output: str | Path, force: bool = False) -> Path:
    out = safe_output_path(output, force)
    out.write_text(json.dumps(track, indent=2))
    return out


def load_track(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"Track file not found: {p}")
    data = json.loads(p.read_text())
    if "points" not in data or len(data["points"]) < 2:
        raise InputError(f"Track file has no usable points: {p}")
    return data
