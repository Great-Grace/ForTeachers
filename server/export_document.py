"""One export layout for every file format (docs/product/TYPESETTING_SPEC.md).

A worksheet edition becomes a list of items: paragraphs of text and formula runs, section switches (one or two
columns) and the quick answer table. Formulas are stored as $LaTeX$ for display; exporters need the open grammar
to build native equation objects, so each segment is converted back with latex_to_open. A segment that cannot be
converted stays visible as text.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import replace

from PIL import Image

from server.display_rules import FALLBACK_SYMBOLS as FALLBACK_SYMBOLS  # noqa: PLC0414 - explicit re-export
from server.display_rules import counting_context, display_latex, display_text, point_names, triangles_named
from server.display_rules import plain_formula as plain_formula  # noqa: PLC0414 - explicit re-export
from server.display_rules import unboxed as unboxed  # noqa: PLC0414 - explicit re-export
from server.doc_blocks import solution_document

# The item types live in server.export_items and the grouping in server.export_layout; every name stays importable
# from here, where the exporters and the tests have always found them.
from server.export_items import (  # noqa: F401
    CHIP_KINDS,
    QUESTION_STYLES,
    AnswerTable,
    Box,
    Choices,
    DataTable,
    Edition,
    Figure,
    Item,
    Kind,
    Para,
    Placement,
    Run,
    Section,
    Style,
)
from server.export_layout import callout_groups  # noqa: F401
from server.latex_input import latex_to_open
from server.models import APIError, Asset, DocBlock, Problem, Solution, TableBlock, Worksheet
from server.presentation import answer_math

FRAME_NAMES = {"standard": "기본 해설", "lesson": "수업 설명", "mistakes": "오답 대비"}
CATEGORY_LABELS = {"concept": "개념 오해", "condition": "조건·범위 누락", "case": "경우 누락",
                   "direction": "부등식 방향·부호", "reading": "문제 해석", "arithmetic": "계산 실수"}
# One $…$ or $$…$$ span. The two dollars of a $$ block pair with each other (the backreference), so a block in a
# recognised problem text does not flip every later $…$ between text and math (9 of 46 question panels of the 2027-09
# PDF, 2026-11-17). A lone $ and an empty $$ stay text, as before. The same rule is src/math.ts MATH_SPAN.
MATH_SPAN = re.compile(r"(\$\$?)([^$]+)\1")


# The names the problem of the item being laid out gives its points, for the display rules (server.presentation):
# a product of two point names is a segment, ₁₇C₁₇ beside C(17, 17) is the point, and a counting problem keeps its
# combinations. Set once per problem in problem_items.
_DISPLAY: ContextVar[tuple[frozenset[str], frozenset[str], bool]] = ContextVar(
    "display_names", default=(frozenset(), frozenset(), False))


def shown_latex(latex: str) -> str:
    """A stored formula as the page prints it (server.presentation.display_latex in the problem's own names)."""
    points, triangles, counting = _DISPLAY.get()
    return display_latex(latex, points, triangles, counting)


def shown_text(text: str) -> str:
    """A stored sentence as the page prints it: its formulas by the display rules, a stray ')' dropped."""
    points, triangles, counting = _DISPLAY.get()
    return display_text(text, points, triangles, counting)


def display_formula(latex: str) -> Run:
    return formula(shown_latex(latex))


def explained(text: str) -> list[Run]:
    """The runs of a stored explanation sentence: its $...$ formulas repaired before conversion."""
    return rich(shown_text(text))


def explained_bold(text: str) -> list[Run]:
    return [run if run.formula else Run(run.text, bold=True) for run in explained(text)]


def double_dollar_blocks(text: str) -> list[tuple[int, int]]:
    """The (start, end) of each `$$…$$` block. The `$$` marks pair in order, and a pair counts only when something
    and no `$` lies between its marks: two inline formulas written flush (`$a$$b$`) hold a `$$` that opens no block,
    and a pair passed over must not lend its closing mark to the next block, which would turn the prose between
    them into math (review 2026-11-18: `$$a\\$b$$ 와 $$c$$`)."""
    marks = [found.start() for found in re.finditer(r"\$\$", text)]
    return [(start, end + 2) for start, end in zip(marks[::2], marks[1::2])
            if "$" not in text[start + 2:end] and text[start + 2:end].strip()]


def one_line_blocks(text: str) -> str:
    """The text with each `$$…$$` block on one line: a block a teacher typed over several lines stays one formula
    when the question is split into its printed lines (the screen reads it as one formula too)."""
    out, at = [], 0
    for start, end in double_dollar_blocks(text):
        out.append(text[at:start] + "$$" + re.sub(r"\s*\n\s*", " ", text[start + 2:end - 2].strip()) + "$$")
        at = end
    return "".join(out) + text[at:]
ANSWERS_PER_ROW = 5
VERIFIED_META = " · 답과 단계 수식 자동 검산"  # teacher header, when every problem passed the automatic check


def formula(latex: str) -> Run:
    return Run(text=latex, math=latex_to_open(latex), formula=True)


def rich(text: str) -> list[Run]:
    runs, last = [], 0
    for match in MATH_SPAN.finditer(text):
        if match.start() > last:
            runs.append(Run(text[last:match.start()]))
        runs.append(formula(match.group(2)))
        last = match.end()
    if last < len(text):
        runs.append(Run(text[last:]))
    return runs


def diagram_figure(block: DocBlock, problem: Problem | None = None,
                   figures: Callable[[Problem, Asset], bytes | None] | None = None) -> Item | None:
    """A figure block drawn from its spec; a spec that cannot be drawn says so instead of vanishing. The problem's
    own figure (F8) comes from the page, at the size of a figure beside the text; None when it is gone. A scene
    stage carries its stage caption under the drawing; the given figure keeps its caption inside the image."""
    from io import BytesIO

    from PIL import Image

    from server.diagrams import DiagramError, SourceFigure, render
    from server.scene_drawing import SceneSpec, frame_caption
    if isinstance(block.diagram, SourceFigure):
        asset = next((a for a in (problem.assets if problem else []) if a.id == block.diagram.assetId), None)
        png = figures(problem, asset) if figures is not None and problem is not None and asset is not None else None
        return side_figure(figure_from_png(png)) if png else None
    try:
        png = render(block.diagram, "png")
    except DiagramError:
        return Para("body", [label("그림"), Run("그래프를 그리지 못했다. 그림 설정을 확인해 달라.")], "gray", "check")
    with Image.open(BytesIO(png)) as image:  # 300 ppi
        width_mm, height_mm = image.width / 300 * 25.4, image.height / 300 * 25.4
    if isinstance(block.diagram, SceneSpec):
        return Figure(png=png, width_mm=width_mm, height_mm=height_mm, caption=frame_caption(block.diagram),
                      solo=True)
    return Figure(png=png, width_mm=width_mm, height_mm=height_mm)


def label(text: str) -> Run:
    return Run(text + "  ", bold=True, accent=True)


def printable(problem: Problem) -> bool:
    """Whether the problem's explanation may print: confirmed, approved, answered, no failing check the teacher has
    not acknowledged, figure conditions confirmed (a draft made from figure facts the teacher has not confirmed
    never prints), and a proof's review done. Nothing else of a solution ever reaches a file."""
    solution = problem.solution
    if not (problem.confirmed and solution and solution.status == "approved" and solution.finalAnswer.strip()):
        return False
    failing = [c for c in solution.checks if c.status == "fail" and c.id not in solution.acknowledgedChecks]
    return (not failing and not solution.proof_unconfirmed() and not solution.source_unconfirmed()
            and not solution.unconfirmedFigureFacts
            and not problem.figure_facts_unconfirmed())


def exportable(worksheet: Worksheet) -> None:
    """The server repeats the client's export gate: a file needs at least one problem with an approved explanation.
    The other problems print in their place without one (해설 없음), so one failed problem does not hold back the
    whole sheet (QA 2026-11-08)."""
    if not worksheet.problems:
        raise APIError(409, "not_exportable", "내보낼 문항이 없어요.")
    if not any(printable(problem) for problem in worksheet.problems):
        raise APIError(409, "not_exportable", "승인한 문항이 없어요. 해설을 확인하고 승인한 뒤 내보낼 수 있어요.")


POINTS = re.compile(r"\s*\[(\d+)\s*점\]")
CHOICE_MARKS = "①②③④⑤⑥"
# Condition lines: (가)…(마), <보기>, ㄱ.…ㅁ. They print in their own box, one per line.
CONDITION_LINE = re.compile(r"^\s*(\((?:가|나|다|라|마)\)|<\s*보\s*기\s*>|[ㄱㄴㄷㄹㅁ]\s*\.)")
INLINE_LETTERS = re.compile(r"\s+(?=[ㄱㄴㄷㄹㅁ]\s*\.\s)")
ONLY_FORMULA = re.compile(r"^\s*(\$\$?)[^$]+\1\s*$")


def question_parts(text: str) -> tuple[str, list[Item]]:
    """The points ("4점") and the question as items: paragraphs, condition lines, lone formulas and the choices.

    Recognised problem text keeps the printed line structure: choices on the last line starting with ①,
    conditions on lines starting with (가) or ㄱ., a formula on a line of its own between paragraphs.
    """
    match = POINTS.search(text)
    points = f"{match.group(1)}점" if match else ""
    text = one_line_blocks(POINTS.sub("", text))
    lines = [line.rstrip() for line in text.split("\n")]
    choices: Choices | None = None
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].strip():
            if lines[index].lstrip().startswith(CHOICE_MARKS[0]) and CHOICE_MARKS[1] in lines[index]:
                parts = [part.strip() for part in re.split(f"[{CHOICE_MARKS}]", lines[index]) if part.strip()]
                choices = Choices([rich(part) for part in parts])
                lines = lines[:index]
            break
    items: list[Item] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            items.append(Para("question", rich(" ".join(paragraph))))
            paragraph.clear()

    for line in lines:
        if not line.strip():
            flush()
        elif CONDITION_LINE.match(line):
            flush()
            for piece in INLINE_LETTERS.split(line.strip()):  # "<보기> ㄱ. … ㄴ. …" on one line
                items.append(Para("condition", rich(piece)))
        elif ONLY_FORMULA.match(line):
            flush()
            items.append(Para("question_display", rich(line.strip())))
        else:
            paragraph.append(line.strip())
    flush()
    if choices is not None:
        items.append(choices)
    return points, items


