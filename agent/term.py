"""How `./ft` writes to a terminal: colour, status marks and aligned tables, standard library only.

Colour follows the usual rules (no-color.org, clig.dev): only when the stream is a terminal, never under NO_COLOR or
TERM=dumb, always under FORCE_COLOR. Output that goes to a pipe or a file, which is what an agent reads, stays plain
and keeps its old shape: tables and marks are a terminal's only. The marks fall back to ASCII when the stream cannot
encode them.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from typing import IO

CODES = {"bold": "1", "dim": "2", "under": "4", "red": "31", "green": "32", "yellow": "33", "blue": "34", "cyan": "36",
         "muted": "38;5;244"}


def enabled(stream: IO[str] | None = None) -> bool:
    """Whether `stream` (stdout by default) takes colour and terminal-only layout."""
    stream = stream or sys.stdout
    if os.environ.get("FORCE_COLOR"):
        return True
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def paint(text: str, *styles: str, stream: IO[str] | None = None) -> str:
    if not styles or not enabled(stream):
        return text
    return f"\x1b[{';'.join(CODES[style] for style in styles)}m{text}\x1b[0m"


def _encodable(text: str, stream: IO[str] | None) -> bool:
    try:
        text.encode(getattr(stream or sys.stdout, "encoding", None) or "utf-8")
    except (UnicodeEncodeError, LookupError):
        return False
    return True


MARKS = {"ok": ("✓", "v", "green"), "fail": ("✗", "x", "red"), "warn": ("!", "!", "yellow"), "wait": ("…", "-", "muted"),
         "dot": ("•", "*", "muted")}


def mark(kind: str, stream: IO[str] | None = None) -> str:
    """A status mark (✓ ✗ ! … •) in its colour, or ASCII where the stream cannot write it."""
    glyph, ascii_glyph, colour = MARKS[kind]
    return paint(glyph if _encodable(glyph, stream) else ascii_glyph, colour, stream=stream)


def width(text: str) -> int:
    """Terminal columns `text` takes: Hangul and other wide characters take two."""
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text
               if not unicodedata.combining(char))


def fit(text: str, columns: int) -> str:
    """`text` cut to `columns` with an ellipsis."""
    if width(text) <= columns:
        return text
    out, used = "", 0
    for char in text:
        step = width(char)
        if used + step > columns - 1:
            break
        out, used = out + char, used + step
    return out.rstrip() + "…"


def table(headers: list[str], rows: list[list[str]], *, right: set[int] = frozenset(), styles: dict[int, tuple[str, ...]] | None = None,
          stream: IO[str] | None = None, max_width: int | None = None) -> str:
    """Columns two spaces apart under a dim underlined header (GitHub CLI's look). The last column is cut to fit the
    terminal; `right` columns are right-aligned (numbers); `styles` colours a column's cells."""
    styles = styles or {}
    widths = [max([width(headers[i])] + [width(row[i]) for row in rows]) for i in range(len(headers))]
    if max_width:
        fixed = sum(widths[:-1]) + 2 * (len(widths) - 1)
        widths[-1] = max(8, min(widths[-1], max_width - fixed))

    def line(cells: list[str], header: bool) -> str:
        out = []
        for i, cell in enumerate(cells):
            cell = fit(cell, widths[i]) if i == len(cells) - 1 else cell
            pad = " " * (widths[i] - width(cell))
            text = pad + cell if i in right else cell + (pad if i < len(cells) - 1 else "")
            out.append(paint(text, "dim", "under", stream=stream) if header else paint(text, *styles.get(i, ()), stream=stream))
        return "  ".join(out)

    return "\n".join([line(headers, True)] + [line(row, False) for row in rows])


def hint(text: str, stream: IO[str] | None = None) -> str:
    """The next command to run, quiet under the output (clig.dev: suggest what to do next)."""
    return paint(text, "muted", stream=stream)
