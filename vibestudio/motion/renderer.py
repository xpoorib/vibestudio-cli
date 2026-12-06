"""VibeMotion frame renderer: evaluates compositions frame by frame and
pipes raw RGB frames into FFmpeg (low memory, real encoding).

Supports: layers (text/shape/image/video/particles/gradient/adjustment),
keyframed position/scale/rotation/opacity, easing, per-layer effects,
blend modes, camera moves, deterministic motion blur, background images.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from vibestudio.core.errors import RenderError, CancelledError, InputError
from vibestudio.core.logs import get_logger
from vibestudio.core.ffmpeg import ffmpeg_binary
from vibestudio.core.utils import safe_output_path
from vibestudio.motion.comp import (Comp, layer_visible, layer_opacity,
                                    layer_position, layer_scale,
                                    layer_rotation, camera_transform)
from vibestudio.motion import layers as L
from vibestudio.motion.effects import apply_effect
from vibestudio.motion.animations import expand_animation

log = get_logger("vibestudio.motion.render")

BLEND_MODES = ("normal", "screen", "multiply", "add", "overlay",
               "soft_light", "lighten", "darken")


def _blend(base: Image.Image, top: Image.Image, mode: str) -> Image.Image:
    """Alpha-aware blend of two same-size RGBA images."""
    b = np.asarray(base.convert("RGBA"), dtype=np.float32)
    t = np.asarray(top.convert("RGBA"), dtype=np.float32)
    ta = (t[..., 3:4] / 255.0)
    tb_rgb = b[..., :3] / 255.0
    tt_rgb = t[..., :3] / 255.0
    if mode == "screen":
        blended = 1 - (1 - tb_rgb) * (1 - tt_rgb)
    elif mode == "multiply":
        blended = tb_rgb * tt_rgb
    elif mode == "add":
        blended = np.clip(tb_rgb + tt_rgb, 0, 1)
    elif mode == "overlay":
        blended = np.where(tb_rgb <= 0.5, 2 * tb_rgb * tt_rgb,
                           1 - 2 * (1 - tb_rgb) * (1 - tt_rgb))
    elif mode == "soft_light":
        blended = np.where(tt_rgb <= 0.5,
                           tb_rgb - (1 - 2 * tt_rgb) * tb_rgb * (1 - tb_rgb),
                           2 * tb_rgb * tt_rgb + tb_rgb ** 2 * (1 - 2 * tt_rgb) - tb_rgb)
        blended = np.clip(blended, 0, 1)
    elif mode == "lighten":
        blended = np.maximum(tb_rgb, tt_rgb)
    elif mode == "darken":
        blended = np.minimum(tb_rgb, tt_rgb)
    else:
        blended = tt_rgb
    out_rgb = tb_rgb * (1 - ta) + blended * ta
    out_a = np.clip(b[..., 3:4] + t[..., 3:4] * (1 - b[..., 3:4] / 255.0), 0, 255)
    out = np.dstack([np.clip(out_rgb * 255, 0, 255), out_a]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def _apply_layer_mask(img: Image.Image, layer: dict,
                      canvas: tuple[int, int]) -> Image.Image:
    """Layer mask: file path or generated shape; modulates layer alpha."""
    from PIL import Image as PILImage
    from vibestudio.image.document import _load_mask
    m = _load_mask(layer["mask"], canvas)
    strength = float(layer["mask"].get("strength", 1.0))
    m = m.point(lambda v, s=strength: int(v * s))
    from PIL import ImageChops
    img.putalpha(ImageChops.multiply(img.split()[3], m))
    return img


def _render_layer_image(layer: dict, t: float, canvas: tuple[int, int]) -> Image.Image | None:
    ltype = layer.get("type", "text")
    if ltype == "adjustment":
        return None  # handled separately
    fn = L.RENDERERS.get(ltype)
    if fn is None:
        raise RenderError(f"Unknown layer type {ltype!r}")
    img = fn(layer, t, canvas)
    if img.size != canvas:
        img = img.crop((0, 0, canvas[0], canvas[1])) if (img.size[0] >= canvas[0]
                                                         and img.size[1] >= canvas[1]) else img
    for fx in layer.get("effects", []):
        img = apply_effect(img, fx)
    if layer.get("mask"):
        img = _apply_layer_mask(img, layer, canvas)
    return img


def _transform_layer(img: Image.Image, layer: dict, t: float,
                     canvas: tuple[int, int], pos) -> Image.Image:
    """Scale/rotate the layer around its position anchor."""
    scale = layer_scale(layer, t)
    rotation = layer_rotation(layer, t)
    if abs(scale - 1.0) > 1e-4:
        w, h = img.size
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                         Image.LANCZOS)
    if abs(rotation) > 1e-4:
        img = img.rotate(-rotation, expand=True, resample=Image.BICUBIC)
    return img


def _has_keyframed_transform(layer: dict) -> bool:
    kf = layer.get("keyframes", {})
    return any(p in kf for p in ("position", "scale", "rotation"))


def render_comp_frames(comp: Comp, progress=None, cancel_check=None):
    """Generator yielding RGB numpy frames of the composition."""
    canvas = comp.resolution
    fps = comp.fps
    total = comp.total_frames
    blur_samples = comp.blur_samples

    # pre-expand animations
    resolved_layers: list[dict] = []
    for layer in comp.layers:
        resolved_layers.extend(expand_animation(layer, canvas, fps))

    bg_rgb = comp.background
    bg_img = Image.new("RGBA", canvas, bg_rgb)
    if comp.background_image:
        p = Path(comp.background_image)
        if not p.is_file():
            raise InputError(f"Background image not found: {p}")
        bi = Image.open(p).convert("RGBA")
        fit = min(canvas[0] / bi.width, canvas[1] / bi.height)
        bi = bi.resize((int(bi.width * fit), int(bi.height * fit)), Image.LANCZOS)
        bg_img.alpha_composite(bi, ((canvas[0] - bi.width) // 2,
                                    (canvas[1] - bi.height) // 2))

    for f in range(total):
        t = f / fps
        if cancel_check is not None and cancel_check():
            raise CancelledError("Render cancelled.")
        frame = bg_img.copy()
        needs_blur = blur_samples > 1
        sub_frames: list[Image.Image] | None = [] if needs_blur else None

        n_samples = blur_samples if needs_blur else 1
        for s in range(n_samples):
            ts = t + (s / max(1, n_samples)) / fps if needs_blur else t
            if s == 0:
                canvas_img = frame
            else:
                canvas_img = bg_img.copy()
            for layer in resolved_layers:
                if not layer_visible(layer, ts):
                    continue
                if layer.get("type") == "adjustment":
                    canvas_img = L.render_adjustment_layer(layer, ts, canvas_img)
                    continue
                img = _render_layer_image(layer, ts, canvas)
                if img is None:
                    continue
                pos = layer_position(layer, ts, canvas)
                img = _transform_layer(img, layer, ts, canvas, pos)
                opacity = layer_opacity(layer, ts)
                if opacity <= 0.001:
                    continue
                if opacity < 0.999:
                    a = img.split()[3].point(lambda v: int(v * opacity))
                    img.putalpha(a)
                blend = layer.get("blend", "normal")
                # paste centered at position
                px = int(pos[0] - img.width / 2)
                py = int(pos[1] - img.height / 2)
                if blend != "normal" and img.width == canvas[0] and img.height == canvas[1]:
                    canvas_img = _blend(canvas_img, img, blend)
                else:
                    canvas_img.alpha_composite(img, (px, py))
            if needs_blur:
                sub_frames.append(canvas_img)
            else:
                frame = canvas_img

        if needs_blur:
            arrs = [np.asarray(im.convert("RGB"), dtype=np.float32) for im in sub_frames]
            frame_np = np.clip(np.mean(arrs, axis=0), 0, 255).astype(np.uint8)
        else:
            frame_np = np.asarray(frame.convert("RGB"))

        # camera transform
        cam = camera_transform(comp, t)
        if abs(cam["scale"] - 1.0) > 1e-4 or cam["offset"] != (0.0, 0.0) or \
                abs(cam["rotation"]) > 1e-4:
            pil = Image.fromarray(frame_np)
            w, h = pil.size
            if abs(cam["rotation"]) > 1e-4:
                pil = pil.rotate(-cam["rotation"], resample=Image.BICUBIC,
                                 fillcolor=(0, 0, 0))
            if abs(cam["scale"] - 1.0) > 1e-4:
                nw, nh = int(w * cam["scale"]), int(h * cam["scale"])
                pil = pil.resize((nw, nh), Image.LANCZOS)
                if nw < w or nh < h:
                    pil = pil.crop(((nw - w) // 2, (nh - h) // 2,
                                    (nw - w) // 2 + w, (nh - h) // 2 + h))
                elif nw > w or nh > h:
                    big = Image.new("RGB", (w, h), (0, 0, 0))
                    big.paste(pil, ((w - nw) // 2, (h - nh) // 2))
                    pil = big
            if cam["offset"] != (0.0, 0.0):
                shifted = Image.new("RGB", (w, h), (0, 0, 0))
                shifted.paste(pil, (int(cam["offset"][0]), int(cam["offset"][1])))
                pil = shifted
            frame_np = np.asarray(pil)

        if progress is not None:
            progress((f + 1) / total, f + 1, total)
        yield frame_np


def render_comp_to_file(comp: str | Path | Comp, out_path: str | Path, *,
                        canvas: tuple[int, int] | None = None,
                        fps: float | None = None, duration: float | None = None,
                        progress=None, force: bool = True,
                        cancel_check=None) -> Path:
    """Render a composition to an mp4 (real encode via FFmpeg pipe)."""
    if isinstance(comp, (str, Path)):
        comp = Comp.load(comp)
    if canvas:
        comp.data["comp"]["resolution"] = list(canvas)
    if fps:
        comp.data["comp"]["fps"] = float(fps)
    if duration:
        comp.data["comp"]["duration"] = float(duration)
    comp.validate()
    out = safe_output_path(out_path, force=True) if force else safe_output_path(out_path, False)

    w, h = comp.resolution
    fps_v = comp.fps
    binary = ffmpeg_binary()
    cmd = [binary, "-hide_banner", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(fps_v), "-i", "pipe:0",
           "-an", "-c:v", "libx264", "-crf", "12", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    frames_written = 0
    err = b""
    try:
        for frame in render_comp_frames(
                comp, progress=progress, cancel_check=cancel_check):
            proc.stdin.write(frame.tobytes())
            frames_written += 1
        proc.stdin.close()
        proc.wait()
        err = proc.stderr.read()
    except KeyboardInterrupt:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        raise CancelledError("Composition render cancelled.")
    except BrokenPipeError:
        proc.wait()
        err = proc.stderr.read() or b"ffmpeg closed the pipe"
        raise RenderError(f"Frame pipe failed: {err.decode(errors='replace')[-800:]}")
    finally:
        try:
            proc.stderr.close()
        except Exception:
            pass
    if proc.returncode != 0:
        raise RenderError(f"FFmpeg encode failed: {err.decode(errors='replace')[-800:]}")
    if not out.is_file() or out.stat().st_size == 0:
        raise RenderError(f"Render produced no output: {out}")
    log.info("Rendered %s (%d frames, %dx%d@%g)", out.name, frames_written, w, h, fps_v)
    return out
