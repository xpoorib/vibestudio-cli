"""CLI helpers: project discovery, output formatting, argument conversion."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from vibestudio.core.errors import UsageError, ProjectError
from vibestudio.core.project import Project


def find_project(path: str | None) -> Project:
    """Load the project: explicit path arg, --project flag, or cwd upward."""
    if path:
        return Project.load(path)
    cwd = Path.cwd()
    for d in (cwd, *cwd.parents):
        f = d / "project.json"
        if f.is_file():
            return Project.load(f)
    raise ProjectError(
        "No project found in this directory (or any parent).",
        hint="Run `vibe init <name>` or cd into a project folder, "
             "or pass --project <dir>.")


def output_json(data, pretty: bool = True) -> None:
    text = json.dumps(data, indent=2 if pretty else None, default=str)
    sys.stdout.write(text + "\n")


def print_table(rows: list[dict], columns: list[str], title: str = "") -> None:
    """Aligned ASCII table for human output."""
    if not rows:
        if title:
            print(title + " (empty)")
        return
    widths = {c: len(c) for c in columns}
    for r in rows:
        for c in columns:
            widths[c] = max(widths[c], len(str(r.get(c, ""))))
    line = "  ".join(c.ljust(widths[c]) for c in columns)
    if title:
        print(title)
    print(line)
    print("  ".join("-" * widths[c] for c in columns))
    for r in rows:
        print("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in columns))


def parse_range(value: str, duration: float, what: str = "range") -> tuple[float, float]:
    """Parse '--start 2 --end 12' style values into (a, b) with validation."""
    from vibestudio.core.utils import parse_time
    a = parse_time(value[0], what) if value[0] is not None else 0.0
    b = parse_time(value[1], what) if value[1] is not None else duration
    if b <= a:
        raise UsageError(f"{what}: end ({b}) must be greater than start ({a})")
    return a, b


def ok(message: str) -> None:
    print(message)


def warn(message: str) -> None:
    print(f"WARNING: {message}")
