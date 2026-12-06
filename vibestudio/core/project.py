"""JSON project system: creation, loading, validation, autosave, backups,
safe recovery and media registry.

Project layout on disk:
    <project_dir>/project.json                 source of truth (user editable)
    <project_dir>/.vibestudio/
        project.autosave.json                  written before risky operations
        backups/project-<timestamp>.json       rotating history (keep 5)
        logs/vibe.log                          debug log
        cache/                                 render stage cache
        proxies/                               proxy media
        tmp/                                   temp workspace (cleaned)
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from vibestudio.core.errors import ProjectError, InputError, MediaError
from vibestudio.core.logs import get_logger
from vibestudio.core.media import probe, MediaInfo
from vibestudio.core.utils import (
    atomic_write_json, load_json, content_hash, parse_resolution, even,
)
import jsonschema

log = get_logger("vibestudio.project")

SCHEMA_VERSION = 1
BACKUPS_TO_KEEP = 5


def _load_schema() -> dict:
    p = Path(__file__).parent.parent / "schemas" / "project.schema.json"
    return load_json(p)


class Project:
    """In-memory model of a VibeStudio project JSON file."""

    def __init__(self, data: dict, path: Path):
        self.data = data
        self.path = Path(path).resolve()
        self._schema_cache: dict | None = None

    # ------------------------------------------------------------- creation

    @classmethod
    def create(cls, project_dir: str | Path, name: str, resolution: tuple[int, int],
               fps: float, duration: float, template: dict | None = None) -> "Project":
        d = Path(project_dir)
        if d.exists() and any(d.iterdir()):
            raise ProjectError(f"Directory not empty: {d}", hint="Run `vibe init` inside an empty folder or pass a new name.")
        d.mkdir(parents=True, exist_ok=True)
        w, h = parse_resolution(resolution)
        data = {
            "schema_version": SCHEMA_VERSION,
            "project": {
                "name": name,
                "resolution": [w, h],
                "fps": fps,
                "duration": duration,
                "created_at": _now(),
                "modified_at": _now(),
                "generator": f"vibestudio {SCHEMA_VERSION}",
            },
            "media": [],
            "tracks": {"video": [{"name": "V1", "clips": []}],
                       "audio": [{"name": "A1", "clips": []}],
                       "graphics": [{"name": "G1", "clips": []}]},
            "effects": [],
            "transitions": [],
            "subtitles": {"cues": [], "style": {}, "burn_in": False},
            "export": {"format": "mp4", "codec": "h264", "quality": "high",
                       "resolution": None, "fps": None, "audio_codec": "aac",
                       "audio_bitrate": "192k", "normalize_audio": False,
                       "loudness_target": -16.0},
            "settings": {"use_proxies": False, "enable_cache": True,
                         "cache_max_mb": 4096},
            "history": [],
        }
        if template:
            _deep_merge(data, template)
        proj = cls(data, d / "project.json")
        proj.validate()
        proj.save()
        proj._init_workdir()
        return proj

    # ------------------------------------------------------------- loading

    @classmethod
    def load(cls, path: str | Path = ".") -> "Project":
        p = Path(path).expanduser()
        if p.is_dir():
            f = p / "project.json"
            if not f.is_file():
                raise ProjectError(
                    f"No project.json found in {p}",
                    hint="Run `vibe init <name>` to create one, or cd into a project directory.")
            return cls._load_file(f)
        if p.is_file() and p.name != "project.json":
            f = p
        else:
            f = p
        return cls._load_file(f)

    @classmethod
    def _load_file(cls, f: Path) -> "Project":
        try:
            data = load_json(f)
        except InputError:
            recovered = cls._try_recover(f)
            if recovered is not None:
                log.warning("project.json is corrupt - recovered from %s", recovered[0])
                proj = cls(recovered[1], f)
                proj.save()
                return proj
            raise ProjectError(
                f"project.json is corrupt and no autosave/backup could be recovered: {f}",
                hint="Fix or delete project.json, or restore a file from .vibestudio/backups/.")
        proj = cls(data, f)
        try:
            proj.validate()
        except ProjectError as e:
            recovered = cls._try_recover(f)
            if recovered is not None:
                log.warning("project.json failed validation (%s) - recovered from %s",
                            e, recovered[0])
                proj = cls(recovered[1], f)
                proj.validate()
                proj.save()
                return proj
            raise
        proj._init_workdir()
        return proj

    @classmethod
    def _try_recover(cls, f: Path) -> tuple[str, dict] | None:
        wd = f.parent / ".vibestudio"
        candidates: list[Path] = [wd / "project.autosave.json"]
        backups = sorted((wd / "backups").glob("project-*.json")) if (wd / "backups").is_dir() else []
        candidates += list(reversed(backups))
        for cand in candidates:
            if not cand.is_file():
                continue
            try:
                data = load_json(cand)
                probe_proj = cls(data, f)
                probe_proj.validate()
                return str(cand), data
            except Exception as e:
                log.debug("recovery candidate %s unusable: %s", cand, e)
        return None

    # ------------------------------------------------------------- saving

    def save(self) -> None:
        self.data["project"]["modified_at"] = _now()
        atomic_write_json(self.path, self.data)

    def autosave(self) -> None:
        atomic_write_json(self.workdir() / "project.autosave.json", self.data)

    def backup(self) -> Path:
        wd = self._init_workdir()
        bdir = wd / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        bpath = bdir / f"project-{stamp}.json"
        atomic_write_json(bpath, self.data)
        backups = sorted(bdir.glob("project-*.json"))
        for old in backups[:-BACKUPS_TO_KEEP]:
            try:
                old.unlink()
            except OSError:
                pass
        return bpath

    def _init_workdir(self) -> Path:
        wd = self.workdir()
        wd.mkdir(parents=True, exist_ok=True)
        return wd

    def workdir(self) -> Path:
        return self.path.parent / ".vibestudio"

    # ------------------------------------------------------------- validation

    def validate(self) -> None:
        if self._schema_cache is None:
            self._schema_cache = _load_schema()
        try:
            jsonschema.validate(self.data, self._schema_cache)
        except jsonschema.ValidationError as e:
            where = ".".join(str(x) for x in list(e.absolute_path)[:4]) or "(root)"
            raise ProjectError(
                f"Project schema violation at {where}: {e.message}",
                hint="Edit project.json or run `vibe project recover`.")

    def validate_media(self) -> list[str]:
        """Check that referenced media files still exist. Returns warnings."""
        warnings = []
        for m in self.data.get("media", []):
            if not Path(m["path"]).is_file():
                warnings.append(f"Media file missing: {m['path']} (id {m['id']})")
        return warnings

    def migrate(self) -> bool:
        """Upgrade older schema versions in place. Returns True if changed."""
        v = self.data.get("schema_version", 1)
        changed = False
        # Future migrations chain here: while v < CURRENT: ...
        if v < SCHEMA_VERSION:
            self.data["schema_version"] = SCHEMA_VERSION
            changed = True
        if changed:
            self.validate()
            self.save()
            log.info("Migrated project to schema version %d", SCHEMA_VERSION)
        return changed

    # ------------------------------------------------------------- properties

    @property
    def name(self) -> str:
        return self.data["project"]["name"]

    @property
    def resolution(self) -> tuple[int, int]:
        w, h = self.data["project"]["resolution"]
        return int(w), int(h)

    @property
    def fps(self) -> float:
        return float(self.data["project"]["fps"])

    @property
    def duration(self) -> float:
        d = self.data["project"].get("duration", 0) or 0
        return float(d)

    @property
    def export_settings(self) -> dict:
        return self.data.get("export", {})

    # ------------------------------------------------------------- media

    def add_media(self, file_path: str | Path, media_id: str | None = None) -> dict:
        """Register a file. Media files are probed; VibeMotion composition
        JSONs (.json, comp schema) are registered as renderable comps.
        Never copies or modifies user files."""
        f = Path(file_path).expanduser().resolve()
        if f.suffix.lower() == ".json":
            from vibestudio.motion.comp import Comp
            data = load_json(f)
            if not isinstance(data, dict) or "comp" not in data:
                raise MediaError(
                    f"Cannot import {f.name}: JSON files are only importable "
                    "as VibeMotion compositions (with a top-level 'comp' key).",
                    hint="Track files belong in clip 'motion_track' specs, not "
                         "the media library.")
            try:
                comp = Comp.load(f)
            except (InputError, ProjectError) as e:
                raise MediaError(f"Not a valid composition: {f.name} ({e})")
            existing = {m["path"] for m in self.data.get("media", [])}
            if str(f) in existing:
                raise ProjectError(f"Already imported: {f}")
            mid = media_id or self._next_media_id()
            entry = {
                "id": mid, "path": str(f), "type": "comp",
                "duration": comp.duration, "imported_at": _now(),
                "size": f.stat().st_size,
            }
            self.data.setdefault("media", []).append(entry)
            return entry
        try:
            info: MediaInfo = probe(f)
        except MediaError as e:
            raise MediaError(f"Cannot import {f.name}: {e}", hint=e.hint)
        existing = {m["path"] for m in self.data.get("media", [])}
        if str(f) in existing:
            raise ProjectError(f"Already imported: {f}")
        mid = media_id or self._next_media_id()
        entry = {
            "id": mid,
            "path": str(f),
            "type": info.media_type,
            "duration": round(info.duration, 3),
            "imported_at": _now(),
            "size": info.size,
        }
        if info.video:
            entry.update({
                "width": info.width, "height": info.height,
                "fps": round(info.video.fps, 3), "codec": info.video.codec,
                "has_audio": bool(info.audio),
            })
        if info.audio and not info.video:
            entry.update({
                "codec": info.audio.codec,
                "sample_rate": info.audio.sample_rate,
                "channels": info.audio.channels,
            })
        self.data.setdefault("media", []).append(entry)
        return entry

    def get_media(self, media_id: str) -> dict | None:
        for m in self.data.get("media", []):
            if m["id"] == media_id:
                return m
        return None

    def find_media_by_name(self, name_or_path: str) -> dict | None:
        """Find a media entry by id, file name, file stem or path."""
        n = str(name_or_path)
        for m in self.data.get("media", []):
            p = Path(m["path"])
            if (m["id"] == n or p.name == n or p.stem == n
                    or p == Path(n).expanduser().resolve()):
                return m
        return None

    def media_entry_or_error(self, name_or_id: str) -> dict:
        m = self.find_media_by_name(name_or_id)
        if m is None:
            raise ProjectError(
                f"Unknown media {name_or_id!r}. Imported media: "
                + (", ".join(m["id"] for m in self.data.get("media", [])) or "(none)"),
                hint="Run `vibe import <file>` first.")
        if not Path(m["path"]).is_file():
            raise MediaError(f"Media file disappeared: {m['path']}")
        return m

    def _next_media_id(self) -> str:
        n = len(self.data.get("media", [])) + 1
        existing = {m["id"] for m in self.data.get("media", [])}
        while f"media_{n:02d}" in existing:
            n += 1
        return f"media_{n:02d}"

    # ------------------------------------------------------------- tracks

    def track(self, name: str) -> dict | None:
        for kind in ("video", "audio", "graphics"):
            for t in self.data["tracks"].get(kind, []):
                if t["name"].lower() == name.lower():
                    return t
        return None

    def track_of_kind(self, name: str) -> tuple[str, dict] | None:
        for kind in ("video", "audio", "graphics"):
            for t in self.data["tracks"].get(kind, []):
                if t["name"].lower() == name.lower():
                    return kind, t
        return None

    def ensure_track(self, name: str, kind: str | None = None) -> dict:
        """Find or create a track. kind inferred from name prefix by default."""
        found = self.track(name)
        if found:
            return found
        if kind is None:
            first = name[:1].upper()
            kind = {"V": "video", "A": "audio", "G": "graphics"}.get(first, "video")
        if kind not in ("video", "audio", "graphics"):
            raise ProjectError(f"Invalid track kind {kind!r} (video|audio|graphics).")
        t = {"name": name, "clips": []}
        self.data["tracks"][kind].append(t)
        return t

    def next_clip_id(self) -> str:
        n = 1
        existing = set()
        for kind in ("video", "audio", "graphics"):
            for t in self.data["tracks"][kind]:
                for c in t["clips"]:
                    existing.add(c["id"])
        while f"clip_{n:02d}" in existing:
            n += 1
        return f"clip_{n:02d}"

    def all_clips(self) -> list[dict]:
        out = []
        for kind in ("video", "audio", "graphics"):
            for t in self.data["tracks"][kind]:
                for c in t["clips"]:
                    out.append(c)
        return out

    def get_clip(self, clip_id: str) -> dict:
        for c in self.all_clips():
            if c["id"] == clip_id:
                return c
        raise ProjectError(
            f"Unknown clip {clip_id!r}.",
            hint="Run `vibe timeline list` to see clip ids.")

    def find_clip(self, clip_id: str) -> dict | None:
        for c in all_clips_in(self.data):
            if c["id"] == clip_id:
                return c
        return None

    def record_history(self, action: str, detail: dict | None = None) -> None:
        self.data.setdefault("history", []).append(
            {"at": _now(), "action": action, "detail": detail or {}})


def all_clips_in(data: dict) -> list[dict]:
    out = []
    for kind in ("video", "audio", "graphics"):
        for t in data["tracks"][kind]:
            out.extend(t["clips"])
    return out


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _deep_merge(base: dict, override: dict) -> None:
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
