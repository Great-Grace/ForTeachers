"""Quick answer rows for formats without Typst's measure(): 5 pairs per row, a long answer takes following slots.

Mirrors quick-answers() in pdf_template.typ (docs/product/TYPESETTING_SPEC.md §4). Widths are estimated from the
characters, which is enough to decide how many slots an answer needs.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from server.export_document import ANSWERS_PER_ROW, AnswerTable, Run, plain_formula

COLUMN_MM = 86.5
SLOT_MM = COLUMN_MM / ANSWERS_PER_ROW
NUMBER_MM = SLOT_MM * 0.32  # the answer follows its number closely; the gap is on its right
ANSWER_MM = SLOT_MM - NUMBER_MM
PAD_MM = 1.2  # clear space on each side of an answer
PT_MM = 25.4 / 72
FRACTION = re.compile(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}")


@dataclass(frozen=True)
class Pair:
    number: str
    runs: list[Run]
    slots: int  # slots this pair takes: the number cell plus 2 * slots - 1 answer columns


@dataclass(frozen=True)
class Filler:
    slots: int  # empty slots closing a row


type Row = list[Pair | Filler]


def text_width_mm(text: str, size_pt: float) -> float:
    ems = sum(1.0 if ord(ch) >= 0x1100 else 0.3 if ch == " " else 0.56 for ch in text)
    return ems * size_pt * PT_MM


def answer_width_mm(runs: list[Run], size_pt: float = 8.5) -> float:
    width = 0.0
    for run in runs:
        if run.formula:  # an inline fraction is as wide as its wider part
            flat = FRACTION.sub(lambda m: max(m.group(1), m.group(2), key=len), run.text)
            width += text_width_mm(plain_formula(flat), size_pt)
        else:
            width += text_width_mm(run.text, size_pt)
    return width


def pack(table: AnswerTable) -> list[Row]:
    rows: list[Row] = []
    current: Row = []
    used = 0
    for number, runs in (pair for row in table.rows for pair in row):
        if not number:  # a subject's name (수능 electives) opens a row of its own
            if current:
                rows.append([*current, Filler(ANSWERS_PER_ROW - used)])
                current, used = [], 0
            rows.append([Pair(number, runs, ANSWERS_PER_ROW)])
            continue
        natural = answer_width_mm(runs) + 2 * PAD_MM
        slots = min(ANSWERS_PER_ROW, 1 + math.ceil(max(0.0, (natural - ANSWER_MM) / SLOT_MM)))
        if used + slots > ANSWERS_PER_ROW:
            rows.append([*current, Filler(ANSWERS_PER_ROW - used)])
            current, used = [], 0
        current.append(Pair(number, runs, slots))
        used += slots
        if used == ANSWERS_PER_ROW:
            rows.append(current)
            current, used = [], 0
    if current:
        rows.append([*current, Filler(ANSWERS_PER_ROW - used)])
    return rows
