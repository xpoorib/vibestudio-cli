"""FFmpeg / FFprobe tool discovery and subprocess execution.

- Discovery order: VIBESTUDIO_FFMPEG / VIBESTUDIO_FFPROBE env vars, PATH,
  imageio-ffmpeg's bundled static binary (ffmpeg only), user tool dir.
- Execution: streaming subprocess with real progress parsing
  (`-progress pipe:1 -nostats`), full stderr capture, graceful Ctrl+C
  cancellation (SIGTERM then SIGKILL), and meaningful error messages.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from vibestudio.core.errors import DependencyError, CancelledError, RenderError
from vibestudio.core.logs import get_logger
from vibestudio.core.platforms import user_bin_dir

log = get_logger("vibestudio.ffmpeg")

_detected: dict[str, str] = {}


def find_tool(name: str, env_var: str, imageio_fallback: bool = False) -> str | None:
    """Locate an external binary. Cached per process."""
    if name in _detected:
        return _detected[name]
    cand = os.environ.get(env_var)
    if cand and Path(cand).is_file():
        _detected[name] = cand
        return cand
    on_path = shutil.which(name)
    if on_path:
        _detected[name] = on_path
        return on_path
    local = user_bin_dir() / name
    if local.is_file():
        _detected[name] = str(local)
        return str(local)
    if imageio_fallback:
        try:
            import imageio_ffmpeg
            p = imageio_ffmpeg.get_ffmpeg_exe()
            if p:
                _detected[name] = p
                return p
        except Exception:  # pragma: no cover - imageio missing/broken
            pass
    return None


def require_tool(name: str, env_var: str, imageio_fallback: bool = False,
                 purpose: str = "") -> str:
    p = find_tool(name, env_var, imageio_fallback)
    if not p:
        hint = (f"Set {env_var} to the binary path, or install FFmpeg on PATH "
                f"(winget install Gyan.FFmpeg on Windows).")
        if not imageio_fallback:
            hint += (" VibeStudio can download a static ffprobe into its cache - "
                     "see INSTALL.md, section 'ffprobe'.")
        raise DependencyError(
            f"Required tool '{name}' not found{(' for ' + purpose) if purpose else ''}.",
            hint=hint)
    return p


def ffmpeg_binary() -> str:
    return require_tool("ffmpeg", "VIBESTUDIO_FFMPEG", imageio_fallback=True,
                        purpose="all video/audio processing")


def ffprobe_binary() -> str | None:
    return find_tool("ffprobe", "VIBESTUDIO_FFPROBE")


def ffmpeg_version(binary: str | None = None) -> str:
    binary = binary or ffmpeg_binary()
    try:
        out = subprocess.run([binary, "-hide_banner", "-version"],
                             capture_output=True, text=True, timeout=30)
        first = (out.stdout or out.stderr).splitlines()[0] if (out.stdout or out.stderr) else "?"
        return first.strip()
    except Exception as e:  # pragma: no cover
        return f"unknown ({e})"


@dataclass
class FFMpegProgress:
    """Parsed `-progress pipe:1` output."""
    frame: int = 0
    fps: float = 0.0
    out_time_us: float = -1.0
    speed: float = 0.0
    total_duration: float = 0.0

    @property
    def fraction(self) -> float:
        if self.total_duration > 0 and self.out_time_us >= 0:
            return min(1.0, self.out_time_us / self.total_duration)
        return 0.0


@dataclass
class RunResult:
    returncode: int
    command: list[str]
    stderr_tail: str = ""
    stderr_file: str = ""
    duration_s: float = 0.0
    cancelled: bool = False


class FFmpegRunner:
    """Executes FFmpeg commands with progress and cancellation support."""

    def __init__(self, binary: str | None = None):
        self.binary = binary or ffmpeg_binary()

    def _cap_output(self, capture: bool):
        return subprocess.PIPE if capture else subprocess.DEVNULL

    def run(self, args: list[str], *, progress=None, total_duration: float = 0.0,
            capture_progress: bool = True, log_stderr: bool = True,
            keep_stderr_file: str | None = None, inputs: list[str] | None = None,
            ) -> RunResult:
        """Run `ffmpeg <args>`. `args` must NOT contain the binary name.

        inputs: media files being read (used to verify they exist first).
        progress: callback(fraction 0..1, FFMpegProgress) - requires `-progress`.
        """
        from vibestudio.core.utils import is_ffmpeg_compatible_name
        for f in (inputs or []):
            if not Path(f).is_file():
                raise RenderError(f"Input file missing: {f}")
            if not is_ffmpeg_compatible_name(f):
                raise RenderError(
                    f"Input path contains a quote character which ffmpeg cannot "
                    f"handle: {f}. Rename the file.")

        cmd = [self.binary, "-hide_banner", "-y", "-loglevel", "error"]
        if progress is not None and capture_progress:
            cmd += ["-nostats", "-progress", "pipe:1"]
        cmd += args
        log.debug("run: %s", " ".join(cmd))

        stderr_lines: list[str] = []
        started = time.monotonic()
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE if capture_progress else subprocess.DEVNULL,
            stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
        )

        prog = FFMpegProgress(total_duration=total_duration)
        stderr_tail = ""

        def read_stderr() -> None:
            assert proc.stderr
            for line in proc.stderr:
                line = line.rstrip()
                if line:
                    stderr_lines.append(line)
                    if log_stderr:
                        log.debug("ffmpeg: %s", line)

        t = threading.Thread(target=read_stderr, daemon=True)
        t.start()

        cancelled = False
        try:
            if capture_progress and proc.stdout:
                for line in proc.stdout:
                    _parse_progress_line(line, prog)
                    if progress is not None:
                        progress(prog.fraction, prog)
            returncode = proc.wait()
        except KeyboardInterrupt:
            cancelled = True
            self._terminate(proc)
            returncode = proc.wait()
            raise CancelledError("Operation cancelled by user (Ctrl+C).")
        finally:
            t.join(timeout=5)

        tail = "\n".join(stderr_lines[-30:])
        if keep_stderr_file and stderr_lines:
            Path(keep_stderr_file).parent.mkdir(parents=True, exist_ok=True)
            Path(keep_stderr_file).write_text("\n".join(stderr_lines), encoding="utf-8")

        result = RunResult(
            returncode=returncode, command=cmd, stderr_tail=tail,
            stderr_file=keep_stderr_file or "",
            duration_s=time.monotonic() - started, cancelled=cancelled,
        )
        if returncode != 0 and not cancelled:
            raise RenderError(
                f"ffmpeg failed (exit {returncode}).\nCommand: {' '.join(cmd)}\n"
                f"Last errors:\n{tail or '(no stderr captured)'}")
        return result

    @staticmethod
    def _terminate(proc: subprocess.Popen) -> None:
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _parse_progress_line(line: str, prog: FFMpegProgress) -> None:
    line = line.strip()
    if not line or "=" not in line:
        return
    key, _, value = line.partition("=")
    value = value.strip()
    try:
        if key == "frame":
            prog.frame = int(value)
        elif key == "fps":
            prog.fps = float(value)
        elif key == "out_time_us":
            prog.out_time_us = float(value) / 1e6
        elif key == "out_time":
            # fallback when out_time_us is absent
            if prog.out_time_us < 0:
                m = re.match(r"^-?(\d+):(\d+):(\d+\.\d+)$", value)
                if m:
                    prog.out_time_us = (int(m.group(1)) * 3600 + int(m.group(2)) * 60
                                        + float(m.group(3)))
        elif key == "speed":
            prog.speed = float(value.rstrip("x") or 0)
    except (ValueError, TypeError):
        pass


def filter_available(binary: str, filter_name: str) -> bool:
    """True if the ffmpeg build includes the named filter (capability probe)."""
    try:
        out = subprocess.run([binary, "-hide_banner", "-filters"],
                             capture_output=True, text=True, timeout=60)
        return re.search(rf"\s{re.escape(filter_name)}\s", out.stdout) is not None
    except Exception:
        return False


class Capabilities:
    """Cached feature detection for the active ffmpeg build."""

    _cache: dict[str, bool] = {}

    @classmethod
    def has(cls, filter_name: str) -> bool:
        if filter_name not in cls._cache:
            cls._cache[filter_name] = filter_available(ffmpeg_binary(), filter_name)
        return cls._cache[filter_name]

    @classmethod
    def refresh(cls) -> None:
        cls._cache.clear()
