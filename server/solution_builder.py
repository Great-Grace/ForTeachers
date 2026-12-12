"""The engine's result as the teacher's editable Solution: check list, step headings, answer, reference formulas,
proof checklist and figures.

Everything here reads a finished result; no model is called. The only calculation is `checked_label` (a CAS child
process per label), asked in the same order as the page is put together: step headings first, then the title, the
summary and the proof checklist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from server.diagrams import DiagramSpec, FunctionPlot, SourceFigure, function_figure
from server.doc_blocks import assemble_document
from server.latex_input import latex_to_open
from server.models import (
    KNOWN_AUDIENCES,
    Check,
    DocBlock,
    Problem,
    ProofReviewItem,
    Solution,
    SolutionReference,
    Step,
)
from server.presentation import (
    check_message,
    checked_label,
    format_answer,
    format_math,
    narration_markup,
    open_answer,
    open_latex,
    reference_answer,
)
from server.scene_drawing import scene_from_stage


def _as_math(text: str) -> str:
    """A bare formula the reader returned without $ delimiters, wrapped so the review item renders it as math;
    text that already has delimiters or carries Korean words is left as written."""
    return text if "$" in text or re.search(r"[가-힣]", text) else f"${text}$"


def figure_review(notes: list | None, step_numbers: dict[str, int]) -> list[ProofReviewItem]:
    """The steps whose lengths the drawn figure does not bear out (ADR-016 B1): measured at the figure's own
    coordinates, the relation does not hold. The figure may only be drawn in another position, so the teacher
    compares rather than the run failing."""
    items = []
    for note in notes or []:
        if not isinstance(note, dict) or not note.get("step"):
            continue
        number = step_numbers.get(note["step"])
        where = f"{number}단계" if number else "풀이"
        items.append(ProofReviewItem(
            id=f"figure-{note['step']}"[:100],
            text=(f"{where}의 길이 관계 {_as_math(str(note.get('math') or ''))}가 해설 그림의 좌표에서는 맞지 않습니다"
                  f"({note.get('figure', '')}). 그림의 배치가 문제와 같은지 확인해 주세요.")[:1000]))
    return items[:10]


def source_review(extracted, unused: list[str] | None = None) -> list[ProofReviewItem]:
    """The conditions the reader took as meant rather than as printed (origin derived: a misprint read as its one
    sensible reading), and the given conditions the released solution never uses (`unused`, fact ids the pipeline
    records), each as an item the teacher ticks after comparing it with the original."""
    facts = (extracted or {}).get("facts") or [] if isinstance(extracted, dict) else []
    items = []
    for fact in facts:
        if isinstance(fact, dict) and fact.get("id") in (unused or []):
            printed = str(fact.get("evidence") or fact.get("value") or "").strip()
            items.append(ProofReviewItem(
                id=f"unused-{fact['id']}"[:100],
                text=(f"풀이에 쓰이지 않은 원문 조건: {_as_math(printed)}. 조건과 질문을 맞게 나누어 읽었는지 "
                      f"원문과 비교해 확인해 주세요.")[:1000]))
    for fact in facts:
        if not isinstance(fact, dict) or fact.get("origin") != "derived":
            continue
        printed, meant = str(fact.get("evidence") or "").strip(), str(fact.get("value") or "").strip()
        if not meant:
            continue
        meant = _as_math(meant)
        text = (f"원문 표기: {_as_math(printed)} → 읽은 조건: {meant}. 오타를 바로잡아 읽은 것이 맞는지 확인해 주세요."
                if printed else f"원문에 없는 조건: {meant}. 원문과 맞는지 확인해 주세요.")
        items.append(ProofReviewItem(id=f"source-{fact.get('id') or len(items)}"[:100], text=text[:1000]))
    return items[:20]


def check_list(result, path: dict, is_proof: bool) -> list[Check]:
    """The teacher-facing check list: engine reports for the selected path plus the release notes."""
    statuses: dict[str, Literal["pass", "warning", "fail"]] = {
        "pass": "pass", "fail": "fail", "warning": "warning", "unsupported": "warning"}
    # Reports name their step as path/step since 2026-12-13; bare step ids are kept for results stored before
    targets = {path["id"], *(step["id"] for step in path["steps"]), *(f"{path['id']}/{step['id']}" for step in path["steps"])}
    provenance = result.provenance or {}
    checks: list[Check] = []
    for c in result.checks:
        check = Check(status=statuses[c["status"]], message=check_message(statuses[c["status"]], c["evidence"]))
        if c["target"] in targets and (check.status, check.message) not in {(k.status, k.message) for k in checks}:
            checks.append(check)
    if provenance.get("verification_level") == "cross_checked":
        checks.append(Check(status="pass", message="단계 수식은 계산으로 검산했고, 최종 답은 독립 풀이와 일치해요."))
    if is_proof:
        checks.append(Check(status="warning", message="증명은 자동으로 검증하지 않아요. 단계마다 근거가 맞는지 확인하고 "
                                                      "체크해야 승인할 수 있어요."))
    if graph_choice := provenance.get("graph_choice"):
        checks.append(Check(status="pass", message=f"구한 함수의 그래프 개형(시작값, 증감, 볼록)을 계산해 선생님이 확인한 "
                                                   f"{graph_choice['label']} 선지와 일치함을 확인했어요."))
    checks.append(Check(status="warning", message="설명 흐름과 학생 눈높이가 적절한지 직접 확인해 주세요."))
    return checks


# --- Figures ----------------------------------------------------------------------------------------------------
def scene_figure_blocks(illustration: dict) -> list[DocBlock]:
    """The checked scene as document figures: a staged scene opens the solution with its first stage and puts each
    later stage right after the step that draws it (stepRef), every block carrying the whole scene and its frame."""
    scene = scene_from_stage(illustration)
    if not scene.stages:
        return [DocBlock(id="figure-scene", kind="figure", diagram=scene)]
    blocks = [DocBlock(id="figure-scene", kind="figure", diagram=scene.model_copy(update={"frame": 0}))]
    for k in range(1, len(scene.stages)):
        blocks.append(DocBlock(id=f"figure-scene-{k}", kind="figure", diagram=scene.model_copy(update={"frame": k}),
                               stepRef=scene.stages[k].stepId or None))
    return blocks


def figure_blocks(problem: Problem, graph_choice: dict | None, facts: dict, answer,
                  illustration: dict | None = None) -> list[DocBlock]:
    """Figure blocks drawn from verified formulas: the solved function over a confirmed graph-choice range; else the
    explanation scene checked against its coordinates (F8), or, without one, the problem's own figure shown again
    when solving needed it; else the given function of a graph question."""
    if illustration and not graph_choice:
        try:
            return scene_figure_blocks(illustration)
        except ValueError:
            pass  # a scene the stored model cannot hold is left out like one that failed its checks
    if problem.needsFigure and problem.assets and not graph_choice:
        return [DocBlock(id="figure-source", kind="figure", diagram=SourceFigure(assetId=problem.assets[0].id))]
    if graph_choice and problem.graphChoice is not None:
        graph = problem.graphChoice
        return [DocBlock(id="figure-graph", kind="figure", diagram=DiagramSpec(
            functions=[FunctionPlot(expr=graph_choice["function"], var=graph.variable, start=graph.rangeStart,
                                    end=graph.rangeEnd, label=f"y={graph_choice['function']}")],
            xLabel=graph.variable if graph.variable.isalnum() else "x"))]
    diagram = function_figure(facts.get("facts", []), facts.get("goal", ""), answer)
    return [DocBlock(id="figure-graph", kind="figure", diagram=diagram)] if diagram is not None else []


def _caption_text(text: str) -> str:
    """Text a scene caption may hold, else nothing (a digit, a formula, an equals sign, over 40 characters;
    scene.py _caption_invalid)."""
    text = (text or "").strip()
    return "" if re.search(r"[0-9$=]", text) or len(text) > 40 else text


def captioned(figures: list[DocBlock], headings: dict[str, str], title: str) -> list[DocBlock]:
    """Every figure the page prints carries a caption (judged 2027-09: an uncaptioned drawing read as a stray
    picture): a stage without its own takes the title of the step that draws it, a scene without one the solution's
    title. Text a scene caption may not hold (`_caption_text`) is not used."""
    out = []
    for block in figures:
        scene = block.diagram
        if getattr(scene, "kind", None) == "scene":
            update: dict = {}
            if not (scene.caption or "").strip() and _caption_text(title):
                update["caption"] = _caption_text(title)
            if scene.stages and any(not (stage.caption or "").strip() for stage in scene.stages[1:]):
                update["stages"] = [stage if k == 0 or (stage.caption or "").strip()
                                    or not _caption_text(headings.get(stage.stepId or "", ""))
                                    else stage.model_copy(update={"caption": _caption_text(headings[stage.stepId])})
                                    for k, stage in enumerate(scene.stages)]
            if update:
                block = block.model_copy(update={"diagram": scene.model_copy(update=update)})
        out.append(block)
    return out


# --- Steps ------------------------------------------------------------------------------------------------------
def _last_value(math: str) -> str:
    """What a step's math ends in: the right side of its last relation, spaces removed."""
    return re.sub(r"\s+", "", re.split(r"<=|>=|=|<|>", str(math or "").split(",")[-1])[-1])


