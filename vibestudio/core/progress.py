"""Progress reporting: terminal progress bar + structured logging.

Used by FFmpeg stage runs (percent from `-progress`) and by the frame
pipeline of the motion engine (frames rendered / total).
"""

from __future__ import annotations

import sys
import time
from typing import Callable

from vibestudio.core.logs import get_logger

log = get_logger("vibestudio.progress")


class Progress:
    """A single task progress. Renders `label  [####....] 42%  (eta)` on tty."""

    def __init__(self, label: str, total: float | None = None, enabled: bool = True):
        self.label = label
        self.total = total
        self.value = 0.0
        self.enabled = enabled and sys.stderr.isatty()
        self._last_render = 0.0
        self._start = time.monotonic()
        self._done = False
        self.sub: Callable[[str], None] | None = None  # current sub-task note

    def update(self, value: float | None = None, delta: float = 0.0) -> None:
        if value is not None:
            self.value = value
        else:
            self.value += delta
        if self.total:
            self.value = min(self.value, self.total)
        self._render()

    def _render(self) -> None:
        now = time.monotonic()
        if not self.enabled:
            return
        if now - self._last_render < 0.2 and not self._done:
            return
        self._last_render = now
        elapsed = now - self._start
        pct = (self.value / self.total * 100) if self.total else 0.0
        eta = ""
        if self.total and self.value > 0.5:
            remaining = (self.total - self.value) / self.value * elapsed
            eta = f" eta {int(remaining):02d}:{int(remaining) % 60:02d}"
        bar_w = 24
        filled = int(bar_w * min(1.0, self.value / self.total)) if self.total else 0
        bar = "#" * filled + "." * (bar_w - filled)
        note = f"  [{self.sub('')}]" if self.sub else ""
        sys.stderr.write(f"\r{self.label} [{bar}] {pct:5.1f}%{eta}{note}   ")
        sys.stderr.flush()

    def finish(self, note: str = "") -> None:
        self._done = True
        elapsed = time.monotonic() - self._start
        if self.enabled:
            sys.stderr.write(f"\r{self.label} " + " " * 60 + "\r")
        log.info(f"{self.label} done in {elapsed:.1f}s{' - ' + note if note else ''}")


class MultiStageProgress:
    """Tracks overall progress across weighted render stages."""

    def __init__(self, stages: list[tuple[str, float]], enabled: bool = True):
        self.stages = stages
        self.weights = [w for _, w in stages]
        self.total_weight = sum(self.weights) or 1.0
        self.current_index = -1
        self.current_progress: Progress | None = None
        self.enabled = enabled

    def start_stage(self, index: int, note: str = "") -> None:
        self.finish_stage()
        self.current_index = index
        name, weight = self.stages[index]
        self.current_progress = Progress(f"[{index + 1}/{len(self.stages)}] {name}",
                                         total=weight, enabled=self.enabled)

    def update_stage(self, fraction: float) -> None:
        if self.current_progress:
            self.current_progress.update(value=self.current_progress.total * min(1.0, fraction))

    def finish_stage(self) -> None:
        if self.current_progress:
            self.current_progress.finish()
            self.current_progress = None

    def finish_all(self) -> None:
        self.finish_stage()
