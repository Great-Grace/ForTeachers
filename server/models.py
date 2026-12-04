"""Validated camelCase browser contracts."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal, Self, assert_never
from uuid import uuid4

from pydantic import BeforeValidator, Field, JsonValue, ValidationInfo, field_validator, model_validator

from server.diagram_specs import Diagram
from server.stage_contracts import (
    Asset,
    Block,
    Choice,
    ContentBlock,
    Coordinate,
    Crop,
    Fingerprint,
    Identity,
    ImageBlock,
    MathBlock,
    Model,
    Passage,
    ProblemContent,
    SourceRef,
    Stage,
    StageArtifact,
    StageCheck,
    TableBlock,
    TextBlock,
    normalized_crop,
)

__all__ = [
    "AUDIENCE_IDS",
    "KNOWN_AUDIENCES",
    "LEGACY_AUDIENCES",
    "STYLE_LIMITS",
    "APIError",
    "Asset",
    "Audience",
    "Block",
    "BlockProposal",
    "Capabilities",
    "Check",
    "Choice",
    "ContentBlock",
    "Coordinate",
    "CreateWorksheet",
    "Crop",
    "DocBlock",
    "FeedbackEventInput",
    "Fingerprint",
    "Generate",
    "Granularity",
    "Identity",
    "ImageBlock",
    "Job",
    "JobInput",
    "MathBlock",
    "MethodChoice",
    "Model",
    "Passage",
    "PatchWorksheet",
    "PresentationItem",
    "PreviewWorksheet",
    "Problem",
    "ProblemContent",
    "RestoreWorksheet",
    "ReviseBlock",
    "Session",
    "Solution",
    "SolutionReference",
    "Source",
    "SourceRef",
    "Stage",
    "StageArtifact",
    "StageCheck",
    "Step",
    "StyleInput",
    "StyleRollback",
    "TableBlock",
    "TargetAudience",
    "TextBlock",
    "Transcribe",
    "User",
    "Worksheet",
    "normalized_crop",
    "semantic_input_fingerprint",
]

# A semester or a whole grade (ADR-006 amendment 3); the engine's curriculum_levels.AUDIENCES is the source.
AUDIENCE_IDS: tuple[str, ...] = (
    "m1s1",
    "m1s2",
    "m1",
    "m2s1",
    "m2s2",
    "m2",
    "m3s1",
    "m3s2",
    "m3",
    "h1s1",
    "h1s2",
    "h1",
    "h2s1",
    "h2s2",
    "h2",
    "h3",
)
KNOWN_AUDIENCES: set[str] = set(AUDIENCE_IDS)

# Course ids from before amendment 3, still in saved worksheets, solutions and versions: read as their successor.
LEGACY_AUDIENCES: dict[str, str] = {
    "common1": "h1s1", "common2": "h1s2", "algebra": "h2s1", "calculus1": "h2s2", "probability": "h2s2",
    "calculus2": "h3", "geometry": "h3",
}


def _current_audience(value: object) -> object:
    return LEGACY_AUDIENCES.get(value, value) if isinstance(value, str) else value


TargetAudience = Annotated[Literal[
    "m1s1",
    "m1s2",
    "m1",
    "m2s1",
    "m2s2",
    "m2",
    "m3s1",
    "m3s2",
    "m3",
    "h1s1",
    "h1s2",
    "h1",
    "h2s1",
    "h2s2",
    "h2",
    "h3",
], BeforeValidator(_current_audience)]

Audience = Annotated[Literal[
    "auto",
    "m1s1",
    "m1s2",
    "m1",
    "m2s1",
    "m2s2",
    "m2",
    "m3s1",
    "m3s2",
    "m3",
    "h1s1",
    "h1s2",
    "h1",
    "h2s1",
    "h2s2",
    "h2",
    "h3",
], BeforeValidator(_current_audience)]


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None):
        self.status, self.code, self.message = status, code, message
        self.headers = headers or {}
        super().__init__(message)


class User(Model):
    id: str
    email: str


class PresentationItem(Model):
    """New presentation items get IDs; reading old JSON never invents them."""

    id: str | None = Field(default_factory=lambda: str(uuid4()))

    @model_validator(mode="before")
    @classmethod
    def legacy_identity(cls, value: JsonValue, info: ValidationInfo) -> JsonValue:
        match value:
            case dict() as data:
                if info.mode == "json" and "id" not in data:
                    return {**data, "id": None}
                return data
            case str() | int() | float() | list() | None:
                return value
        assert_never(value)


class Check(PresentationItem):
    status: Literal["pass", "warning", "fail"]
    message: Annotated[str, Field(max_length=2000)]


class DocBlock(PresentationItem):
    kind: Literal["concept", "step", "answer", "check", "mistake", "teacher_note", "figure", "alternative"]
    edition: Literal["both", "teacher"] = "both"
    heading: Annotated[str, Field(max_length=1000)] | None = None
    body: Annotated[str, Field(max_length=10000)] = ""
    latex: Annotated[str, Field(max_length=10000)] | None = None
    stepRef: Annotated[str, Field(max_length=100)] | None = None
    category: Literal["concept", "condition", "case", "direction", "reading", "arithmetic"] | None = None
    edited: bool = False
    locked: bool = False
    diagram: Diagram | None = None  # a figure block's drawing (F4 graph, F8 scene), drawn deterministically

    @model_validator(mode="after")
    def figure_has_a_diagram(self) -> Self:
        if (self.kind == "figure") != (self.diagram is not None):
            raise ValueError("A figure block, and only a figure block, carries a diagram")
        return self

    @model_validator(mode="after")
    def step_reference_requirements(self) -> Self:
        if self.kind == "mistake":
            if self.category is None or self.stepRef is None:
                raise ValueError("Mistake block requires category and stepRef")
        elif self.kind == "figure":
            if self.category is not None:
                raise ValueError("A figure block must not have a category")
        elif self.category is not None or self.stepRef is not None:
            raise ValueError("Non-mistake block must not have category or stepRef")
        return self


class Step(PresentationItem):
    heading: Annotated[str, Field(max_length=1000)]
    body: Annotated[str, Field(max_length=10000)]
    latex: Annotated[str, Field(max_length=10000)] | None = None


class SolutionReference(Model):
    answer: Annotated[str, Field(max_length=2000)] | None = None
    steps: dict[str, Annotated[str, Field(max_length=2000)]] = Field(default={})


class ProofReviewItem(Model):
    """One proof step the teacher must confirm before approval: proofs are not verified automatically."""

    id: Annotated[str, Field(min_length=1, max_length=100)]
    text: Annotated[str, Field(max_length=1000)]
    confirmed: bool = False


class Solution(Model):
    title: Annotated[str, Field(max_length=1000)]
    summary: Annotated[str, Field(max_length=10000)]
    steps: Annotated[list[Step], Field(max_length=100)]
    finalAnswer: Annotated[str, Field(max_length=10000)]
    checks: Annotated[list[Check], Field(max_length=200)]
    status: Literal["draft", "approved"]
    audience: TargetAudience | None = None
    depth: Literal["short", "standard", "deep"] | None = None  # the explanation depth used (ADR-008)
    model: Annotated[str, Field(max_length=200)] | None = None
    artifact: StageArtifact | None = None
    contractStatus: Literal["legacy_unverified", "versioned"] = "legacy_unverified"
    verification: Literal["verified", "cross_checked", "needs_review"] | None = None
    document: Annotated[list[DocBlock], Field(max_length=300)] = Field(default=[])
    reference: SolutionReference | None = None
    acknowledgedChecks: Annotated[list[Annotated[str, Field(max_length=100)]], Field(max_length=200)] = Field(default=[])
    proofReview: Annotated[list[ProofReviewItem], Field(max_length=100)] = Field(default=[])
    # Conditions read as meant rather than as printed (a misprint), each for the teacher to compare with the original
    # before approval: the solution was checked against the reading, not against the page. Server-owned items.
    sourceReview: Annotated[list[ProofReviewItem], Field(max_length=20)] = Field(default=[])
    # The engine run this explanation came from and the style version it was made with (ADR-012); both empty for
    # a teacher-written explanation. A cached reuse keeps the original run's values. Server-owned like `model`.
    generationId: Annotated[str, Field(max_length=200)] | None = None
    policyVersion: Annotated[int, Field(ge=0)] | None = None
    # Made from figure facts (or graph-choice shapes) the teacher has not confirmed yet: shown on the draft, and
    # approval and export are refused until the facts are confirmed. Server-owned; set from the problem's state.
    unconfirmedFigureFacts: bool = False

    def proof_unconfirmed(self) -> bool:
        return any(not item.confirmed for item in self.proofReview)

    def source_unconfirmed(self) -> bool:
        return any(not item.confirmed for item in self.sourceReview)

    def approval_content(self) -> dict:
        """The explanation itself, without what can change under an approval (see server.worksheets.content)."""
        data = self.model_dump(exclude={"status", "acknowledgedChecks", "proofReview", "sourceReview",
                                        "unconfirmedFigureFacts"})
        for block in data["document"]:
            block.pop("locked", None)
        return data

    @model_validator(mode="after")
    def artifact_status(self) -> Self:
        if (self.artifact is not None) != (self.contractStatus == "versioned"):
            raise ValueError("Artifact and contract status disagree")
        return self


class GraphChoiceShape(Model):
    """What one graph choice shows, read by transcription and confirmed by the teacher (F3)."""

    label: Annotated[str, Field(min_length=1, max_length=4)]
    start: Literal["negative", "zero", "positive"]
    endVsStart: Literal["lower", "equal", "higher"]
    monotonic: Literal["increasing", "decreasing", "none"]
    concavity: Annotated[list[Literal["up", "down", "line"]], Field(min_length=1, max_length=4)]


class GraphChoice(Model):
    """A "which graph" problem: the plotted range and each choice's shape. The answer is the choice whose shape
    equals the solved function's computed shape."""

    variable: Annotated[str, Field(min_length=1, max_length=20)]
    rangeStart: Annotated[str, Field(min_length=1, max_length=40)]
    rangeEnd: Annotated[str, Field(min_length=1, max_length=40)]
    choices: Annotated[list[GraphChoiceShape], Field(min_length=2, max_length=5)]

    def engine_spec(self) -> dict:
        return {"var": self.variable, "from": self.rangeStart, "to": self.rangeEnd,
                "choices": [{"label": c.label, "start": c.start, "end_vs_start": c.endVsStart,
                             "monotonic": c.monotonic, "concavity": list(c.concavity)} for c in self.choices]}