def answer_restatements(frame: str, path: dict, document: dict) -> set[str]:
    """The check steps the standard page leaves out: a step the solver marked as a check (not a key step) that only
    substitutes the answer back, because an earlier step's math already ends in the final answer and this one does
    not, and no trap or caution belongs to it. Judged 2027-09 (v5, twice): such steps read as the answer worked out
    twice. The engine's checks and the recheck reference keep every step; only the page drops them."""
    if frame != "standard":
        return set()
    answer = re.sub(r"\s+", "", str(path.get("final_answer") or ""))
    if not answer:
        return set()
    owned = {trap.get("step_id") for trap in path.get("traps") or [] if isinstance(trap, dict)}
    owned |= {m.get("step_id") for m in document.get("mistakes") or [] if isinstance(m, dict)}
    dropped: set[str] = set()
    reached = False
    for step in path.get("steps") or []:
        ends_in_answer = _last_value(step.get("math")) == answer
        if (step.get("role") == "check" and not step.get("key") and reached and not ends_in_answer
                and step.get("id") not in owned):
            dropped.add(step["id"])
        reached = reached or ends_in_answer
    return dropped


@dataclass(slots=True)
class Wording:
    """What the narration and the path say about each step, and what the label checks already said of a claim.

    Path names and step claims are internal; teachers see them only when they pass `checked_label`."""
    steps: list[dict]  # the selected path's steps, in order
    rows: dict[str, dict]  # narration rows by step id
    density: dict  # step id -> "full" | "brief" | "fold"
    problem_text: str  # the screen reads point names from it, as the page does (export_document)
    source_text: str  # what the pipeline solved (problem text, tables, figure facts): the numbers a label may use
    claims: dict[str, str | None] = field(default_factory=dict)  # a claim is checked once per step

    def math_before(self, number: int) -> str:
        """The math of the first `number` steps: the numbers a label of step `number` may carry."""
        return " ".join(str(earlier["math"] or "") for earlier in self.steps[:number])

    def row_heading(self, step: dict):
        return (self.rows.get(step["id"]) or {}).get("heading")


