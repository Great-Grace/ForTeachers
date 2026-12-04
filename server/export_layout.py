"""What the three exporters (Word, 한글, PDF) share when they read the export items: one walk over the item list that
groups it into layout blocks, and the format-neutral values around it (colours, the export date, table and choice
widths, the plain-math pieces of text outside $...$).

Each exporter turns a block into its own markup; none of them groups items itself. This module reads items only
(server.export_items) and never imports the code that builds them.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from server.export_items import (
    CHIP_KINDS,
    QUESTION_STYLES,
    AnswerTable,
    Choices,
    DataTable,
    Figure,
    Item,
    Para,
    Run,
    Section,
)
from server.plain_math import segments

# Design colours of docs/product/TYPESETTING_SPEC.md v3 as bare hex: Word writes them as they are, 한글 with a '#'.
PALETTE = {
    "ACCENT": "1F7A6D", "TINT": "E9F2F0", "RULE_TINT": "A5CAC5",
    "INK": "231F20", "GRAY_CHIP": "E6E4DF", "TEACHER_FILL": "F4F4F2", "ICON": "4A4A4A",
    "DOTTED": "7B7979",  # ink at 60%
    "PANEL": "F7F6F3", "HAIR": "DEDED7", "BRAND": "303832",  # question panel, condition hairline, brand ink
    "STATUS_FILL": "FAF1DA", "STATUS_TEXT": "76531B",  # preview status chip
    "DATA_RULE": "595959",  # thin table rules (the PDF uses the ink colour lightened by 30%)
    "DATA_HEADER": "F2F2F2",
}


def colours(*names: str, prefix: str = "") -> tuple[str, ...]:
    """The named palette colours, in order, each with the prefix its format writes before the hex digits."""
    return tuple(prefix + PALETTE[name] for name in names)


def today() -> str:
    """The export date in Korea, as printed in the head (2026. 10. 24.)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    return f"{now.year}. {now.month}. {now.day}."


def split_label(para: Para) -> tuple[str, list[Run]]:
    """A labelled paragraph's label text (from its first run) and the remaining runs."""
    first, *rest = para.runs
    return first.text.strip(), rest


# -- layout blocks ------------------------------------------------------------


@dataclass(frozen=True)
class Question:
    """The question of one problem: its paragraphs and choices, and what the page set beside the text (F7)."""
    parts: list[Para | Choices]
    side: list[Figure | DataTable]


@dataclass(frozen=True)
class Callout:
    """A chip paragraph with the boxed paragraphs after it (a caution and its wrong example)."""
    paras: list[Para]


@dataclass(frozen=True)
class FigureRow:
    """Figures drawn together: the consecutive figures of one problem, or one explanation stage on its own."""
    figures: list[Figure]


type Block = Question | Callout | FigureRow | Section | AnswerTable | DataTable | Para


def callout_groups(items: list[Item]) -> list[Item | list[Para]]:
    """Group each chip paragraph with the boxed paragraphs after it (a caution and its wrong example)."""
    out: list[Item | list[Para]] = []
    for item in items:
        if isinstance(item, Para) and item.box is not None:
            if item.kind in CHIP_KINDS or not (out and isinstance(out[-1], list)):
                out.append([item])
            else:
                out[-1].append(item)
        else:
            out.append(item)
    return out


def _question_part(entry: object) -> bool:
    return isinstance(entry, Choices) or (isinstance(entry, Para) and entry.style in QUESTION_STYLES)


def _beside(entry: object) -> bool:
    return isinstance(entry, Figure | DataTable) and entry.placement == "right"


def _with_questions(entries: list[Item | list[Para]]) -> Iterator[Item | list[Para] | Question]:
    """The parts of each question gathered into one Question, with what follows them placed "right"."""
    question: list[Para | Choices] = []
    side: list[Figure | DataTable] = []
    for entry in entries:
        if _question_part(entry):
            question.append(entry)
        elif question and _beside(entry):
            side.append(entry)
        else:
            if question:
                yield Question(question, side)
                question, side = [], []
            yield entry
    if question:
        yield Question(question, side)


