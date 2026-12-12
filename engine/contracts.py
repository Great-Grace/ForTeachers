"""Versioned, provider-independent contracts for the local quality harness."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any

from curriculum_levels import STAGES, normalize_audience
from stage_contract_adapter import JSON_VALUE as JSON_VALUE  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import (
    PROMPT_VERSION as PROMPT_VERSION,  # noqa: PLC0414 - explicit re-export
)
from stage_contract_adapter import (
    SCHEMA_VERSION as SCHEMA_VERSION,  # noqa: PLC0414 - explicit re-export
)
from stage_contract_adapter import STRING as STRING  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import STRINGS as STRINGS  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import (
    ContractError as ContractError,  # noqa: PLC0414 - explicit re-export
)
from stage_contract_adapter import (
    GenerationResult as GenerationResult,  # noqa: PLC0414 - explicit re-export
)
from stage_contract_adapter import SourceRef as SourceRef  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import (
    stage_artifact_from_json as stage_artifact_from_json,  # noqa: PLC0414 - explicit re-export
)
from stage_contract_adapter import (
    stage_source_from_ref as stage_source_from_ref,  # noqa: PLC0414 - explicit re-export
)

# The vocabulary of a solution path: what a step can be for, and the kinds of pitfall a path can name.
TRAP_KINDS = ("extraneous_root", "domain_restriction", "endpoint_comparison", "case_split", "sign_condition",
              "equality_condition", "rounding", "index_boundary")
STEP_ROLES = ("setup", "key", "compute", "check")


def rejected(message: str, details: list[str]) -> ContractError:
    """A stage output refused with its reasons (at most 20), which the repair call is shown."""
    error = ContractError(message)
    error.details = details[:20]
    return error


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def stable_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def require_keys(data: dict, required: set[str], optional: set[str] = frozenset()) -> None:
    if not isinstance(data, dict) or not required <= data.keys() or data.keys() - required - optional:
        raise ContractError(f"Invalid object fields: expected {sorted(required)}")


def text_field(value: Any, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()) or len(value) > 20000:
        raise ContractError(f"Invalid {name}")
    return value


@dataclass
class IngestedProblem:
    text: str
    source: SourceRef
    image_path: str | None = None
    input_kind: str = "text"
    transform: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Fact:
    id: str
    key: str
    value: Any
    origin: str
    evidence: str
    source: SourceRef

    @classmethod
    def from_dict(cls, d: dict) -> Fact:
        require_keys(d, {"id", "key", "value", "origin", "evidence", "source"})
        if d["origin"] not in ("explicit_text", "explicit_mark", "derived"):
            raise ContractError("Invalid fact origin")
        for key in ("id", "key", "evidence"):
            text_field(d[key], key)
        canonical_json(d["value"])
        return cls(d["id"], d["key"], d["value"], d["origin"], d["evidence"], source_from_dict(d["source"]))


def source_from_dict(d: dict) -> SourceRef:
    require_keys(d, {"document_hash", "page", "crop", "text_span", "image_ref"})
    if isinstance(d["page"], bool) or not isinstance(d["page"], int) or d["page"] < 1:
        raise ContractError("Invalid page")
    crop = d["crop"]
    if (not isinstance(crop, list) or len(crop) != 4 or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in crop) or
            not (0 <= crop[0] < crop[2] <= 1 and 0 <= crop[1] < crop[3] <= 1)):
        raise ContractError("Invalid crop")
    span = d["text_span"]
    if span is not None and (not isinstance(span, list) or len(span) != 2 or
            any(isinstance(x, bool) or not isinstance(x, int) for x in span) or not 0 <= span[0] < span[1]):
        raise ContractError("Invalid text span")
    text_field(d["document_hash"], "document_hash")
    if d["image_ref"] is not None:
        text_field(d["image_ref"], "image_ref")
    return SourceRef(**d)


@dataclass
class ExtractedFacts:
    problem_type: str
    goal: str
    facts: list[Fact]
    unknowns: list[str] = field(default_factory=list)
    multiple_problems: bool = False
    audience: str = "h1s1"

    def values(self) -> dict:
        return {f.key: f.value for f in self.facts}

    @classmethod
    def from_dict(cls, d: dict) -> ExtractedFacts:
        require_keys(d, {"problem_type", "goal", "facts", "unknowns", "multiple_problems"}, {"audience"})
        text_field(d["problem_type"], "problem_type")
        text_field(d["goal"], "goal")
        if not isinstance(d["multiple_problems"], bool) or not isinstance(d["facts"], list) or not 1 <= len(d["facts"]) <= 64:
            raise ContractError("Invalid extracted facts")
        if not isinstance(d["unknowns"], list) or any(not isinstance(s, str) for s in d["unknowns"]):
            raise ContractError("Invalid unknowns")
        audience = normalize_audience(d.get("audience", "h1s1"))
        if audience not in {a["id"] for a in STAGES}:
            raise ContractError(f"Invalid audience: {audience}")
        facts = [Fact.from_dict(f) for f in d["facts"]]
        if len({f.id for f in facts}) != len(facts):
            raise ContractError("Duplicate facts")
        return cls(d["problem_type"], d["goal"], facts, d["unknowns"], d["multiple_problems"], audience)


@dataclass(frozen=True)
class CheckSpec:
    kind: str
    parameters: dict = field(default_factory=dict)
    source_fact_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class GeneratedStep:
    id: str
    move: str
    claim: str
    math: str
    depends_on: list[str]
    checks: list[CheckSpec]
    standard: str = "PRIOR"
    key: bool = False  # carries the problem's central idea; always explained in full whatever the audience
    role: str = "compute"  # setup, key, compute or check (ADR-008); older outputs derive it from key


@dataclass
class GeneratedPath:
    id: str
    name: str
    moves: list[str]
    steps: list[GeneratedStep]
    final_answer: Any
    verified: bool = False
    # Where students go wrong in this path: [{step_id, kind, note}] (ADR-008), tied to its steps. A trap may
    # also carry confirmed=True: only the open verifier sets it, on a step where it saw the solution set lose a
    # root or a case (the note of a trap the verifier added itself is empty). No key means not confirmed, so
    # paths recorded before the flag read the same.
    traps: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> GeneratedPath:
        require_keys(d, {"id", "name", "moves", "steps", "final_answer"}, {"verified", "traps"})
        for name in ("id", "name"):
            text_field(d[name], name)
        if not isinstance(d["moves"], list) or not d["moves"] or any(not isinstance(m, str) for m in d["moves"]):
            raise ContractError("Invalid moves")
        if not isinstance(d["steps"], list) or not 1 <= len(d["steps"]) <= 24:
            raise ContractError("Invalid steps")
        seen: set[str] = set()
        steps = []
        for s in d["steps"]:
            require_keys(s, {"id", "move", "claim", "math", "depends_on", "checks"}, {"standard", "key", "role"})
            for key in ("id", "move", "claim"):
                text_field(s[key], key)
            text_field(s["math"], "math", allow_empty=True)
            standard = text_field(s["standard"], "standard") if "standard" in s else "PRIOR"
            if not isinstance(s.get("key", False), bool):
                raise ContractError("Invalid key flag")
            role = s.get("role") or ("key" if s.get("key") else "compute")
            if role not in STEP_ROLES:
                raise ContractError("Invalid step role")
            if s["id"] in seen or not isinstance(s["depends_on"], list) or not set(s["depends_on"]) <= seen:
                raise ContractError("Duplicate step or invalid dependency")
            if not isinstance(s["checks"], list):
                raise ContractError("Invalid step checks")
            checks = []
            for c in s["checks"]:
                require_keys(c, {"kind", "parameters", "source_fact_ids"})
                text_field(c["kind"], "check kind")
                if not isinstance(c["parameters"], dict):
                    raise ContractError(f"Invalid check parameters in step {s['id']}: parameters must be a JSON object "
                                        "(an encoded one in a string), not a sentence; put words in the claim")
                if not isinstance(c["source_fact_ids"], list) or any(not isinstance(i, str) for i in c["source_fact_ids"]):
                    raise ContractError(f"Invalid check sources in step {s['id']}: source_fact_ids must be a list of fact ids")
                checks.append(CheckSpec(**c))
            seen.add(s["id"])
            steps.append(GeneratedStep(s["id"], s["move"], s["claim"], s["math"], s["depends_on"], checks, standard,
                                       s.get("key", False) or role == "key", role))
        if set(d["moves"]) != {s.move for s in steps}:
            raise ContractError("Path/step methods mismatch")
        canonical_json(d["final_answer"])
        traps = []
        for trap in d.get("traps") or []:
            require_keys(trap, {"step_id", "kind", "note"}, {"confirmed"})
            if trap["step_id"] not in seen or trap["kind"] not in TRAP_KINDS:
                raise ContractError("Trap must name a step of this path and a known kind")
            # A path read from a model's output is never confirmed, whatever it says of itself: the key is dropped
            traps.append({"step_id": trap["step_id"], "kind": trap["kind"],
                          "note": text_field(trap["note"], "trap note", allow_empty=True)[:300]})
        return cls(d["id"], d["name"], d["moves"], steps, d["final_answer"], False, traps)


@dataclass(frozen=True)
class CheckReport:
    target: str
    kind: str
    status: str
    evidence: str
    verifier_version: str = "math-v1"


@dataclass(frozen=True)
class RouteSpec:
    stage: str
    model: str
    reasoning_effort: str
    max_input_tokens: int
    max_output_tokens: int
    schema_version: str = SCHEMA_VERSION
    price_version: str = "openai-standard-2026-10-13"
    provider: str = "openai"


@dataclass(frozen=True)
class CallSpec:
    stage: str
    route: RouteSpec
    payload: dict
    response_schema: dict
    request_key: str
    # A per-call request deadline in seconds; None uses the provider's own. The revise stage sets 80 s so a block
    # suggestion stops well inside the 100 s proxy limit (ADR-011).
    timeout: float | None = None
    # Groups of keys of the user JSON that many calls send unchanged, most stable first (the contract and method
    # catalog, then the audience's standards). A provider with prompt caching sends each group first as its own
    # cached block. It is a hint about how to send the same input, so it is not part of input_hash.
    shared: tuple[tuple[str, ...], ...] = ()

    @property
    def input_hash(self) -> str:
        payload = dict(self.payload)
        if payload.get("image_hash"):
            payload.pop("image_path", None)
        return stable_hash({"stage": self.stage, "route": asdict(self.route), "payload": payload, "schema": self.response_schema})


@dataclass
class ProviderResult:
    output: dict | None
    status: str = "completed"
    usage: dict | None = None
    response_id: str | None = None
    model: str | None = None
    latency_ms: float | None = None
    error_code: str | None = None
    error_message: str | None = None
    provenance: str = "replay"
    # Undecodable model text, kept only for the local rejected-output diagnosis file, never telemetry.
    raw_text: str | None = None
    # Whether the answer came with a thinking block, where the provider reports it (Anthropic): Sonnet 5.5 skips
    # thinking below xhigh, so effort alone does not say whether a stage reasoned (2026-10-22)
    thought: bool | None = None
    # The provider turned the request away before running it (providers.ProviderError.refused): nothing was charged.
    refused: bool = False


@dataclass
class GenerationRequest:
    teacher_id: str
    domain_id: str
    text: str | None = None
    catalog_id: str | None = None
    source: dict | None = None
    direction: dict = field(default_factory=dict)
    teacher_policy: dict | None = None
    mode: str = "replay"
    idempotency_key: str = ""
    variant: str = "compiled"
    problem_family: str = ""
    confirmed_facts_hash: str | None = None

    def validate(self) -> None:
        if sum(v is not None for v in (self.text, self.catalog_id, self.source)) != 1:
            raise ContractError("Exactly one problem input is required")
        text_field(self.teacher_id, "teacher_id")
        text_field(self.domain_id, "domain_id")
        if self.mode not in ("replay", "live", "dev") or self.variant not in ("raw", "compiled", "rag"):
            raise ContractError("Invalid execution mode or variant")
        if not isinstance(self.direction, dict) or self.teacher_policy is not None and not isinstance(self.teacher_policy, dict):
            raise ContractError("Invalid teacher policy/direction")
        if self.text is not None:
            text_field(self.text, "text")
        if self.catalog_id is not None:
            text_field(self.catalog_id, "catalog_id")
        if self.source is not None and not isinstance(self.source, dict):
            raise ContractError("Invalid source")


def object_schema(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


SOURCE_SCHEMA = object_schema({"document_hash": STRING, "page": {"type": "integer"}, "crop": {"type": "array", "items": {"type": "number"}}, "text_span": {"anyOf": [{"type": "array", "items": {"type": "integer"}}, {"type": "null"}], "description": "Return null for text fact quotations. The host resolves exact character offsets from verbatim evidence; do not estimate indices or copy the whole-input span."}, "image_ref": {"anyOf": [STRING, {"type": "null"}]}})
FACTS_SCHEMA = object_schema({"problem_type": STRING, "goal": STRING, "facts": {"type": "array", "items": object_schema({"id": STRING, "key": STRING, "value": JSON_VALUE, "origin": {"type": "string", "enum": ["explicit_text", "explicit_mark", "derived"]}, "evidence": STRING, "source": SOURCE_SCHEMA})}, "unknowns": {"type": "array", "items": STRING, "description": "Missing, illegible or ambiguous source conditions only. A variable or requested answer to solve is not a missing condition. Use [] when the source defines a complete problem."}, "multiple_problems": {"type": "boolean"}, "audience": {"type": "string", "enum": [a["id"] for a in STAGES], "description": "Earliest semester (see audience_guide) whose units cover this problem's core content; independent of any requested audience"}})
CHECK_SCHEMA = object_schema({"kind": STRING, "parameters": JSON_VALUE, "source_fact_ids": STRINGS})
STEP_SCHEMA = object_schema({"id": STRING, "move": STRING, "claim": STRING, "math": STRING, "standard": {"type": "string", "description": "Curriculum standard code this step uses, from the provided list, or PRIOR"}, "key": {"type": "boolean", "description": "true for the one or two steps that carry this problem's central idea or decisive reasoning (choosing a condition, a case split, the main transformation); false for routine computation"}, "role": {"type": "string", "enum": list(STEP_ROLES), "description": "setup: names unknowns or restates a condition as an equation; key: the central idea (same steps as key=true); compute: routine calculation; check: confirms the result against a condition"}, "depends_on": STRINGS, "checks": {"type": "array", "items": CHECK_SCHEMA}})
TRAP_SCHEMA = object_schema({"step_id": STRING, "kind": {"type": "string", "enum": list(TRAP_KINDS)}, "note": {"type": "string", "description": "One short Korean sentence: what students get wrong at this step and why it matters here"}})
PATH_SCHEMA = object_schema({"id": STRING, "name": STRING, "moves": STRINGS, "steps": {"type": "array", "items": STEP_SCHEMA}, "final_answer": JSON_VALUE, "traps": {"type": "array", "items": TRAP_SCHEMA, "description": "Only real pitfalls of this problem at a named step (a root to discard, a restricted domain, comparing endpoints, a case split, a sign or equality condition, rounding, a term or index that does not follow the general formula); empty when the problem has none"}})
EXPLORE_SCHEMA = object_schema({"paths": {"type": "array", "items": PATH_SCHEMA}})
NARRATE_SCHEMA = object_schema({"steps": {"type": "array", "items": object_schema({"source_step_id": STRING, "explanation": STRING})}})


def _flexible(text: str):
    """A JSON-encoded value, or the bare text when a model skipped the encoding (`sqrt(13)` for `"sqrt(13)"`).

    Claude returned unencoded answer strings in 15 of 47 dev runs (2026-10-18). The text is still checked by
    the fact and answer validators downstream, so accepting it only removes a wire-format rejection.
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        if not text.strip():
            raise
        return text.strip()


