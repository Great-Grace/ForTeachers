"""What any Typst source needs and nothing else: a safe string literal and the font folders.

A leaf module, so the drawings (server/drawing_base.py, server/scene_drawing.py, server/diagrams.py) do not reach
back into the PDF exporter for them."""

from __future__ import annotations

import os
from pathlib import Path

FONTS = Path(__file__).with_name("fonts")


def string(text: str) -> str:
    """A Typst string literal (renders as plain text, never as markup)."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", " ")
    return f'"{escaped}"'


def font_paths() -> list[str]:
    """Bundled OFL fonts (server/fonts) plus FORTEACHERS_FONT_PATH folders, on top of system fonts."""
    configured = os.environ.get("FORTEACHERS_FONT_PATH", "")
    extra = [path for path in configured.split(os.pathsep) if path and Path(path).is_dir()]
    return [str(FONTS), *extra] if FONTS.is_dir() else extra