class Problem(ProblemContent):
    id: Annotated[str, Field(min_length=1, max_length=100)]
    number: Annotated[str, Field(min_length=1, max_length=32)]
    text: Annotated[str, Field(max_length=20000)]
    memo: Annotated[str, Field(max_length=4000)] = ""
    # How deep this problem's explanation goes: "auto" lets the harness decide from the problem (ADR-008)
    depth: Literal["auto", "short", "standard", "deep"] = "auto"
    page: Annotated[int, Field(ge=1, le=60)] = 1
    confirmed: bool = False
    needsFigure: bool = False
    figureNote: Annotated[str, Field(max_length=1000)] = ""
    figureFacts: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=20)] = Field(default_factory=list)
    figureFactsConfirmed: bool = False
    graphChoice: GraphChoice | None = None
    figureCaptions: Annotated[dict[str, Annotated[str, Field(max_length=20)]], Field(max_length=12)] = Field(default={})
    # Where the page set each figure (asset id) or table (block id): beside the text on its right, or below it (F7)
    figureLayout: Annotated[dict[str, Literal["right", "below"]], Field(max_length=24)] = Field(default={})
    solution: Solution | None = None
    crop: Crop | None = None
    # On a placeholder waiting for its page to be read: how many circled choices the file's text layer shows for
    # this number (0 for none). The reading must return this number with this many choices (server.jobs).
    expectedChoices: Annotated[int, Field(ge=0, le=5)] | None = None
    # What the reading of this problem looks wrong by rule (server.read_checks), for the teacher to check before
    # confirming it. Written by the server on every save; a client's value is ignored.
    readIssues: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=8)] = Field(default_factory=list)
    inputFingerprint: Fingerprint | None = None
    artifacts: Annotated[list[StageArtifact], Field(max_length=20)] = Field(default_factory=list)

    def figure_facts_missing(self) -> bool:
        """Needs its figure and nothing was read from it (a text PDF's figure from the detector only): it cannot be
        solved safely until the teacher writes the conditions or says the figure is not needed."""
        return self.needsFigure and not self.figureFactsConfirmed and not self.figureFacts and self.graphChoice is None

    def figure_facts_unconfirmed(self) -> bool:
        """Needs its figure and has facts read from it that the teacher has not confirmed: a draft can be made from
        them, marked, and approved only once they are confirmed."""
        return self.needsFigure and not self.figureFactsConfirmed and bool(self.figureFacts or self.graphChoice)

    @field_validator("figureCaptions")
    @classmethod
    def validate_figure_captions(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 12:
            raise ValueError("At most 12 figure captions allowed")
        for v in value.values():
            if len(v) > 20:
                raise ValueError("Figure caption cannot exceed 20 characters")
        return value

    @model_validator(mode="after")
    def relationships(self) -> Self:
        self.validate_relationships(self.id)
        artifacts = self.artifacts + ([self.solution.artifact] if self.solution and self.solution.artifact else [])
        if any(artifact.problemId != self.id for artifact in artifacts):
            raise ValueError("Foreign problem artifact")
        if len({artifact.artifactId for artifact in self.artifacts}) != len(self.artifacts):
            raise ValueError("Duplicate artifact identity")
        return self

    @field_validator("crop")
    @classmethod
    def rectangle(cls, value: tuple[float, float, float, float] | None):
        if value is not None:
            _ = normalized_crop(value)
        return value


def semantic_input_fingerprint(problem: Problem) -> str:
    """Hash semantic input, not numbering, layout, verification or artifact identity."""
    value = {
        "text": problem.text, "memo": problem.memo, "subject": problem.subject, "curriculum": problem.curriculum,
        "blocks": [block.model_dump(mode="json", exclude={"id", "sourceRefs"}) for block in problem.blocks],
        "passages": [passage.model_dump(mode="json") for passage in problem.passages],
        "choices": [choice.model_dump(mode="json") for choice in problem.choices],
        "assets": [{"id": asset.id, "contentHash": asset.contentHash, "mediaType": asset.mediaType}
                   for asset in problem.assets],
    }
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


class SkippedForm(Model):
    """A file that holds the same paper twice (a 수능 original's 홀수형 and 짝수형): the pages of the second form
    are left out, and the screen says which form was kept."""
    kept: Annotated[str, Field(max_length=20)]
    skipped: Annotated[str, Field(max_length=20)]
    pages: Annotated[list[Annotated[int, Field(ge=1, le=60)]], Field(max_length=60)]


class Source(Model):
    name: str
    kind: Literal["pdf", "image", "text"]
    pageCount: int
    url: str
    sourceId: Identity | None = None
    documentHash: Fingerprint | None = None
    # Why the file's pages wait to be read from their images (the screen says so): a scan with no text layer, a
    # text layer of unmapped codes, a text layer that lost its math, a 한글/Word file drawn to PDF, or any other
    # text PDF (layer: its text is never trusted as the problems', server.uploads).
    unreadable: Literal["scan", "codes", "math", "office", "layer"] | None = None
    skippedForm: SkippedForm | None = None


class Worksheet(Model):
    id: str
    title: str
    revision: int
    frame: Literal["standard", "lesson", "mistakes"] = "standard"
    audience: Audience = "auto"
    source: Source | None = None
    problems: list[Problem] = Field(default_factory=list)
    updatedAt: str
    jobId: str | None = None


class CreateWorksheet(Model):
    title: Annotated[str, Field(min_length=1, max_length=200)]


def _unique_problems(value: list[Problem] | None) -> list[Problem] | None:
    if value is not None and len({p.id for p in value}) != len(value):
        raise ValueError("Duplicate problem IDs")
    return value


class PatchWorksheet(Model):
    revision: Annotated[int, Field(ge=1)]
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    frame: Literal["standard", "lesson", "mistakes"] | None = None
    audience: Audience | None = None
    problems: Annotated[list[Problem], Field(max_length=100)] | None = None

    @field_validator("problems")
    @classmethod
    def unique_problems(cls, value: list[Problem] | None):
        return _unique_problems(value)


class PreviewWorksheet(Model):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    frame: Literal["standard", "lesson", "mistakes"]
    problems: Annotated[list[Problem], Field(max_length=100)]

    @field_validator("problems")
    @classmethod
    def unique_problems(cls, value: list[Problem]):
        return _unique_problems(value)


class RestoreWorksheet(Model):
    revision: Annotated[int, Field(ge=1)]
    fromRevision: Annotated[int, Field(ge=1)]


class Generate(Model):
    revision: Annotated[int, Field(ge=1)]
    problemIds: Annotated[list[str], Field(min_length=1, max_length=100)]

    @field_validator("problemIds")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Duplicate problem IDs")
        return value


class Transcribe(Model):
    revision: Annotated[int, Field(ge=1)]


class ReviseBlock(Model):
    revision: Annotated[int, Field(ge=1)]
    problemId: Annotated[str, Field(min_length=1, max_length=100)]
    blockId: Annotated[str, Field(min_length=1, max_length=100)]
    instruction: Annotated[str, Field(min_length=1, max_length=300)]


class BlockProposal(Model):
    blockId: str
    heading: str | None
    body: str


Granularity = Literal["coarse", "normal", "fine"]
# Caps generous enough that the style service, not the generic 422, names the rule a long input broke.
STYLE_LIMITS = {"instructions": 500, "emphasis_count": 8, "emphasis_length": 20}


class StyleInput(Model):
    """PUT /api/style: the whole policy, pinned to the version the teacher was looking at (ADR-012)."""
    expectedVersion: Annotated[int, Field(ge=0)]
    granularity: Granularity
    emphasis: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=100)]
    instructions: Annotated[str, Field(max_length=5000)]
    methods: Annotated[dict[Annotated[str, Field(max_length=200)], Literal["prefer", "avoid"]], Field(max_length=200)]