def mistake_box(block: DocBlock) -> list[Para]:
    paras = [Para("body", [label(f"주의 · {CATEGORY_LABELS.get(block.category or '', '')}"), *explained(block.body)],
                  "accent", "mistake")]
    if block.latex:
        paras.append(Para("body", [Run("틀린 예  ", bold=True), display_formula(block.latex)], "accent", "wrong"))
    return paras


# A display formula wider than the column is scaled down to fit it (pdf_template.typ fit-width), which set one step's
# chain of six equations in about 4-point type (QA 2027-09 v5, 기하 30). A chain that would not fit is broken between
# its equations instead, as a solution book writes it. Widths are estimated in units of one math glyph; a 9 pt column
# line holds about 48 of them (measured on the 2027-09 v5 pages: a 41-unit line filled 85% of the column).
DISPLAY_LIMIT = 48
RELATION = re.compile(r"[=<>]|\\(?:le|ge|leq|geq|ne|neq|in|equiv|approx|sim|to|Rightarrow|Leftrightarrow|perp|parallel)\b")
OPERATOR_WORD = re.compile(r"\\(?:sin|cos|tan|sec|csc|cot|log|ln|lim|exp|max|min)\b")
_GROUP_OPEN, _GROUP_CLOSE = "{([", "})]"


