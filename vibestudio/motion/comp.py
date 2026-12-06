"""Composition model: layers, properties, keyframe evaluation, visibility."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

from vibestudio.core.errors import InputError, ProjectError
from vibestudio.core.utils import load_json, parse_color


class Comp:
    """A VibeMotion composition loaded from JSON."""

    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = path
        self.validate()

    @classmethod
    def load(cls, path: str | Path) -> "Comp":
        p = Path(path)
        if not p.is_file():
            raise InputError(f"Composition file not found: {p}")
        data = load_json(p)
        return cls(data, p)

    @classmethod
    def create(cls, resolution: tuple[int, int], fps: float, duration: float,
               name: str = "comp", background: str | None = "#000000",
               layers: list[dict] | None = None, camera: dict | None = None,
               motion_blur: int = 0) -> "Comp":
        return cls({
            "comp": {
                "name": name,
                "resolution": [int(resolution[0]), int(resolution[1])],
                "fps": float(fps),
                "duration": float(duration),
                "background": background,
                "motion_blur": {"samples": int(motion_blur)},
                "camera": camera or {},
                "layers": layers or [],
            }
        })

    def validate(self) -> None:
        schema_path = Path(__file__).parent.parent / "schemas" / "comp.schema.json"
        try:
            schema = json.loads(schema_path.read_text())
            jsonschema.validate(self.data, schema)
        except jsonschema.ValidationError as e:
            where = ".".join(str(x) for x in list(e.absolute_path)[:3]) or "(root)"
            raise ProjectError(f"Composition schema violation at {where}: {e.message}")
        except FileNotFoundError:  # pragma: no cover
            pass
        c = self.data["comp"]
        if float(c["fps"]) <= 0 or float(c["duration"]) <= 0:
            raise ProjectError("comp fps and duration must be positive")

    # ---------------------------------------------------------- properties

    @property
    def resolution(self) -> tuple[int, int]:
        w, h = self.data["comp"]["resolution"]
        return int(w), int(h)

    @property
    def fps(self) -> float:
        return float(self.data["comp"]["fps"])

    @property
    def duration(self) -> float:
        return float(self.data["comp"]["duration"])

    @property
    def background(self) -> tuple[int, int, int, int]:
        bg = self.data["comp"].get("background")
        if not bg:
            return (0, 0, 0, 255)
        rgb = parse_color(bg, "#000000")
        return (int(rgb[1:3], 16), int(rgb[3:5], 16), int(rgb[5:7], 16), 255)

    @property
    def background_image(self) -> str | None:
        return self.data["comp"].get("background_image")

    @property
    def layers(self) -> list[dict]:
        return self.data["comp"].get("layers", [])

    @property
    def camera(self) -> dict:
        return self.data["comp"].get("camera", {})

    @property
    def blur_samples(self) -> int:
        mb = self.data["comp"].get("motion_blur", {})
        if isinstance(mb, dict):
            return int(mb.get("samples", 0))
        return int(mb or 0)

    @property
    def total_frames(self) -> int:
        return int(round(self.duration * self.fps))

    def save(self, path: str | Path | None = None) -> Path:
        p = Path(path) if path else self.path
        if p is None:
            raise ProjectError("Composition has no path - pass one to save().")
        from vibestudio.core.utils import atomic_write_json
        atomic_write_json(p, self.data)
        return p


# ------------------------------------------------------------ layer helpers

def layer_visible(layer: dict, t: float) -> bool:
    start = float(layer.get("start", 0.0))
    dur = layer.get("duration")
    if t < start:
        return False
    if dur is not None and t >= start + float(dur):
        return False
    return True


def layer_opacity(layer: dict, t: float) -> float:
    kf = layer.get("keyframes", {}).get("opacity")
    v = eval_prop(kf, t, float(layer.get("opacity", 1.0)))
    return max(0.0, min(1.0, float(v)))


def layer_position(layer: dict, t: float, canvas: tuple[int, int]) -> tuple[float, float]:
    kf = layer.get("keyframes", {}).get("position")
    v = eval_prop(kf, t, layer.get("position"))
    if v is None:
        # default: centered
        w, h = canvas
        return (w / 2, h / 2)
    if isinstance(v, str):  # named position ("center", "top", ...)
        from vibestudio.core.utils import parse_position
        size = layer_size(layer)
        px, py = parse_position(v, canvas, size)
        return (float(px), float(py))
    if isinstance(v, (int, float)):
        v = (float(v), canvas[1] / 2)
    if v and isinstance(v[0], str):  # named positions in a list
        from vibestudio.core.utils import parse_position
        size = layer_size(layer)
        px, py = parse_position(",".join(v), canvas, size)
        return (float(px), float(py))
    return (float(v[0]), float(v[1]))


def layer_scale(layer: dict, t: float) -> float:
    kf = layer.get("keyframes", {}).get("scale")
    v = eval_prop(kf, t, float(layer.get("scale", 1.0)))
    return max(0.01, float(v))


def layer_rotation(layer: dict, t: float) -> float:
    kf = layer.get("keyframes", {}).get("rotation")
    v = eval_prop(kf, t, float(layer.get("rotation", 0.0)))
    return float(v)


def layer_size(layer: dict) -> tuple[int, int]:
    """Intrinsic size hints used by named positions (best effort)."""
    if layer.get("type") == "shape":
        sz = layer.get("shape", {}).get("size")
        if sz:
            return int(sz[0]), int(sz[1])
    if layer.get("type") == "text":
        sz = layer.get("text", {}).get("box")
        if sz:
            return int(sz[0]), int(sz[1])
    return (0, 0)


def eval_prop(track, t: float, default: Any):
    from vibestudio.motion.keyframes import eval_keyframes
    if isinstance(default, (list, tuple)):
        default = tuple(default)
    return eval_keyframes(track, t, default)


def camera_transform(comp: Comp, t: float) -> dict:
    """Camera keyframes -> {scale, offset_x, offset_y, rotation}."""
    cam = comp.camera
    kf = cam.get("keyframes", {})
    scale = float(eval_prop(kf.get("scale"), t, cam.get("scale", 1.0)))
    off = eval_prop(kf.get("position"), t, cam.get("position", (0, 0)))
    rot = float(eval_prop(kf.get("rotation"), t, cam.get("rotation", 0.0)))
    return {"scale": max(0.01, scale), "offset": (float(off[0]), float(off[1])),
            "rotation": rot}