def decode_wire(stage: str, output: dict) -> dict:
    """Flexible JSON values use strings in strict API schemas, native values internally."""
    value = json.loads(canonical_json(output))
    if stage == "extract":
        for fact in value.get("facts", []):
            if isinstance(fact.get("value"), str):
                fact["value"] = _flexible(fact["value"])
    elif stage == "explore":
        for path in value.get("paths", []):
            if isinstance(path.get("final_answer"), str):
                path["final_answer"] = _flexible(path["final_answer"])
            for step in path.get("steps", []):
                for check in step.get("checks", []):
                    if isinstance(check.get("parameters"), str):
                        try:
                            check["parameters"] = json.loads(check["parameters"])
                        except ValueError:
                            pass  # left as text: the explore contract rejects it with feedback the retry can use
    elif stage == "illustrate":
        scene_from_wire(value)
    return value


def scene_from_wire(scene: dict) -> dict:
    """The illustrate wire lists each point's curves on the point (scene.SCENE_SCHEMA); the scene keeps them as a
    top-level on_curves list of {point, curve}. A point's dot (named, coordinates, unnamed, open) becomes the scene's
    show_coordinates, named and open. A scene already in that shape (recorded, or a provider that skipped
    the wire) is left alone."""
    points = scene.get("points")
    if not isinstance(points, list):
        return scene
    found = []
    for point in points:
        if isinstance(point, dict) and "dot" in point:
            dot = point.pop("dot")
            point["show_coordinates"] = dot == "coordinates"
            point["named"] = dot not in ("unnamed", "open")
            point["open"] = dot == "open"
        if isinstance(point, dict) and "on_curves" in point:
            curves = point.pop("on_curves")
            found += [{"point": point.get("name", ""), "curve": curve} for curve in (curves if isinstance(curves, list) else [])]
    if "on_curves" not in scene or found:
        scene["on_curves"] = [*(scene.get("on_curves") or []), *found]
    return scene


def scene_to_wire(scene: dict) -> dict:
    """The inverse of scene_from_wire, so a scene validates against the wire schema."""
    on_curves = scene.pop("on_curves", None) or []
    for point in scene.get("points") or []:
        if isinstance(point, dict):
            shown = point.pop("show_coordinates", False)
            named, hollow = point.pop("named", True), point.pop("open", False)
            point["dot"] = "open" if hollow else "unnamed" if not named else "coordinates" if shown else "named"
            point["on_curves"] = [item.get("curve") for item in on_curves
                                  if isinstance(item, dict) and item.get("point") == point.get("name")]
    return scene