def _with_rows(blocks: Iterator, wait_for_question: bool) -> Iterator:
    """Consecutive figures gathered into one FigureRow; a solo figure is a row of its own."""
    row: list[Figure] = []
    for block in blocks:
        if isinstance(block, Figure) and not block.solo:
            row.append(block)
            continue
        if row and not (wait_for_question and isinstance(block, Question)):
            yield FigureRow(row)
            row = []
        yield FigureRow([block]) if isinstance(block, Figure) else block
    if row:
        yield FigureRow(row)


def layout_blocks(items: list[Item], rows_wait_for_question: bool = False) -> Iterator[Block]:
    """The item list as the blocks a page is made of, in document order.

    The parts of a question are gathered into one Question, together with the figures and tables placed "right" that
    follow them. Consecutive figures become one FigureRow; a solo figure (an explanation stage) is a row of its own.
    Boxed paragraphs become Callouts. Sections, tables and the other paragraphs pass through as they are.

    rows_wait_for_question keeps the order the PDF export has always had for a figure row followed straight by
    question parts: the row comes after that question, not before it. worksheet_items never builds such a list (a
    problem head always stands between a figure and the next question), so the two orders differ only for item
    lists made by hand.
    """
    for block in _with_rows(_with_questions(callout_groups(items)), rows_wait_for_question):
        yield Callout(block) if isinstance(block, list) else block


def split_at_choices(parts: list[Para | Choices]) -> tuple[list[Para | Choices], list[Para | Choices]]:
    """The question text that side items sit beside, and the rest from the first choice row on (below them)."""
    first_choice = next((i for i, part in enumerate(parts) if isinstance(part, Choices)), len(parts))
    return parts[:first_choice], parts[first_choice:]


# -- widths -------------------------------------------------------------------

SIDE_MAX_TABLE_MM = 50.0


def option_width(runs: list[Run]) -> int:
    return sum(len(run.text) // 2 if run.formula else len(run.text) for run in runs)


def choice_columns(options: list[list[Run]]) -> int:
    """Columns of the choice grid: all options in a row when each is short, else two columns, else one."""
    widths = [option_width(option) for option in options]
    columns = len(options) if max(widths, default=0) <= 12 else 1 if max(widths) > 28 else 2
    return max(1, min(columns, len(options)))


def data_table_widths(table: DataTable) -> list[float]:
    """Column widths in mm from the longest cell text of each column (the PDF sizes columns to their content)."""
    count = len(table.rows[0])
    return [min(30.0, max(9.0, 2.0 * max((option_width(row[c]) for row in table.rows if c < len(row)), default=0)
                          + 5.0)) for c in range(count)]


def side_table_widths(table: DataTable) -> list[float]:
    widths = data_table_widths(table)
    total = sum(widths)
    return widths if total <= SIDE_MAX_TABLE_MM else [w * SIDE_MAX_TABLE_MM / total for w in widths]


def side_widths(side: list[Figure | DataTable]) -> list[list[float]]:
    """The widths in mm of each item beside a question: a table's columns, or the one width of a figure."""
    return [side_table_widths(item) if isinstance(item, DataTable) else [item.width_mm] for item in side]


# -- plain math ---------------------------------------------------------------


@dataclass(frozen=True)
class Piece:
    """A stretch of text outside $...$ after the typographic pass of plain_math. A math piece is set in the serif
    math face: single letters italic, digits and signs upright, an exponent raised."""
    text: str
    math: bool = False
    italic: bool = False
    sup: bool = False


def _letters(text: str, sup: bool = False) -> Iterator[Piece]:
    for chunk in re.findall(r"[a-z]|[^a-z]+", text):
        yield Piece(chunk, math=True, italic=chunk.isalpha(), sup=sup)


def plain_pieces(text: str) -> Iterator[Piece]:
    """Text outside $...$ as pieces: words as they are, and math written as plain text (minus signs, variables,
    powers and roots) letter by letter."""
    for kind, value in segments(text):
        if kind == "text":
            yield Piece(value)
        elif root := re.fullmatch(r"sqrt\((.+)\)", value):
            yield Piece("√", math=True)
            yield from _letters(root.group(1))
        elif power := re.fullmatch(r"(.+?)\^\(?([^()]+)\)?", value):
            yield from _letters(power.group(1))
            yield from _letters(power.group(2), sup=True)
        else:
            yield from _letters(value)
