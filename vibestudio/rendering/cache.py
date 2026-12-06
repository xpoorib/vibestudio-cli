"""Render stage cache: content-addressed storage for intermediate files.

Every stage (clip preprocessing, track assembly, composition) is identified
by a stable hash of its full spec + the content hashes of its inputs + the
ffmpeg version. Identical work is never done twice.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from vibestudio.core.logs import get_logger
from vibestudio.core.utils import content_hash, dict_hash
from vibestudio.core.ffmpeg import ffmpeg_version

log = get_logger("vibestudio.cache")


class StageCache:
    def __init__(self, root: str | Path, max_mb: int = 4096, enabled: bool = True):
        self.root = Path(root)
        self.max_bytes = max_mb * 1024 * 1024
        self.enabled = enabled
        if enabled:
            self.root.mkdir(parents=True, exist_ok=True)

    def _key(self, spec: dict, inputs: list[str]) -> str:
        input_hashes = [content_hash(i, quick_limit=2_000_000) for i in inputs]
        return dict_hash({"spec": spec, "inputs": input_hashes,
                          "ffmpeg": ffmpeg_version()})

    def get(self, spec: dict, inputs: list[str], ext: str) -> Path | None:
        if not self.enabled:
            return None
        key = self._key(spec, inputs)
        p = self.root / f"{key}.{ext}"
        if p.is_file() and p.stat().st_size > 0:
            log.debug("cache hit: %s", key[:10])
            return p
        return None

    def put(self, spec: dict, inputs: list[str], ext: str, produced: Path) -> Path:
        """Copy produced file into cache; returns cached path (or original if disabled)."""
        if not self.enabled:
            return produced
        key = self._key(spec, inputs)
        dst = self.root / f"{key}.{ext}"
        if not dst.is_file():
            try:
                shutil.copy2(produced, dst)
            except OSError as e:
                log.warning("cache write failed (%s); continuing without cache", e)
                return produced
        self._prune()
        return dst

    def key_file(self, spec: dict, inputs: list[str], ext: str) -> Path:
        key = self._key(spec, inputs)
        return self.root / f"{key}.{ext}"

    def _prune(self) -> None:
        try:
            files = sorted(self.root.glob("*.*"), key=lambda p: p.stat().st_mtime)
            total = sum(p.stat().st_size for p in files)
            if total <= self.max_bytes:
                return
            for p in files:
                if total <= self.max_bytes * 0.8:
                    break
                size = p.stat().st_size
                try:
                    p.unlink()
                    total -= size
                    log.debug("pruned cache file %s", p.name)
                except OSError:
                    pass
        except OSError:
            pass

    def stats(self) -> dict:
        files = list(self.root.glob("*.*")) if self.root.is_dir() else []
        total = sum(p.stat().st_size for p in files)
        return {"files": len(files), "bytes": total}

    def clear(self) -> int:
        n = 0
        if self.root.is_dir():
            for p in list(self.root.glob("*.*")):
                try:
                    p.unlink()
                    n += 1
                except OSError:
                    pass
        return n
