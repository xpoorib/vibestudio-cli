"""VibeStudio exception hierarchy and CLI exit codes.

Every user-facing failure maps to one of these exceptions so the CLI can
print a meaningful error message and return a proper exit code.
Never swallow failures: if an operation did not execute, raise.
"""

from __future__ import annotations

# Process exit codes (stable contract for scripting/automation).
EXIT_OK = 0
EXIT_ERROR = 1          # generic operation failure
EXIT_USAGE = 2          # invalid arguments (argparse convention)
EXIT_DEPENDENCY = 3     # required external tool missing
EXIT_CANCELLED = 4      # user cancelled a long-running operation
EXIT_INPUT = 5          # invalid / corrupt input media or project
EXIT_EXISTS = 6         # refusing to overwrite existing files


class VibeError(Exception):
    """Base class for all VibeStudio errors."""

    exit_code = EXIT_ERROR
    hint = ""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        if hint:
            self.hint = hint

    def user_message(self) -> str:
        msg = str(self)
        if self.hint:
            msg += f"\nHint: {self.hint}"
        return msg


class UsageError(VibeError):
    """Invalid arguments or impossible parameter combinations."""
    exit_code = EXIT_USAGE


class DependencyError(VibeError):
    """A required external dependency (ffmpeg, ffprobe, font, ...) is missing."""
    exit_code = EXIT_DEPENDENCY


class CancelledError(VibeError):
    """The user cancelled a long-running operation (Ctrl+C)."""
    exit_code = EXIT_CANCELLED


class InputError(VibeError):
    """Input media or project file is missing, unreadable or corrupt."""
    exit_code = EXIT_INPUT


class MediaError(InputError):
    """Media-specific input error (corrupt video, unsupported format...)."""


class ProjectError(VibeError):
    """Project file invalid, missing or failed validation."""
    exit_code = EXIT_INPUT


class ExistsError(VibeError):
    """Refusing to overwrite an existing user file without --force."""
    exit_code = EXIT_EXISTS


class RenderError(VibeError):
    """A render/encode step failed."""
    exit_code = EXIT_ERROR