class StyleRollback(Model):
    version: Annotated[int, Field(ge=1)]


class MethodChoice(Model):
    """"다음엔 이 방법으로" (prefer, with the candidate path) or "이 방법은 피하고 싶어요" (avoid)."""
    choice: Literal["prefer", "avoid"]
    pathId: Annotated[str, Field(min_length=1, max_length=200)] | None = None

    @model_validator(mode="after")
    def prefer_names_a_path(self) -> Self:
        if (self.choice == "prefer") != (self.pathId is not None):
            raise ValueError("prefer needs a pathId; avoid takes none")
        return self


class FeedbackEventInput(Model):
    """A teacher signal the server cannot see on its own: an AI proposal taken or refused."""
    worksheetId: Annotated[str, Field(min_length=1, max_length=100)]
    problemId: Annotated[str, Field(min_length=1, max_length=100)]
    kind: Literal["assist_accepted", "assist_rejected"]
    blockId: Annotated[str, Field(min_length=1, max_length=100)]
    instruction: Annotated[str, Field(max_length=1000)]


MissedCause = Literal["figure", "changed", "unverified", "source", "transient", "limit", "audience", "narration",
                      "style", "unknown"]


class MissedProblem(Model):
    """A problem a generation job left without a draft, and why (shown on that problem). `reason` is the coarse
    class older jobs were stored with; `cause` is the kind the screen shows (server.reasons), and `message` the
    teacher-facing sentence with the next step."""
    problemId: str
    reason: Literal["figure", "unverified", "changed", "failed"]
    cause: MissedCause = "unknown"
    message: str = ""

    @model_validator(mode="before")
    @classmethod
    def _cause_from_reason(cls, data: object) -> object:
        # Jobs stored before causes existed: a figure, unverified or changed reason is its own kind; failed is unexplained.
        if isinstance(data, dict) and "cause" not in data and data.get("reason") in ("figure", "unverified", "changed"):
            return {**data, "cause": data["reason"]}
        return data


class Job(Model):
    id: str
    state: Literal["queued", "running", "completed", "failed"]
    completed: int
    total: int
    message: str = ""
    worksheetId: str
    kind: Literal["generate", "transcribe", "figures"] = "generate"
    missed: list[MissedProblem] = Field(default_factory=list)


class JobInput(Model):
    problems: list[Problem]
    frame: Literal["standard", "lesson", "mistakes"]
    audience: Audience = "auto"
    policyVersion: Annotated[int, Field(ge=1)] = 1
    policyHash: Fingerprint | None = None
    policySnapshot: dict[str, object] | None = None


class Capabilities(Model):
    generation: bool
    extraction: bool
    reason: str | None


class Session(Model):
    user: User | None
    capabilities: Capabilities
