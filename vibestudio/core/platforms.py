"""Platform & path helpers. VibeStudio is developed for Windows 11 but works
anywhere Python 3.10+ and FFmpeg run (Linux/macOS supported for CI/testing)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
IS_MAC = sys.platform == "darwin"


def user_config_dir() -> Path:
    """Per-user config dir: %APPDATA%/VibeStudio on Windows, ~/.config/vibestudio else."""
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "VibeStudio"
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg) / "vibestudio"


def user_cache_dir() -> Path:
    """Per-user cache dir (tool installs, shared caches)."""
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "VibeStudio" / "cache"
    xdg = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(xdg) / "vibestudio"


def user_bin_dir() -> Path:
    """Where VibeStudio looks for helper binaries it manages (e.g. ffprobe)."""
    return user_cache_dir() / "bin"


def default_fonts_dirs() -> list[Path]:
    """Common system font directories, ordered by likelihood."""
    if IS_WINDOWS:
        windir = os.environ.get("WINDIR", r"C:\Windows")
        return [Path(windir) / "Fonts"]
    if IS_MAC:
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"),
                Path.home() / "Library" / "Fonts"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
            Path.home() / ".fonts", Path("/usr/share/fonts/truetype")]


def pid_alive(pid: int) -> bool:
    """True if a process with this pid exists (cross-platform, no psutil)."""
    if pid <= 0:
        return False
    if IS_WINDOWS:
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok) and exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def terminate_pid(pid: int, force: bool = False) -> None:
    if IS_WINDOWS:
        cmd = ["taskkill", "/PID", str(pid)]
        if force:
            cmd.append("/F")
        subprocess.run(cmd, capture_output=True, check=False)
    else:
        import signal
        if force:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


def spawn_detached(cmd: list[str], log_path: Path, cwd: Path) -> int:
    """Start a fully detached background process (survives the CLI exit),
    stdout/stderr redirected to log_path. Returns the pid."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logf = log_path.open("ab")
    try:
        if IS_WINDOWS:
            DETACHED_PROCESS = 0x00000008
            CREATE_NEW_PROCESS_GROUP = 0x00000200
            p = subprocess.Popen(
                cmd, cwd=str(cwd), stdout=logf, stderr=logf,
                stdin=subprocess.DEVNULL,
                creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            )
        else:
            p = subprocess.Popen(cmd, cwd=str(cwd), stdout=logf, stderr=logf,
                                 stdin=subprocess.DEVNULL)
        return p.pid
    finally:
        logf.close()
