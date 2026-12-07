"""VibeStudio CLI - the unified `vibe` command.

Global behavior:
- every subcommand supports --help
- errors map to meaningful exit codes (see core.errors)
- --verbose / --quiet / --json control output
"""

from __future__ import annotations

import argparse
import sys

from vibestudio import __version__
from vibestudio.core.errors import (VibeError, UsageError, EXIT_USAGE,
                                    EXIT_OK)
from vibestudio.core.logs import setup_logging, get_logger

log = get_logger("vibestudio.cli")


class _Parser(argparse.ArgumentParser):
    """argparse that raises instead of exiting, so we control exit codes."""

    def error(self, message):  # pragma: no cover - argparse plumbing
        raise UsageError(f"{self.prog}: {message}",
                         hint=f"Run `vibe {self.prog.split()[-1]} --help` for usage.")

    def exit(self, status=0, message=None):  # pragma: no cover
        if status:
            raise UsageError((message or f"exit {status}").strip())
        raise SystemExit(0)


def build_parser() -> argparse.ArgumentParser:
    root = _Parser(prog="vibe",
                   description="VibeStudio - autonomous video, motion graphics "
                               "and image editing from the command line.")
    root.add_argument("--version", action="version",
                      version=f"vibestudio {__version__}")
    root.add_argument("--verbose", "-v", action="store_true",
                      help="debug logging to stderr")
    root.add_argument("--quiet", "-q", action="store_true", help="errors only")
    root.add_argument("--json", action="store_true",
                      help="machine-readable JSON output where supported")
    root.add_argument("--project", "-p", default=None,
                      help="path to a project directory or project.json "
                           "(default: search cwd upward)")

    sub = root.add_subparsers(dest="cmd", required=True)

    from vibestudio.cli.cmd_project import register as reg_project
    from vibestudio.cli.cmd_media import register as reg_media
    from vibestudio.cli.cmd_timeline import register as reg_timeline
    from vibestudio.cli.cmd_video import register as reg_video
    from vibestudio.cli.cmd_motion import register as reg_motion
    from vibestudio.cli.cmd_image import register as reg_image
    from vibestudio.cli.cmd_render import register as reg_render
    from vibestudio.cli.cmd_presets import register as reg_presets
    from vibestudio.cli.cmd_agent import register as reg_agent
    from vibestudio.cli.cmd_doctor import register as reg_doctor
    from vibestudio.cli.cmd_sound import register as reg_sound
    from vibestudio.cli.cmd_vector import register as reg_vector
    from vibestudio.cli.cmd_light import register as reg_light
    from vibestudio.cli.cmd_layout import register as reg_layout
    from vibestudio.cli.cmd_encode import register as reg_encode
    from vibestudio.cli.cmd_bridge import register as reg_bridge

    reg_project(sub)
    reg_media(sub)
    reg_timeline(sub)
    reg_video(sub)
    reg_motion(sub)
    reg_image(sub)
    reg_render(sub)
    reg_presets(sub)
    reg_agent(sub)
    reg_doctor(sub)
    reg_sound(sub)
    reg_vector(sub)
    reg_light(sub)
    reg_layout(sub)
    reg_encode(sub)
    reg_bridge(sub)
    return root


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # hidden internal command for background jobs
    if argv and argv[0] == "--internal-run-job":
        from vibestudio.cli.cmd_render import run_background_job
        return run_background_job(argv[1])

    root = build_parser()
    try:
        args = root.parse_args(argv)
    except UsageError as e:
        print(f"Error: {e.user_message()}", file=sys.stderr)
        return e.exit_code
    except SystemExit:
        return 0

    setup_logging(verbose=args.verbose, quiet=args.quiet)
    try:
        rc = args.func(args)
        return int(rc or EXIT_OK)
    except VibeError as e:
        log.debug("command failed", exc_info=True)
        print(f"Error: {e.user_message()}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print("\nCancelled by user.", file=sys.stderr)
        return 4
    except BrokenPipeError:
        return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