def formula_width(latex: str) -> float:
    """Rough typeset width of a formula in glyph units (a relation with its spacing 2, a comma 1.5, Hangul 1.8)."""
    text = re.sub(r"\\(?:left|right|displaystyle|,|;|!|:| )", "", latex)
    for _ in range(3):  # a fraction is as wide as its wider part; innermost first
        text = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", lambda m: max(m.group(1, 2), key=len), text)
    text = OPERATOR_WORD.sub(lambda m: "o" * (len(m.group(0)) - 1), text)
    text = RELATION.sub("=", text)
    text = re.sub(r"\\[A-Za-z]+", "s", text)  # any other command: one symbol
    text = re.sub(r"[{}^_\s]", "", text)
    return sum(2 if ch in "=<>" else 1.5 if ch == "," else 1.8 if "\uac00" <= ch <= "\ud7a3" else 1 for ch in text)


def _top_level_commas(latex: str) -> list[int]:
    """Positions of the commas outside every brace, bracket and \\left...\\right pair (\\, is a space, not a comma)."""
    depth, at, index = 0, [], 0
    while index < len(latex):
        char = latex[index]
        if char == "\\":
            command = re.match(r"\\(?:[A-Za-z]+|.)", latex[index:])
            word = command.group(0) if command else "\\"
            if word in (r"\left", r"\{", r"\(", r"\["):
                depth += 1
            elif word in (r"\right", r"\}", r"\)", r"\]"):
                depth -= 1
            index += len(word)
            continue
        if char in _GROUP_OPEN:
            depth += 1
        elif char in _GROUP_CLOSE:
            depth -= 1
        elif char == "," and depth == 0:
            at.append(index)
        index += 1
    return at


