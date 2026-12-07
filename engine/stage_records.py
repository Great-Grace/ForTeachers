"""Durable, body-free evidence for existing pipeline stages."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Final

from contracts import (
    PROMPT_VERSION,
    SCHEMA_VERSION,
    ContractError,
    GenerationResult,
    stable_hash,
)
from stage_contract_adapter import Cost as Cost  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import FailureCode as FailureCode  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import Measurement as Measurement  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import RecordData as RecordData  # noqa: PLC0414 - explicit re-export
from stage_contract_adapter import (
    SourceEvidence as SourceEvidence,  # noqa: PLC0414 - explicit re-export
)
from stage_contract_adapter import StageState as StageState  # noqa: PLC0414 - explicit re-export

TERMINALS: Final[dict[StageState, str]] = {
    "completed": "draft_ready", "needs_review": "needs_review", "failed": "failed",
    "unsupported": "needs_review", "unavailable": "failed",
}
LEGACY_STATES: Final[dict[str, StageState]] = {
    "draft_ready": "completed", "needs_review": "needs_review",
    "needs_clarification": "needs_review", "failed": "failed", "budget_blocked": "failed",
    "unsupported": "unsupported",
}
FAILURE_CODES: Final[frozenset[FailureCode]] = frozenset({
    "source_invalid", "source_ambiguous", "source_semantic_mismatch", "provider_failure",
    "budget_blocked", "revision_conflict", "unsupported_verification", "narration_invalid",
    "render_failure", "above_audience", "unsupported_method", "contradictory_constraints", "unknown_forbidden_method",
    # A stage deadline ran out (the revise stage's 80 s); the caller asks the teacher to try again.
    "timeout",
})
STAGES: Final = frozenset({"extract", "compile", "explore", "crosscheck", "verify", "narrate", "revise", "transcribe", "locate", "classify", "illustrate", "pipeline"})
USAGE_FIELDS: Final = frozenset({
    "input_tokens", "output_tokens", "total_tokens", "cached_tokens",
    "cache_write_tokens", "reasoning_tokens",
})


def measured_usage(usage: Measurement | None) -> Measurement | None:
    """Copy only numeric usage evidence, never arbitrary provider metadata."""
    if usage is None:
        return None
    result: Measurement = {}
    for key in USAGE_FIELDS:
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            result[key] = value
    for key in ("input_tokens_details", "output_tokens_details"):
        if isinstance(usage.get(key), dict):
            details = usage[key]
            if isinstance(details, dict):
                result[key] = {name: count for name, count in details.items()
                               if name in USAGE_FIELDS and isinstance(count, int)
                               and not isinstance(count, bool) and count >= 0}
    return result


def source_reference(source) -> list[SourceEvidence]:
    """Use content identities and coordinates; exclude local paths and source text."""
    if source is None:
        return []
    return [{"document_hash": source["document_hash"], "page": source["page"],
             "crop": source["crop"], "text_span": source.get("text_span"),
             "image_hash": stable_hash(source["image_ref"]) if source.get("image_ref") else None}]


@dataclass(frozen=True, slots=True)
class StageRecord:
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
    record_version: str = "stage-record-v1"

    def __post_init__(self):
        if self.stage not in STAGES or self.status not in TERMINALS:
            raise ContractError("Unknown stage or stage state")
        if self.failure_code is not None and self.failure_code not in FAILURE_CODES:
            raise ContractError("Unknown failure code")
        expected = TERMINALS[self.status]
        if self.terminal_state != expected and LEGACY_STATES.get(self.terminal_state) != self.status:
            raise ContractError("Stage state does not map to legacy terminal")
        for value in (self.input_hash, self.output_hash):
            if value is not None and not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ContractError("Invalid stage hash")
        for value in (self.ordinal, self.attempt, self.policy_version):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ContractError("Invalid stage identity or version")
        if not math.isfinite(self.duration_ms) or self.duration_ms < 0:
            raise ContractError("Invalid stage duration")
        if self.record_id != f"{self.generation_id}:{self.ordinal}":
            raise ContractError("Stage record identity mismatch")
        if self.output_hash is None and self.artifact_refs:
            raise ContractError("Artifact requires an output hash")
        if self.usage != measured_usage(self.usage):
            raise ContractError("Usage contains nonmeasurement data")
        if self.record_version != "stage-record-v1":
            raise ContractError("Unknown stage record version")
        allowed_cost = {"actual_micro_usd", "basis", "usage_measured", "reservation_key", "status",
                        "reserved_micro_usd", "cost_micro_usd", "pricing_exact", "cost_basis",
                        "price_version", "provenance", "token_measurement", "currency", "cap_micro_usd",
                        "conservative_micro_usd", "committed_micro_usd", "global_committed_micro_usd",
                        "remaining_micro_usd", "usage_unknown"}
        if not isinstance(self.cost, dict) or self.cost.keys() - allowed_cost:
            raise ContractError("Unsafe stage cost evidence")
        for source in self.source_refs:
            if source.keys() != {"document_hash", "page", "crop", "text_span", "image_hash"}:
                raise ContractError("Unsafe stage source reference")
            if not re.fullmatch(r"[0-9a-f]{64}", source["document_hash"]):
                raise ContractError("Invalid source identity")

    @classmethod
    def from_dict(cls, value: RecordData) -> StageRecord:
        try:
            return cls(**value)
        except (TypeError, ValueError) as error:
            raise ContractError("Invalid stage record") from error

    def to_dict(self) -> RecordData:
        return asdict(self)


def make_record(result: GenerationResult, stage: str, input_hash: str, output_hash: str | None,
                duration_ms: float, *, status: StageState = "completed", failure_code: FailureCode | None = None,
                terminal_state: str | None = None, attempt: int = 1, model: str | None = None,
                usage: Measurement | None = None, cost: Cost | None = None) -> StageRecord:
    ordinal = len(result.stage_records) + 1
    return StageRecord(
        f"{result.generation_id}:{ordinal}", result.generation_id, ordinal, stage, attempt,
        status, terminal_state or TERMINALS[status], failure_code, input_hash, output_hash,
        model, PROMPT_VERSION, SCHEMA_VERSION, result.policy_version, source_reference(result.source),
        [f"{result.generation_id}:{stage}:{ordinal}:{output_hash}"] if output_hash else [],
        duration_ms, measured_usage(usage),
        cost or {"actual_micro_usd": 0, "basis": "local_no_api_cost", "usage_measured": False},
    )


def validate_event(event) -> None:
    """Telemetry has a closed vocabulary; body-bearing arbitrary fields are rejected."""
    allowed = {
        "generation_id", "stage", "event", "prompt_version", "schema_version", "input_hash",
        "output_hash", "route", "attempt", "usage", "model", "response_id", "latency_ms",
        "policy_version", "state", "status", "code", "stage_record",
    }
    if not isinstance(event, dict) or event.keys() - allowed:
        raise ContractError("Unsupported telemetry fields")
    if event.get("stage") not in STAGES:
        raise ContractError("Unknown event stage")
    if "usage" in event and event["usage"] != measured_usage(event["usage"]):
        raise ContractError("Unsafe telemetry usage")
    if "route" in event:
        route = event["route"]
        allowed_route = {"stage", "model", "reasoning_effort", "max_input_tokens",
                         "max_output_tokens", "schema_version", "price_version", "provider"}
        if not isinstance(route, dict) or route.keys() - allowed_route:
            raise ContractError("Unsafe telemetry route")
    if "stage_record" in event:
        record = StageRecord.from_dict(event["stage_record"])
        if record.generation_id != event.get("generation_id") or record.stage != event["stage"]:
            raise ContractError("Stage event identity mismatch")


class PipelineStop(Exception):
    """A run ends here with this state (failed, needs_review, ...); the stage runner raises it and stages catch it."""
    def __init__(self, state: str, reason: str, code: str | None = None):
        super().__init__(reason)
        self.state, self.reason = state, reason
        self.code = code

    @property
    def failure_code(self) -> str | None:
        return self.code
