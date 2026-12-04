"""Conversion from legacy solution presentation fields to DocBlock document."""

from __future__ import annotations

import re

from server.models import DocBlock, Solution
from server.presentation import narration_markup as markup
from server.presentation import open_latex

# The narration fallback used to title each step with its counter ("1단계") over a bare equation; a student cannot
# tell what the step does from that, so it is never written into a document.
BARE_STEP_HEADING = re.compile(r"\s*\d+\s*단계\s*")


def student_heading(heading: str | None) -> str | None:
    """A step heading as a student may read it: a bare counter is dropped rather than printed."""
    return None if heading and BARE_STEP_HEADING.fullmatch(heading) else heading

STATUS_HEADINGS: dict[str, str] = {
    "pass": "확인",
    "warning": "주의",
    "fail": "실패",
}


def solution_document(solution: Solution) -> list[DocBlock]:
    if solution.document:
        return solution.document

    blocks: list[DocBlock] = []

    for step in solution.steps:
        blocks.append(
            DocBlock(
                id=step.id,
                kind="step",
                edition="both",
                heading=student_heading(step.heading),
                body=step.body,
                latex=step.latex,
            )
        )

    blocks.append(
        DocBlock(
            id="answer",
            kind="answer",
            edition="both",
            body=solution.finalAnswer,
        )
    )

    for check in solution.checks:
        blocks.append(
            DocBlock(
                id=check.id,
                kind="teacher_note",
                edition="teacher",
                heading=STATUS_HEADINGS[check.status],
                body=check.message,
            )
        )

    return blocks


def _worth_showing(text: str | None) -> bool:
    """A student-visible check block says something. A lone ')' (or blank) block is dropped, not printed."""
    stripped = (text or "").strip()
    return bool(re.sub(r"[\s.,;:!?()\[\]{}\"'·…~`$\\]+", "", stripped))


# Every frame holds the cautions the explanation plan asked for (ADR-008: a trap the solution found becomes a caution
# after its step "in the standard and lesson frames too"). They were written and then left out of these two orders
# from 2026-10-20 until the QA of 2026-11-16 found 27 of them missing from one paper.
FRAME_ORDER: dict[str, tuple[str, ...]] = {
    "standard": ("concept", "lead_figure", "step", "figure", "mistake", "answer", "alternative", "check", "teacher_note"),
    "lesson": ("concept", "lead_figure", "step", "figure", "mistake", "check", "answer", "alternative", "teacher_note"),
    "mistakes": ("concept", "lead_figure", "step", "figure", "mistake", "answer", "alternative", "check", "teacher_note"),
}


def assemble_document(frame: str, solution: Solution, document: dict,
                      figures: list[DocBlock] | None = None, problem_text: str = "") -> list[DocBlock]:
    """Order generated blocks by frame (spec §4); empty optional blocks are omitted. figures are drawn from
    verified formulas, never written by the model. The problem text gives the screen the page's point names."""
    def narration_markup(text: str) -> str:
        return markup(text, problem_text)

    by_kind: dict[str, list[DocBlock]] = {kind: [] for kind in FRAME_ORDER["mistakes"]}
    if document.get("concept"):
        by_kind["concept"].append(DocBlock(id="concept", kind="concept", body=narration_markup(document["concept"])))
    legacy = solution_document(solution.model_copy(update={"document": []}))
    for block in legacy:
        by_kind[block.kind].append(block)
    if _worth_showing(document.get("check")):
        by_kind["check"].append(DocBlock(id="check", kind="check", body=narration_markup(document["check"])))
    for index, mistake in enumerate(document.get("mistakes") or []):
        by_kind["mistake"].append(DocBlock(
            id=f"mistake-{index + 1}", kind="mistake", category=mistake["category"], stepRef=mistake["step_id"],
            body=narration_markup(mistake["text"]),
            latex=open_latex(mistake["wrong_math"]) if mistake.get("wrong_math") else None))
    alternative = document.get("alternative") or {}
    if alternative.get("explanation"):  # a second verified path, written only for deep explanations (ADR-008)
        by_kind["alternative"].append(DocBlock(id="alternative", kind="alternative", heading="다른 풀이",
                                               body=narration_markup(alternative["explanation"])))
    if document.get("teacher_points"):
        by_kind["teacher_note"].insert(0, DocBlock(id="teacher-points", kind="teacher_note", edition="teacher",
                                                   heading="지도 포인트", body=narration_markup(document["teacher_points"])))
    # The explanation scene and the problem's own figure open the solution (F8); a graph of the answer follows it.
    # A staged scene's later stages name the step that draws them and follow it wherever the frame puts steps.
    step_figures: dict[str, list[DocBlock]] = {}
    for figure in figures or []:
        if figure.stepRef:
            step_figures.setdefault(figure.stepRef, []).append(figure)
            continue
        lead = figure.diagram is not None and figure.diagram.kind in ("scene", "source")
        by_kind["lead_figure" if lead else "figure"].append(figure)
    order = FRAME_ORDER.get(frame, FRAME_ORDER["standard"])
    ordered: list[DocBlock] = []
    for kind in order:
        for block in by_kind[kind]:
            ordered.append(block)
            if kind == "step" and block.id in step_figures:
                ordered.extend(step_figures.pop(block.id))
    if step_figures:
        # The step was folded out of the document: the figure still stands where that step would have been, after the
        # step that precedes it (before the answer when no step survives).
        at = max((index for index, block in enumerate(ordered) if block.kind == "step"), default=-1) + 1
        ordered[at:at] = [figure for figures in step_figures.values() for figure in figures]
    return ordered