CASE_SEPARATOR = re.compile(r"\\text\{\s*(?:또는|or)\s*\}")


def _top_level(latex: str, pattern: re.Pattern) -> list[int]:
    """Start positions of the parts `pattern` splits at, outside every brace, bracket and \\left...\\right pair."""
    depth, found = 0, []
    for match in re.finditer(r"\\[A-Za-z]+|.", latex):
        word = match.group(0)
        if word in (r"\left", r"\{", r"\(", r"\["):
            depth += 1
        elif word in (r"\right", r"\}", r"\)", r"\]"):
            depth -= 1
        elif depth == 0 and pattern.match(latex, match.start()):
            found.append(match.start())
    return found


def display_lines(latex: str) -> list[str]:
    r"""The lines a display formula prints on: one, or a chain of equations too wide for the column packed into
    lines of equations. A part without a relation (the rest of a list such as x = 1, 2, 3) stays with its equation.
    A formula with an environment (cases, aligned) or line breaks of its own is left whole: its rows hold commas and
    relations outside every brace, and a cut between them leaves two formulas that no longer parse.

    A case analysis (a = 1 : …, q = 3 또는 a = 2 : …, q = 1) is broken between its cases, never at a comma: a cut at
    a comma detached the value of one case and glued it to the next case's label, so the line read as the condition
    "q = 3 또는 a = 2" (QA 2027-09 v5, 공통 21)."""
    if formula_width(latex) <= DISPLAY_LIMIT or "\\begin{" in latex or "\\\\" in latex:
        return [latex]
    if ":" in latex and (alternatives := _top_level(latex, CASE_SEPARATOR)):
        pieces, start = [], 0
        for at in alternatives:
            pieces.append(latex[start:at].strip().rstrip(",").strip())
            start = at
        pieces.append(re.sub(r"^\\text\{\s*(?:또는|or)\s*\}", r"\\text{또는 } ", latex[start:].strip()))
        return [piece for piece in pieces if piece]
    cuts = _top_level_commas(latex)
    parts = [part.strip() for part in (latex[a + 1:b] for a, b in zip([-1, *cuts], [*cuts, len(latex)], strict=True))]
    pieces: list[str] = []
    for part in (p for p in parts if p):
        if pieces and not (RELATION.search(part) and RELATION.search(pieces[-1])):
            pieces[-1] = f"{pieces[-1]}, {part}"
        else:
            pieces.append(part)
    lines: list[str] = []
    for piece in pieces:
        if lines and formula_width(f"{lines[-1]}, {piece}") <= DISPLAY_LIMIT:
            lines[-1] = f"{lines[-1]}, {piece}"
        else:
            lines.append(piece)
    return lines if len(lines) > 1 else [latex]


FIGURE_DPI = 144  # page images are PDF pages rendered at scale 2 (server/uploads.py)
FIGURE_MAX_MM = (86.5, 70.0)  # column width, a height that keeps a figure from taking the column
SIDE_MAX_MM = (38.0, 55.0)  # a figure beside the text keeps at least half the column for the text
FIGURE_GAP_MM = 3.0  # box insets between figures in a row


