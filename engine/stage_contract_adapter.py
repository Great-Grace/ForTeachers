"""Adapters between experiment contracts and external contract formats."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Literal, TypedDict

from artifact_contracts import SourceRef as StageSourceRef
from artifact_contracts import StageArtifact
from pydantic import ValidationError

SCHEMA_VERSION = "harness-v1"
PROMPT_VERSION = "teacher-pipeline-v37"  # v37: the textbook-terms line names the cross product (외적) and its route, a normal vector with n·u=0 and n·v=0 (second 2022 수능 review, 2026-12-13); v36: a scene point says how it is shown (dot: named, coordinates, unnamed, open; one enum in place of show_coordinates), only points the texts name get a letter, only lengths they write are printed, and a problem that has its own figure is redrawn only to add what a step uses (2022 CSAT figure review, 2026-12-13); v35: a name a step brings in is defined in its math and no value is taken as a candidate and only confirmed, a point that must lie on a segment is shown to, 삼수선 정리 is named as a textbook route, a markedly shorter route the class knows may be the second path (shown as 다른 풀이), and crosscheck may report a shortcut (teacher cross-check of the 2022 수능 worksheet, 2026-12-13); v34: the standards offered are the class's (h3@22 is offered what h3 is) and the focus after @ is explained, the grammar reads P(2<=X<=5), A(1, 2), theta_1 and shows a rule by cases, narration may write a percent, an interval, a sample mean and a limit's approach as LaTeX, the encoded fields carry an example each, the sentence count and the formula_shown exception are stated, the page reader is told how to write (가) blanks and when a figure is needed; extract gets the problem's figure as its image (with a note on how to use it) and no input names the server's temporary figure file, a repair carries the rejected answer (previous_output), and the JSON-encoded-values sentence goes only to extract and explore with their own fields (2022 수능 dogfood, 2026-12-13); v33: a page's figures and tables are located by the reading model (locate stage), not the layout model (FIGURE_BOXES_EVAL, 2026-12-07); v32: a catalog check cites the facts it uses, the path's checks together every required fact (live run L, 2026-12-06); v31: reflect(P, M) mirrors a point in a point (live run K, 2026-12-06); v30: the register comes from the teacher's approved style rules (plain -다 by default), with their sentence-length and connective rules (ADR-016 A, 2026-12-06); v27: more constructions (a point on a circle, two circles meeting, a tangent point, shift, scale, external division, the centres of a triangle, two curves meeting; 2026-12-06); v26: the illustrate call may write a point as a construction (midpoint, foot, polar, focus, on a curve, ...) whose exact coordinates the code computes (FIGURE_STRATEGY step 3, 2026-12-05); v25: the illustrate call picks a stated function as @k from a functions list instead of retyping it, and is given the point names the problem and the steps use (FIGURE_STRATEGY step 1, 2026-12-05); v24: an obvious misprint is read as meant (origin derived, for the teacher to confirm), figure facts must be complete enough to solve without the figure (every labelled point's coordinates, polygon sides), choice answers name the circled number(s) with the value, figure choices are named in the solved text (QA 2026-11-24); v23: the page reader is told the text layer's numbers never make a page of answers, solutions or a cover into problems (내신 QA 2026-11-23); v22: a conic the problem states is drawn from its equation in x and y, its special points placed exactly (2026-11-21); v21: each new number or position in a step is made in that step, fold steps get a short title, check and cautions add what the steps do not say, textbook terms list in the shared contract, stage caps by form (judged 2027-09 re-narration, 2026-11-19)
STRING = {"type": "string"}
STRINGS = {"type": "array", "items": STRING}
# One description for the three fields that use it, with an example of each: agents sent bare, quoted and twice-quoted
# values (2022 수능 dogfood, 2026-12-13). contracts.decode_wire reads a formula sent without its quotes the same.
JSON_VALUE = {"type": "string", "description": "JSON-encoded value; decoded and checked locally. fact.value: "
              "\"x^2-4*x+3\", 12 or [1, 2]; check.parameters: {}; final_answer: \"② 800\". A formula sent without "
              "its quotes is read the same."}


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class SourceRef:
    document_hash: str
    page: int = 1
    crop: list[float] = field(default_factory=lambda: [0, 0, 1, 1])
    text_span: list[int] | None = None
    image_ref: str | None = None


def stage_artifact_from_json(payload: str) -> StageArtifact:
    """Read the additive stage envelope without changing provider wire contracts."""
    try:
        return StageArtifact.model_validate_json(payload)
    except ValidationError as error:
        raise ContractError("Invalid stage artifact") from error


def stage_source_from_ref(source: SourceRef, source_id: str) -> StageSourceRef:
    """Adapt a known source using an explicit identity, never invent one for legacy data."""
    return StageSourceRef.model_validate_json(json.dumps({
        "sourceId": source_id, "documentHash": "sha256:" + source.document_hash,
        "page": source.page, "crop": source.crop, "textSpan": source.text_span, "imageRef": source.image_ref,
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False))


@dataclass
class GenerationResult:
    generation_id: str
    state: str
    teacher_id: str
    policy_version: int
    source: dict | None = None
    extracted: dict | None = None
    candidates: list[dict] = field(default_factory=list)
    selected_path: dict | None = None
    narration: list[dict] = field(default_factory=list)
    document: dict = field(default_factory=dict)
    checks: list[dict] = field(default_factory=list)
    cost: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    reason: str | None = None
    human_review_pending: list[str] = field(default_factory=lambda: ["natural_language_logic", "real_teacher_fit"])

    stage_records: list[RecordData] = field(default_factory=list)
    stage_artifacts: dict[str, JsonValue] = field(default_factory=dict)
    failure_code: str | None = None
    illustration: dict | None = None  # the checked explanation scene (F8), when one helps

    def to_dict(self) -> dict:
        return asdict(self)


StageState = Literal["completed", "needs_review", "failed", "unsupported", "unavailable"]
FailureCode = Literal[
    "source_invalid", "source_ambiguous", "source_semantic_mismatch",
    "provider_failure", "budget_blocked", "revision_conflict",
    "unsupported_verification", "narration_invalid", "render_failure",
    "above_audience", "unsupported_method", "contradictory_constraints", "unknown_forbidden_method",
    "timeout",
]
type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]

type Measurement = dict[str, int | dict[str, int]]
type Cost = dict[str, str | int | float | bool | None]


class SourceEvidence(TypedDict):
    document_hash: str
    page: int
    crop: list[float]
    text_span: list[int] | None
    image_hash: str | None


class RecordData(TypedDict):
    record_id: str
    generation_id: str
    ordinal: int
    stage: str
    attempt: int
    status: StageState
    terminal_state: str
    failure_code: FailureCode | None
    input_hash: str
    output_hash: str | None
    model: str | None
    prompt_version: str
    schema_version: str
    policy_version: int
    source_refs: list[SourceEvidence]
    artifact_refs: list[str]
    duration_ms: float
    usage: Measurement | None
    cost: Cost
    record_version: str