def _said_claim(wording: Wording, step: dict, number: int) -> str | None:
    if step["id"] not in wording.claims:
        wording.claims[step["id"]] = checked_label(step["claim"], wording.math_before(number), wording.source_text)
    return wording.claims[step["id"]]


def _folded_heading(wording: Wording, step: dict, number: int) -> str:
    """A folded step's short title: the one narrated for it, else its claim, each only when it passes the
    label checks, else none. Judged 2027-09: a formula with no title read as a stray line; never invented."""
    row_heading = wording.row_heading(step)
    seen = wording.math_before(number)
    if (isinstance(row_heading, str) and row_heading.strip()
            and (label := checked_label(row_heading, seen, wording.source_text)) is not None):
        return label
    return _said_claim(wording, step, number) or ""


def _said(wording: Wording, step: dict, number: int) -> str | None:
    """What the step does in words: its narrated heading, else its claim when that passes the checks a
    narrated sentence passes (the claim is the model's note to the verifier, never notation-checked)."""
    if wording.density.get(step["id"]) == "fold":
        return _folded_heading(wording, step, number) or None  # a fold title is not checked by the engine
    row_heading = wording.row_heading(step)
    if row_heading and str(row_heading).strip():
        return narration_markup(row_heading, wording.problem_text)
    return _said_claim(wording, step, number)


def _step_heading(wording: Wording, step: dict, number: int) -> str:
    # Never a bare "1단계" over an equation: a student cannot read what the step does from the counter.
    return _said(wording, step, number) or f"풀이 {number}"


def _path_label(wording: Wording, path: dict) -> str | None:
    """The path's name as a label, checked against the math of every step."""
    return checked_label(str(path.get("name") or ""), wording.math_before(len(wording.steps)), wording.source_text)


def _summary(wording: Wording, path: dict, document: dict) -> str:
    """One sentence on the approach: the narrated one; for an explanation recorded without it, what the
    first two steps do, else the path's name, else the first step that says anything. Never the neutral
    counters alone ("풀이 1 → 풀이 2" said nothing; folded steps have no heading)."""
    written = document.get("summary")
    if isinstance(written, str) and written.strip():
        return narration_markup(written.strip())
    opening = [text for n, step in enumerate(wording.steps[:2], 1) if (text := _said(wording, step, n))]
    if opening:
        return " → ".join(opening)
    return (_path_label(wording, path)
            or next((text for n, step in enumerate(wording.steps, 1) if (text := _said(wording, step, n))), ""))