def figure_from_png(png: bytes, caption: str = "") -> Figure:
    """Print a figure at its size on the original page, shrunk only when it would not fit the column."""
    with Image.open(io.BytesIO(png)) as img:
        img_w, img_h = img.size
    width_mm, height_mm = img_w * 25.4 / FIGURE_DPI, img_h * 25.4 / FIGURE_DPI
    scale = min(1.0, FIGURE_MAX_MM[0] / width_mm, FIGURE_MAX_MM[1] / height_mm)
    width_mm, height_mm = round(width_mm * scale, 2), round(height_mm * scale, 2)
    return Figure(png=png, width_mm=width_mm, height_mm=height_mm, caption=caption, from_page=True)


def side_figure(figure: Figure) -> Figure:
    """A figure the page set beside the text, shrunk to leave the text at least half the column."""
    scale = min(1.0, SIDE_MAX_MM[0] / figure.width_mm, SIDE_MAX_MM[1] / figure.height_mm)
    return replace(figure, width_mm=round(figure.width_mm * scale, 2), height_mm=round(figure.height_mm * scale, 2),
                   placement="right")


def data_table(block: TableBlock, placement: Placement) -> DataTable:
    return DataTable(rows=[[rich(cell) for cell in row] for row in block.rows], placement=placement)


def layout_figure_group(figures: list[Figure]) -> list[Figure]:
    if not figures:
        return []
    per_row = min(3, len(figures))
    limit = (FIGURE_MAX_MM[0] - FIGURE_GAP_MM * per_row) / per_row
    use_caption = len(figures) > 1
    out: list[Figure] = []
    for idx, fig in enumerate(figures, 1):
        scale = min(1.0, limit / fig.width_mm) if fig.width_mm > 0 else 1.0
        width_mm = round(fig.width_mm * scale, 2)
        height_mm = round(fig.height_mm * scale, 2)
        caption = fig.caption if fig.caption else (f"그림 {idx}" if use_caption else "")
        out.append(Figure(png=fig.png, width_mm=width_mm, height_mm=height_mm, caption=caption, from_page=fig.from_page))
    return out


def problem_items(
    problem: Problem,
    edition: Edition,
    figures: Callable[[Problem, Asset], bytes | None] | None = None,
) -> list[Item]:
    token = _DISPLAY.set((point_names(problem.text), triangles_named(problem.text), counting_context(problem.text)))
    try:
        return _problem_items(problem, edition, figures)
    finally:
        _DISPLAY.reset(token)


type FigureLoader = Callable[[Problem, Asset], bytes | None] | None


def _asset_figures(problem: Problem, figures: FigureLoader) -> tuple[list[Item], list[Item]]:
    """The problem's own figures: those the page set beside the question text, and the row of the others."""
    side: list[Item] = []
    row: list[Figure] = []
    for asset in problem.assets if figures is not None else []:
        png = figures(problem, asset)
        if not png:
            continue
        caption = problem.figureCaptions.get(asset.id, "")
        figure = figure_from_png(png, caption=caption)
        if problem.figureLayout.get(asset.id) == "right" and not caption:
            side.append(side_figure(figure))
        else:  # graph choices (captioned) stay in their row below
            row.append(figure)
    return side, layout_figure_group(row)


def _given_items(problem: Problem, figures: FigureLoader) -> list[Item]:
    """The problem's figures and data tables. What the page set beside the question text comes right after the
    question (renderers put it to the right of the text, above the choices); the rest follows below it, tables
    first."""
    side, below = _asset_figures(problem, figures)
    for block in problem.blocks:
        if isinstance(block, TableBlock):
            placement: Placement = "right" if problem.figureLayout.get(block.id) == "right" else "below"
            (side if placement == "right" else below).insert(0, data_table(block, placement))
    return [*side, *below]


def _mistakes_by_step(blocks: list[DocBlock]) -> dict[str, list[DocBlock]]:
    """Each caution under the step it refers to; one that names no printed step goes under the last step."""
    by_step: dict[str, list[DocBlock]] = {}
    step_ids = {b.id for b in blocks if b.kind == "step"}
    last_step = next((b.id for b in reversed(blocks) if b.kind == "step"), None)
    for block in blocks:
        if block.kind == "mistake":
            by_step.setdefault(block.stepRef if block.stepRef in step_ids else last_step or "", []).append(block)
    return by_step


