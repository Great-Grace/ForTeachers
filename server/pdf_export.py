"""Print-quality PDF from the shared export layout, typeset with Typst (docs/product/TYPESETTING_SPEC.md).

The page design (sizes, colours, spacing, column rule, footer) lives in pdf_template.typ; this module turns the
layout items into calls of the template's functions. Text goes in as Typst string literals, so nothing a teacher
writes can be read as markup. Plain text gets the typographic pass of server/plain_math.py (minus signs,
italic variables) so that text outside $...$ matches the formulas.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable
from pathlib import Path

from server.export_document import (
    VERIFIED_META,
    AnswerTable,
    Choices,
    DataTable,
    Edition,
    Figure,
    Item,
    Para,
    Run,
    Section,
    convert_formulas,
    converted,
    plain_formula,
    worksheet_items,
)
from server.export_layout import Callout, FigureRow, Question, layout_blocks, split_at_choices, split_label, today
from server.models import APIError, Asset, Problem, Worksheet
from server.pdf_figures import print_ready
from server.plain_math import segments
from server.typst_text import FONTS as FONTS  # noqa: PLC0414 - explicit re-export
from server.typst_text import font_paths as font_paths  # noqa: PLC0414 - explicit re-export
from server.typst_text import string as string  # noqa: PLC0414 - explicit re-export

TEMPLATE = Path(__file__).with_name("pdf_template.typ")


# A Hangul particle set flush against inline math that ends in a digit reads as part of it ("$8$이다" as "80이다"):
# keep a hair space there. After a letter or a bar ("$\\overline{CH}$가") the space read as a word space.
PARTICLE_GAP = "#h(0.2em)"


def _ends_in_digit(math: str) -> bool:
    return bool(re.search(r"[0-9]\s*$", math))


def _hangul_first(text: str) -> bool:
    return bool(text) and "\uac00" <= text[0] <= "\ud7a3"


def plain_markup(text: str) -> str:
    parts, after_math = [], False
    for kind, value in segments(text):
        if not value:
            continue
        if kind == "math":
            parts.append(f"${value}$")
        else:
            parts.append((PARTICLE_GAP if after_math and _hangul_first(value) else "") + f"#{string(value)}")
        after_math = kind == "math" and _ends_in_digit(value)
    return "".join(parts)


def math_markup(run: Run, display: bool = False) -> str:
    from server.typst_math import to_typst
    body = converted().get(run.text) or (to_typst(run.math) if run.math is not None else None)
    if body is None:  # no Typst conversion: show the readable Unicode form in the math font, Hangul from the body font
        return f'#text(font: ("STIX Two Math", ..gothic), tracking: 0pt, {string(plain_formula(run.text))})'
    if display:
        return f"$ {body} $"
    # Inline fractions at full size (as in print answer sheets); the line grows to fit them. Only a body whose
    # brackets pair is wrapped: an unmatched one is legal bare math but leaves display( unclosed and fails the PDF.
    fraction = "/" in body.replace("\\/", "") or "frac(" in body
    return f"$display({body})$" if fraction and _paired(body) else f"${body}$"


_PAIRS = {")": "(", "]": "[", "}": "{"}


def _paired(body: str) -> bool:
    """Whether every unescaped bracket in a Typst math body closes in order (string literals skipped)."""
    stack: list[str] = []
    for token in re.findall(r'"(?:[^"\\]|\\.)*"|\\.|[()\[\]{}]', body):
        if token[0] in '"\\':
            continue
        if token in "([{":
            stack.append(token)
        elif not stack or stack.pop() != _PAIRS[token]:
            return False
    return not stack


def runs_markup(runs: list[Run], display: bool = False) -> str:
    parts, after_math = [], False
    for run in runs:
        gap = PARTICLE_GAP if after_math and not display and _hangul_first(run.text) and not run.formula else ""
        if run.formula:
            parts.append(math_markup(run, display))
            after_math = _ends_in_digit(run.text or "")
            continue
        text = plain_markup(run.text) if run.text else ""
        parts.append(f'{gap}#text(weight: "semibold")[{text}]' if run.bold else gap + text)
        pieces = [(kind, value) for kind, value in segments(run.text or "") if value]
        after_math = bool(pieces) and pieces[-1][0] == "math" and _ends_in_digit(pieces[-1][1])
    return "".join(parts)


def plain_runs(para: Para) -> list[Run]:
    return [Run(r.text, r.math, False, r.formula) for r in para.runs]


def para_markup(para: Para, step: int = 0) -> str:
    if para.kind is not None:
        label, rest = split_label(para)
        color = ", color: ink" if para.kind == "wrong" else ""  # the chip above already carries the accent
        return f"#inline-label({string(label)}{color}){runs_markup(rest)}"
    match para.style:
        case "problem":
            number, points, status = [*para.runs, Run(""), Run("")][:3]  # status: preview of an unsolved problem
            return f"#problem-head({string(number.text)}, {string(points.text)}, status: {string(status.text)})"
        case "step":
            return f"#step-title({string(str(step))})[{runs_markup(plain_runs(para))}]"
        case "display":
            return f"#display-math[{runs_markup(para.runs, display=True)}]"
        case "answer":
            return f"#answer[{runs_markup(para.runs[1:])}]"  # the first run is the 답 label: drawn as an icon
        case _:
            return runs_markup(para.runs)


def data_table_markup(table: DataTable) -> str:
    cells = ", ".join(f"[{runs_markup(cell)}]" for row in table.rows for cell in row)
    return f"#data-table({len(table.rows[0])}, {cells})"


def side_markup(side: list[Figure | DataTable], paths: dict[int, str]) -> str:
    parts = [data_table_markup(item)[1:] if isinstance(item, DataTable) else
             f"image({string(paths.get(id(item), ''))}, width: {item.width_mm:.2f}mm, height: {item.height_mm:.2f}mm)"
             for item in side]
    return "stack(dir: ttb, spacing: 2mm, " + ", ".join(parts) + ")"


def question_body(parts: list[Para | Choices]) -> str:
    """The inside of a problem panel: paragraphs, consecutive condition lines in one box, lone formulas, the
    choice row."""
    body: list[str] = []
    conditions: list[str] = []
    for part in parts:
        if isinstance(part, Para) and part.style == "condition":
            conditions.append(runs_markup(part.runs))
            continue
        if conditions:
            body.append(f"#condition[{' \\ '.join(conditions)}]")
            conditions = []
        if isinstance(part, Choices):
            body.append("#choices(" + ", ".join(f"[{runs_markup(option)}]" for option in part.options) + ")")
        elif part.style == "question_display":
            body.append(f"#question-display[{runs_markup(part.runs)}]")
        else:
            body.append(runs_markup(part.runs))
    if conditions:
        body.append(f"#condition[{' \\ '.join(conditions)}]")
    return "\n\n".join(body)


def question_markup(parts: list[Para | Choices], side: list[Figure | DataTable] | None = None,
                    paths: dict[int, str] | None = None) -> str:
    """One problem panel. What the page set beside the text goes to its right, above the choices (F7)."""
    if not side:
        return f"#question[{question_body(parts)}]"
    beside, below = split_at_choices(parts)
    rest = question_body(below) if below else ""
    return f"#question[#beside([{question_body(beside)}], {side_markup(side, paths or {})})\n\n{rest}]"


def callout_markup(paras: list[Para]) -> str:
    label, rest = split_label(paras[0])
    body = "\n\n".join([runs_markup(rest), *(para_markup(p) for p in paras[1:])])
    return f"#callout({string(label)}, kind: {string(paras[0].kind or 'mistake')})[{body}]"


def table_markup(table: AnswerTable) -> str:
    pairs = [f"({string(number)}, [{runs_markup(runs)}])" for row in table.rows for number, runs in row]
    breakable = "true" if len(table.rows) > 10 else "false"
    return f"#quick-answers(({', '.join(pairs)},), breakable: {breakable})"


# Markup characters of a lead-in paragraph short enough to move with its closing formula (about four lines of a
# column, counting the formula markup inside it).
LEAD_IN_LIMIT = 400


def keep_with_next(markup: str) -> str:
    """The answer line never opens a column: the element before it moves along."""
    if markup.startswith("#problem-figures("):
        return markup
    for call in ("#callout(", "#display-math("):
        if markup.startswith(call):
            return f"{call}sticky: true, {markup[len(call):]}"
    if markup.startswith("#display-math["):
        return "#display-math(sticky: true)[" + markup[len("#display-math["):]
    return f"#block(sticky: true)[{markup}]"


def figures_markup(figures: list[Figure], paths: dict[int, str]) -> str:
    items = []
    for figure in figures:
        items.append(f"({string(paths.get(id(figure), ''))}, {figure.width_mm:.2f}mm, "
                     f"{figure.height_mm:.2f}mm, {string(figure.caption)})")
    return f"#problem-figures(({', '.join(items)},))"


def release_question(out: list[str]) -> None:
    """A question that nothing of its own problem follows (no solution yet) must not stick to the next problem:
    chained sticky blocks would move the whole document past the first page."""
    if out and out[-1].startswith("#question["):
        out[-1] = "#question(sticky: false)[" + out[-1][len("#question["):]


DISPLAY_OPEN, DISPLAY_CLOSE = "#display-math[$ ", " $]"


def join_display(previous: str, markup: str) -> str | None:
    """One equation set on two lines, from a display line and the line that continues it; None when either is not
    a converted formula (a Unicode fallback stays a block of its own)."""
    if all(m.startswith(DISPLAY_OPEN) and m.endswith(DISPLAY_CLOSE) for m in (previous, markup)):
        return previous[:-len(DISPLAY_CLOSE)] + " \\ " + markup[len(DISPLAY_OPEN):]
    return None


def style_text(items: list[Item], style: str) -> str:
    """The text of the first paragraph in the given style ("" without one)."""
    return next(("".join(r.text for r in p.runs) for p in items if isinstance(p, Para) and p.style == style), "")


def header_markup(items: list[Item]) -> list[str]:
    """The lines that open the source: the title for the footer, the template, and the header drawn from the title
    and meta paragraphs."""
    title_text, meta_text = style_text(items, "title"), style_text(items, "meta")
    badge = VERIFIED_META.removeprefix(" · ") if meta_text.endswith(VERIFIED_META) else ""
    meta_text = meta_text.removesuffix(VERIFIED_META)
    return [f"#let doc-title = {string(title_text)}", TEMPLATE.read_text(encoding="utf-8"),
            f"#header({string(title_text)}, {string(meta_text)}, date: {string(today())}, badge: {string(badge)})"]


class Source:
    """The Typst source of one document, written block by block under the header."""

    def __init__(self, items: list[Item], figure_paths: dict[int, str]) -> None:
        self.out = header_markup(items)
        self.paths = figure_paths
        # The quick answer table closes the two-column body (no page of its own), so later sections are ignored.
        self.in_body, self.step = False, 0
        self.paragraphs: dict[int, Para] = {}  # which paragraph each body line of out came from
        self.write = {Question: self.question, FigureRow: self.figures, Callout: self.callout, Section: self.section,
                      AnswerTable: self.answers, DataTable: self.data_table, Para: self.para}

    def question(self, block: Question) -> None:
        self.out.append(question_markup(block.parts, block.side, self.paths))

    def figures(self, block: FigureRow) -> None:
        self.out.append(figures_markup(block.figures, self.paths))

    def callout(self, block: Callout) -> None:
        self.out.append(callout_markup(block.paras))

    def section(self, block: Section) -> None:
        if block.columns == 2 and not self.in_body:
            self.out.append("#metadata(none) <body-start>")
            self.in_body = True

    def answers(self, block: AnswerTable) -> None:
        release_question(self.out)
        self.out.append(table_markup(block))

    def data_table(self, block: DataTable) -> None:
        self.out.append(data_table_markup(block))

    def keep_answer_company(self) -> None:
        """The answer line never opens a column: the element before it moves along. A closing formula carries the
        sentence that leads into it too: alone, the formula and the answer opened the next column above the
        following problem (2026-06 수능 QA, problem 2). A long paragraph stays free, so the move never leaves a
        column mostly empty."""
        out = self.out
        out[-1] = keep_with_next(out[-1])
        lead_in = self.paragraphs.get(len(out) - 2)
        if (out[-1].startswith("#display-math(sticky: true)") and lead_in is not None
                and lead_in.kind is None and lead_in.style not in ("problem", "step", "display", "answer")
                and len(out[-2]) <= LEAD_IN_LIMIT):
            out[-2] = keep_with_next(out[-2])

    def para(self, entry: Para) -> None:
        if entry.style in ("title", "meta", "table_title"):  # drawn by header() and quick-answers()
            return
        out = self.out
        if entry.style == "problem":
            release_question(out)
        self.step = 0 if entry.style == "problem" else self.step + (entry.style == "step")
        if entry.style == "answer":
            self.keep_answer_company()
        markup = para_markup(entry, self.step)
        if entry.style == "display" and entry.continued and out and (joined := join_display(out[-1], markup)):
            out[-1] = joined  # the chain stays one equation: the earlier line's paragraph speaks for it
            return
        self.paragraphs[len(out)] = entry
        out.append(markup)

    def text(self) -> str:
        release_question(self.out)
        if self.in_body:
            self.out.append("#metadata(none) <body-end>")
        return "\n\n".join(self.out)


def typst_source(items: list[Item], figure_paths: dict[int, str] | None = None) -> str:
    source = Source(items, figure_paths or {})
    for block in layout_blocks(items, rows_wait_for_question=True):
        source.write[type(block)](block)
    return source.text()


WORKER_TIMEOUT: float = 60.0

# What the teacher reads, by TypstWorkerError.reason. Only a compile that ran out of time is helped by fewer problems.
RENDER_FAILED = {
    "timeout": "PDF를 만드는 데 시간이 너무 오래 걸렸어요. 문항 수를 줄여 다시 시도해 주세요.",
    "resources": "PDF를 만들다 서버 자원이 모자랐어요. 잠시 뒤 다시 시도해 주세요.",
    "unavailable": "지금은 PDF를 만들 수 없어요. 잠시 뒤 다시 시도해 주세요.",
    "failed": "PDF를 만들지 못했어요. 같은 문제가 계속되면 알려 주세요.",
}


def _worker_command() -> list[str]:
    return [sys.executable, "-m", "server.typst_worker"]


def _compile_typst(
    source: str,
    fonts: list[str],
    root: Path | None = None,
    timeout: float | None = None,
) -> bytes:
    from server.typst_worker import TypstWorkerError, compile_source
    try:
        return compile_source(source, fonts=fonts, root=root, timeout=timeout if timeout is not None else WORKER_TIMEOUT,
                              command=_worker_command())
    except TypstWorkerError as error:
        logging.getLogger(__name__).warning("pdf.render_failed kind=%s reason=%s", error.reason, error)
        raise APIError(503, "render_failed", RENDER_FAILED.get(error.reason, RENDER_FAILED["failed"])) from None


def build_pdf(
    worksheet: Worksheet,
    edition: Edition,
    preview: bool = False,
    figures: Callable[[Problem, Asset], bytes | None] | None = None,
) -> bytes:
    import tempfile

    from server.pandoc_math import batch_typst

    items = worksheet_items(worksheet, edition, preview=preview, figures=figures)
    convert_formulas(items, batch_typst)
    doc_figures = [it for it in items if isinstance(it, Figure)]
    fonts = font_paths()
    # Typst resolves file reads against its root, which defaults to the working directory, i.e. the checkout
    # with the database in it. The root is always a fresh directory holding only this document's figures.
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        fig_paths: dict[int, str] = {}
        for idx, fig in enumerate(doc_figures):
            data, extension = print_ready(fig.png, fig.width_mm, fig.height_mm) if fig.from_page else (fig.png, "png")
            filename = f"fig_{idx}.{extension}"
            (tmp_path / filename).write_bytes(data)
            fig_paths[id(fig)] = filename
        source = typst_source(items, fig_paths)
        return _compile_typst(source, fonts, root=tmp_path)

