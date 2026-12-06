"""Logging setup: console output + rotating log files inside projects."""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_CONSOLE_FORMAT = "%(message)s"


def setup_logging(verbose: bool = False, quiet: bool = False,
                  log_file: str | Path | None = None) -> logging.Logger:
    root = logging.getLogger("vibestudio")
    root.setLevel(logging.DEBUG)
    # Reset handlers (re-invocation in tests).
    for h in list(root.handlers):
        root.removeHandler(h)

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.DEBUG if verbose else (logging.WARNING if quiet else logging.INFO))
    console.setFormatter(logging.Formatter(_CONSOLE_FORMAT))
    root.addHandler(console)

    if log_file:
        p = Path(log_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            p, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter(_LOG_FORMAT))
        root.addHandler(fh)
    else:
        null = logging.NullHandler()
        root.addHandler(null)
    root.propagate = False
    return root


def add_debug_file_handler(log_file: str | Path) -> None:
    """Attach a DEBUG file handler to an already configured logger."""
    root = logging.getLogger("vibestudio")
    p = Path(log_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(
        p, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(_LOG_FORMAT))
    root.addHandler(fh)


def get_logger(name: str = "vibestudio") -> logging.Logger:
    return logging.getLogger(name)
