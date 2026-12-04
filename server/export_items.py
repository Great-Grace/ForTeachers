"""The items of the export layout: what server.export_document builds and every exporter reads.

They live apart from export_document so that a module which only reads items (the layout walker in
server.export_layout) does not import the code that builds them. export_document keeps every name importable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

type Edition = Literal["student", "teacher"]
type Style = Literal["title", "meta", "problem", "question", "question_display", "condition", "step", "body", "display",
                    "answer", "table_title"]
type Box = Literal["accent", "gray"] | None
# What a labelled paragraph is, for formats that draw labels as chips (PDF); None for plain paragraphs.
type Kind = Literal["concept", "mistake", "wrong", "check", "teacher"] | None


@dataclass(frozen=True)
class Run:
    text: str
    math: str | None = None  # open-grammar formula; text keeps the LaTeX for fallback display
    bold: bool = False
    formula: bool = False  # true for every formula, also when the open-grammar conversion failed
    accent: bool = False


@dataclass
class Para:
    style: Style
    runs: list[Run] = field(default_factory=list)
    box: Box = None
    kind: Kind = None  # labelled paragraphs start with their label run
    # A display line that continues the one before it: one step's chain of equations, broken where the column ends
    # (display_lines). The PDF sets the lines as one equation; Word and 한글 print each as a display paragraph.
    continued: bool = False


@dataclass(frozen=True)
class Section:
    columns: Literal[1, 2]
    new_page: bool = False


@dataclass(frozen=True)
class Choices:
    """A choice row of a multiple-choice question: one list of runs per option, in order."""
    options: list[list[Run]]


@dataclass(frozen=True)
class AnswerTable:
    rows: list[list[tuple[str, list[Run]]]]


type Placement = Literal["right", "below"]


@dataclass(frozen=True)
class Figure:
    png: bytes
    width_mm: float
    height_mm: float
    caption: str = ""
    # "right": the page set it beside the question text, so it sits to the right of the text above the choices (F7)
    placement: Placement = "below"
    # An explanation figure (a staged drawing) stands on its own: it is never laid out in a row with neighbouring
    # figures, so each stage stays right where its step put it.
    solo: bool = False
    # Cropped from the uploaded page image (a scan or photo, or a rendered PDF page) rather than drawn by us: the PDF
    # brings it down to print resolution before Typst sees it (server/pdf_figures.py).
    from_page: bool = False


@dataclass(frozen=True)
class DataTable:
    """A problem's data table (F6), typeset as a real table: rows of cells, each cell a list of runs, header first."""
    rows: list[list[list[Run]]]
    placement: Placement = "below"


type Item = Para | Section | AnswerTable | Figure | Choices | DataTable
CHIP_KINDS = ("mistake", "check", "teacher")  # labelled paragraphs that open a block with a chip
# The paragraph styles of a problem's question: with the choices they make one question panel.
QUESTION_STYLES = ("question", "question_display", "condition")