def _title(wording: Wording, path: dict, document: dict) -> str:
    if written := document.get("title"):
        return narration_markup(written)
    return _path_label(wording, path) or "풀이"


def _steps(wording: Wording, narration: dict[str, str], open_mode: bool, variable: str, problem_type: str) -> list[Step]:
    """Every step of the path as the editable document holds it: a folded step keeps its formula under a short
    title and no sentence."""
    steps = []
    for number, step in enumerate(wording.steps, 1):
        folded = wording.density.get(step["id"]) == "fold"
        latex = (open_latex(step["math"]) if open_mode
                 else format_math(step["math"], variable, problem_type)) if step["math"] else None
        heading = _folded_heading(wording, step, number) if folded else _step_heading(wording, step, number)
        steps.append(Step(id=step["id"], heading=heading, body="" if folded else narration.get(step["id"], ""),
                          latex=latex))
    return steps


def _reference(open_mode: bool, answer, path: dict, steps: list[Step], variable: str,
               problem_type: str) -> tuple[str | None, dict[str, str]]:
    """The formulas a teacher's later edit is rechecked against: the answer and each step's math in the grammar.
    The open path stores what the engine checked; a catalog answer and its display LaTeX are read back into it."""
    if open_mode:
        ref_answer = answer if isinstance(answer, str) and answer.strip().lower() != "proof" else None
        return ref_answer, {step["id"]: step["math"] for step in path["steps"] if step["math"]}
    ref_answer = reference_answer(answer, problem_type, variable)
    return ref_answer, {s.id: conv for s in steps if s.latex and (conv := latex_to_open(s.latex)) is not None}


def build_solution(problem: Problem, frame: str, policy_version: int, source_text: str, result, path: dict,
                   checks: list[Check], is_proof: bool) -> Solution:
    """The engine result as the teacher's editable document: narrated steps, answer, reference formulas for
    later rechecks, the proof checklist and any figure drawn from the verified formulas."""
    provenance = result.provenance or {}
    open_mode = bool(provenance.get("open_mode"))
    graph_choice = provenance.get("graph_choice")
    facts = result.extracted or {}
    problem_type = facts.get("problem_type", "")
    variable = next((fact["value"] for fact in facts.get("facts", []) if fact["key"] == "variable"), "x")
    answer = path["final_answer"]
    document = result.document or {}

    narration = {row["source_step_id"]: narration_markup(row["explanation"], problem.text)
                 for row in result.narration}
    wording = Wording(steps=path["steps"], rows={row["source_step_id"]: row for row in result.narration},
                      density=provenance.get("step_density") or {}, problem_text=problem.text,
                      source_text=source_text)
    restated = answer_restatements(frame, path, document)
    steps = _steps(wording, narration, open_mode, variable, problem_type)
    shown_steps = [step for step in steps if step.id not in restated]

    ref_answer, ref_steps = _reference(open_mode, answer, path, steps, variable, problem_type)
    final_answer = open_answer(answer) if open_mode else format_answer(answer, problem_type, variable)
    if graph_choice:
        # The answer is the choice; the solved function stays in the steps. A teacher's edit of "②" is not
        # rechecked against the function.
        final_answer = f"{graph_choice['label']} ({final_answer}의 그래프)"
        ref_answer = None

    models = [row.get("response_model") or row["model"] for row in provenance.get("provider_results", [])
              if row.get("model")]
    audience = provenance.get("audience")
    solution = Solution(
        title=_title(wording, path, document),
        summary=_summary(wording, path, document),
        steps=shown_steps, finalAnswer=final_answer, verification=provenance["verification_level"],
        audience=audience if audience in KNOWN_AUDIENCES else None,
        depth=(provenance.get("profile") or {}).get("explain_depth"),
        checks=checks, status="draft", model=models[-1] if models else None,
        reference=SolutionReference(answer=ref_answer, steps=ref_steps),
        proofReview=[ProofReviewItem(id=step["id"], text=f"{n}단계 · {_step_heading(wording, step, n)}: 근거와 논리가 맞다")
                     for n, step in enumerate(path["steps"], 1)] if is_proof else [],
        sourceReview=(source_review(getattr(result, "extracted", None), provenance.get("unused_conditions"))
                      + figure_review(provenance.get("figure_lengths"),
                                      {step["id"]: n for n, step in enumerate(path["steps"], 1)}))[:20],
        generationId=getattr(result, "generation_id", None) or None, policyVersion=policy_version,
    )
    figures = captioned(figure_blocks(problem, graph_choice, facts, answer, getattr(result, "illustration", None)),
                        {step.id: step.heading or "" for step in steps}, solution.title)
    return solution.model_copy(update={
        "document": assemble_document(frame, solution, result.document, figures, problem.text)})