def _step_items(block: DocBlock, mistakes: list[DocBlock]) -> list[Item]:
    """A step: its heading and body, its formula on as many lines as the column needs, then its cautions."""
    items: list[Item] = []
    heading, body = (block.heading or "").strip(), (block.body or "").strip()
    if heading:  # a step without a heading prints no bare number
        items.append(Para("step", explained_bold(block.heading)))
    if body:
        items.append(Para("body", explained(block.body)))
    if block.latex:
        for index, line in enumerate(display_lines(shown_latex(block.latex))):
            items.append(Para("display", [formula(line)], continued=index > 0))
    for mistake in mistakes:
        items.extend(mistake_box(mistake))
    return items


def _flow_items(blocks: list[DocBlock], problem: Problem, figures: FigureLoader) -> list[Item]:
    """What prints where its block stands: the approach, the steps with their cautions, the drawings."""
    by_step = _mistakes_by_step(blocks)
    items: list[Item] = []
    for block in blocks:
        if block.kind == "concept":
            items.append(Para("body", [label("접근"), *explained(block.body)], kind="concept"))
        elif block.kind == "step":
            items.extend(_step_items(block, by_step.pop(block.id or "", [])))
        elif block.kind == "figure" and (drawn := diagram_figure(block, problem, figures)) is not None:
            items.append(drawn)
    for leftovers in by_step.values():  # no step blocks at all
        for mistake in leftovers:
            items.extend(mistake_box(mistake))
    return items


def _answer_items(blocks: list[DocBlock], solution: Solution) -> list[Item]:
    """What closes an explanation: the checks, the answer line, then other solutions (다른 풀이 follows the answer,
    as in printed solution books)."""
    items: list[Item] = [Para("body", [label("확인"), *explained(b.body)], "gray", "check")
                         for b in blocks if b.kind == "check"]
    answer = next((b for b in reversed(blocks) if b.kind == "answer"), None)
    answer_runs = explained(answer_math(answer.body if answer and answer.body.strip() else solution.finalAnswer))
    items.append(Para("answer", [Run("답  ", bold=True, accent=True), *answer_runs]))
    for block in blocks:
        if block.kind == "alternative":
            items += [Para("step", explained_bold(block.heading or "다른 풀이")), Para("body", explained(block.body))]
    return items


def _teacher_notes(blocks: list[DocBlock], solution: Solution) -> list[Item]:
    """The teacher edition's notes. Notes copied from checks (same id) are verification internals; the teacher
    header states the check once."""
    check_ids = {c.id for c in solution.checks if c.id}
    notes: list[Item] = []
    if solution.acknowledgedChecks:
        notes.append(Para("body", [label("교사용 · 검산"),
                                   Run(f"자동 검산 경고 {len(solution.acknowledgedChecks)}건을 확인하고 승인했다.")],
                          "gray", "teacher"))
    for block in blocks:
        if block.kind == "teacher_note" and block.id not in check_ids:
            heading = block.heading or "교사용"
            notes.append(Para("body", [label(f"교사용 · {heading}"), *explained(block.body)], "gray", "teacher"))
    return notes


def _problem_items(problem: Problem, edition: Edition, figures: FigureLoader = None) -> list[Item]:
    given = _given_items(problem, figures)
    points, question = question_parts(problem.text)
    # A paper with electives (수능 23-30 under 확률과 통계, 미적분, 기하) prints each problem under its subject: the
    # three 23s ran on with nothing telling them apart (2022 CSAT review, 2026-12-13).
    subject = (problem.subject or "").strip()
    head = [Run(f"{subject} {problem.number}" if subject else problem.number, bold=True, accent=True), Run(points)]
    solution = problem.solution
    if solution is None:  # no explanation to print: the head carries the 해설 없음 chip, then the question
        return [Para("problem", [*head, Run("해설 없음", bold=True)]), *question, *given]
    blocks = [b for b in solution_document(solution) if edition == "teacher" or b.edition == "both"]
    notes = _teacher_notes(blocks, solution) if edition == "teacher" else []
    # The head carries the number and the points; the generated title is not printed.
    return [Para("problem", head), *question, *given, *_flow_items(blocks, problem, figures),
            *_answer_items(blocks, solution), *notes]


