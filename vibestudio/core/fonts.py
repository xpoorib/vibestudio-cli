"""Font resolution: bundled DejaVu fonts first, then system fonts."""

from __future__ import annotations

from pathlib import Path

from vibestudio.core.platforms import default_fonts_dirs

_ASSETS = Path(__file__).parent.parent / "assets" / "fonts"

_BUNDLED = {
    ("dejavu sans", False): _ASSETS / "DejaVuSans.ttf",
    ("dejavu sans", True): _ASSETS / "DejaVuSans-Bold.ttf",
    ("dejavu sans mono", False): _ASSETS / "DejaVuSansMono.ttf",
    ("dejavu sans mono", True): _ASSETS / "DejaVuSansMono-Bold.ttf",
}

_SYSTEM_HINTS = {
    "arial": ["arial.ttf", "Arial.ttf"],
    "calibri": ["calibri.ttf", "calibril.ttf"],
    "segoe ui": ["segoeui.ttf", "segoeuib.ttf"],
    "consolas": ["consola.ttf", "consolab.ttf"],
    "courier new": ["cour.ttf", "courbd.ttf"],
    "impact": ["impact.ttf"],
    "verdana": ["verdana.ttf", "verdanab.ttf"],
    "tahoma": ["tahoma.ttf", "tahomabd.ttf"],
    "georgia": ["georgia.ttf", "georgiab.ttf"],
    "times new roman": ["times.ttf", "timesbd.ttf"],
    "helvetica": ["Helvetica.ttc", "Arial.ttf", "DejaVuSans.ttf"],
}

_cache: dict[tuple[str, bool], Path] = {}


def resolve_font(name: str | None, bold: bool = False) -> Path:
    """Resolve a font family name to a TTF path. Always succeeds:
    falls back to bundled DejaVu Sans."""
    key = ((name or "").strip().lower(), bool(bold))
    if key in _cache:
        return _cache[key]
    n = key[0]
    path = None
    if n and (n, bold) in _BUNDLED:
        path = _BUNDLED[(n, bold)]
    elif n:
        hints = _SYSTEM_HINTS.get(n, [f"{n.replace(' ', '')}.ttf"])
        bold_hints = [h.replace(".ttf", "bd.ttf").replace(".ttc", "bd.ttc")
                      for h in hints]
        want = bold_hints + hints if bold else hints
        for d in default_fonts_dirs():
            for h in want:
                cand = Path(d) / h
                if cand.is_file():
                    path = cand
                    break
            if path:
                break
        if path is None and (n, False) in _BUNDLED:
            path = _BUNDLED[(n, False)]
    if path is None:
        path = _BUNDLED[("dejavu sans", bold)] if bold else _BUNDLED[("dejavu sans", False)]
    _cache[key] = path
    return path


def list_bundled_fonts() -> list[str]:
    return sorted({k[0] for k in _BUNDLED})
