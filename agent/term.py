"""How `./ft` writes to a terminal: colour, status marks and aligned tables, standard library only.

Colour follows the usual rules (no-color.org, clig.dev): only when the stream is a terminal, never under NO_COLOR or
TERM=dumb, always under FORCE_COLOR (but FORCE_COLOR=0 or false is off, as Node and chalk read it). Output that goes to a pipe or a file, which is what an agent reads, stays plain
and keeps its old shape: tables and marks are a terminal's only. The marks fall back to ASCII when the stream cannot
encode them.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from typing import IO

CODES = {"bold": "1", "dim": "2", "under": "4", "red": "31", "green": "32", "yellow": "33", "blue": "34", "cyan": "36",
         "muted": "38;5;244"}


def enabled(stream: IO[str] | None = None) -> bool:
    """Whether `stream` (stdout by default) takes colour and terminal-only layout."""
    stream = stream or sys.stdout
    forced = os.environ.get("FORCE_COLOR", "").strip().lower()
    if forced in ("0", "false"):
        return False
    if forced:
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


# argparse's own sentences (Python 3.9 to 3.13), said the way ./ft says everything else.
_ARG_ERRORS = (
    (re.compile(r"the following arguments are required: (.+)"), "빠진 값이 있어요: {0}."),
    (re.compile(r"unrecognized arguments: (.+)"), "모르는 옵션이에요: {0}."),
    (re.compile(r"argument (\S+): invalid choice: (\S+) \(choose from (.+)\)"), "{0} 에는 {2} 가운데 하나를 써요({1}는 없어요)."),
    (re.compile(r"argument (\S+): invalid (?:int|float) value: (.+)"), "{0} 에는 숫자를 써요({1}는 숫자가 아니에요)."),
    (re.compile(r"argument (\S+): expected one argument"), "{0} 뒤에 값이 필요해요."),
)


def argument_error(message: str) -> str:
    for pattern, sentence in _ARG_ERRORS:
        found = pattern.fullmatch(message.strip())
        if found:
            return sentence.format(*found.groups())
    return message


# argparse's headings in `-h` output (Python 3.9 says "optional arguments", 3.10 and later "options").
_HEADINGS = (("usage: ", "쓰는 법: "), ("positional arguments:", "값:"), ("optional arguments:", "옵션:"),
             ("options:", "옵션:"))


class Parser(argparse.ArgumentParser):
    """argparse whose mistakes read like the rest of ./ft: the problem, how the command is written, the next step.
    Subcommand parsers are made from the same class, and `-h` speaks Korean too."""

    def __init__(self, *args, **kwargs):
        kwargs["add_help"] = False
        super().__init__(*args, **kwargs)
        self.add_argument("-h", "--help", action="help", default=argparse.SUPPRESS, help="이 도움말을 보여 줘요")

    def format_usage(self) -> str:
        text = super().format_usage()
        return text.replace("usage: ", "쓰는 법: ", 1)

    def format_help(self) -> str:
        text = super().format_help()
        for english, korean in _HEADINGS:
            text = text.replace(english, korean, 1)
        return text

    def parse_args(self, args=None, namespace=None):  # type: ignore[override]
        """An unknown option is reported with the subcommand's own usage (`./ft list --x` shows `./ft list`)."""
        parsed, extra = self.parse_known_args(args, namespace)
        if extra:
            commands = next((action for action in self._actions if isinstance(action, argparse._SubParsersAction)), None)
            chosen = commands.choices.get(getattr(parsed, commands.dest, None)) if commands else None
            (chosen or self).error(f"unrecognized arguments: {' '.join(extra)}")
        return parsed

    def error(self, message: str):  # type: ignore[override]
        usage = " ".join(self.format_usage().split(":", 1)[-1].split())
        stream = sys.stderr
        tty = enabled(stream)
        indent = "  " if tty else ""  # the same layout as agent/reach.py: indented and quiet on a terminal only
        lines = [f"{mark('fail', stream)} {argument_error(message)}" if tty else argument_error(message),
                 f"{indent}쓰는 법: {usage}",
                 f"{indent}{hint('다음:', stream)} ./ft help 로 명령과 예를 확인해 주세요."]
        self.exit(2, "\n".join(lines) + "\n")