def _prerender_figures(solutions: Sequence[Solution]) -> None:
    """The drawn figures of the explanations that print, compiled together in one child process before each is
    asked for (server.diagrams.prerender): a file with six figures started six children, one after another."""
    from server.diagrams import prerender
    prerender([block.diagram for solution in solutions for block in solution.document
               if block.kind == "figure" and block.diagram is not None])


def worksheet_items(
    worksheet: Worksheet,
    edition: Edition,
    preview: bool = False,
    figures: Callable[[Problem, Asset], bytes | None] | None = None,
) -> list[Item]:
    if not preview:
        exportable(worksheet)
    # A file prints approved explanations only; a problem without one keeps its place as 해설 없음. The preview
    # from the editor shows the drafts too, and its header says so.
    unapproved = preview and (not worksheet.problems or not all(printable(p) for p in worksheet.problems))
    shown = [p if preview or printable(p) else p.model_copy(update={"solution": None}) for p in worksheet.problems]
    # A passed automatic check is stated once in the teacher header instead of a note under every problem; it
    # speaks for the explanations that print.
    printed = [p.solution for p in shown if p.solution]
    _prerender_figures(printed)
    verified = bool(printed) and all(s.verification in ("verified", "cross_checked") for s in printed)
    meta = f"{'교사용' if edition == 'teacher' else '학생용'} · {FRAME_NAMES[worksheet.frame]}"
    if unapproved:
        meta += " · 승인 전 미리보기"
    elif edition == "teacher" and verified:
        meta += VERIFIED_META
    items: list[Item] = [
        Section(1),
        Para("title", [Run(worksheet.title, bold=True)]),
        Para("meta", [Run(meta)]),
        Section(2),
    ]
    for problem in shown:
        items.extend(problem_items(problem, edition, figures=figures))
    # A proof has no short answer: the quick table says so instead of repeating the review note.
    answered = [p for p in shown if p.solution and p.solution.finalAnswer.strip()]
    if answered:
        items += [Section(1, new_page=True), Para("table_title", [Run("빠른 정답", bold=True)]),
                  AnswerTable(answer_rows(answered))]
    return items


def answer_rows(problems: list[Problem]) -> list[list[tuple[str, list[Run]]]]:
    """The quick-answer rows. Where the subject changes a row of its own names it (a cell with no number) and the
    answers start a new row, so the three 23-30 of a 수능 paper are told apart."""
    rows: list[list[tuple[str, list[Run]]]] = []
    group: list[tuple[str, list[Run]]] = []
    subject = ""

    def close() -> None:
        rows.extend(group[i:i + ANSWERS_PER_ROW] for i in range(0, len(group), ANSWERS_PER_ROW))
        group.clear()
    for problem in problems:
        own = (problem.subject or "").strip()
        if own != subject:
            close()
            subject = own
            if own:
                rows.append([("", [Run(own, bold=True)])])
        group.append((problem.number, [Run("증명")] if problem.solution.proofReview
                       else explained(answer_math(problem.solution.finalAnswer))))
    close()
    return rows


# Per-export table of formula markup from Pandoc (LaTeX -> target), set by each exporter for the current thread.
_CONVERTED: ContextVar[dict[str, str] | None] = ContextVar("converted_formulas", default=None)


def converted() -> dict[str, str]:
    return _CONVERTED.get() or {}


def formulas(items: list[Item]) -> list[str]:
    """Distinct formula LaTeX in document order, for one batched conversion per export."""
    seen: dict[str, None] = {}
    for item in items:
        runs = [r for row in item.rows for _, cell in row for r in cell] if isinstance(item, AnswerTable) else \
            [r for option in item.options for r in option] if isinstance(item, Choices) else \
            [r for row in item.rows for cell in row for r in cell] if isinstance(item, DataTable) else \
            item.runs if isinstance(item, Para) else []
        for run in runs:
            if run.formula:
                seen.setdefault(run.text, None)
    return list(seen)


def convert_formulas(items: list[Item], batch) -> None:
    latex = formulas(items)
    _CONVERTED.set({k: v for k, v in zip(latex, batch(latex), strict=True) if v is not None})
