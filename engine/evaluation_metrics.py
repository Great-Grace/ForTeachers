"""Assessment accounting and evidence provenance, independent of structural aliases."""
from __future__ import annotations

from typing import Final, Literal, TypedDict

METRICS: Final = ("source_semantics", "math_verification", "narration_structure",
                  "narration_semantics", "method_constraints", "teacher_preference", "export_identity")
STRUCTURAL: Final = ("completed", "fact_fidelity", "answer_accuracy", "local_math_verified",
                     "hard_constraints", "teacher_preference", "conditional_policy", "narration_fidelity")
OBSERVATIONS: Final = ("synthetic_replay", "http_substitute", "authored_live", "representative_live")
Status = Literal["assessed", "unsupported", "unassessed"]


class Metric(TypedDict):
    status: Status
    assessed: int
    unsupported: int
    unassessed: int
    numerator: int
    denominator: int
    rate: float | None


class Assessment(TypedDict):
    metric: str
    row_id: str
    result_hash: str
    status: Literal["pass", "fail", "unsupported", "unassessed"]
    assessor: str
    evidence: str


class Provenance(TypedDict, total=False):
    mode: str
    input_provenance: str


class ProviderReceipt(TypedDict):
    provenance: str


class Observation(TypedDict):
    observationKind: str | None
    provenance_conflict: bool
    conflicts: list[str]


def metric(passed: bool | None = None, *, unsupported: bool = False) -> Metric:
    status: Status = "unsupported" if unsupported else ("unassessed" if passed is None else "assessed")
    n = int(status == "assessed")
    return {"status": status, "assessed": n, "unsupported": int(status == "unsupported"),
            "unassessed": int(status == "unassessed"), "numerator": int(passed is True and n == 1),
            "denominator": n, "rate": float(passed is True) if n else None}


def external_assessment(records: list[Assessment], name: str, row_id: str, result_hash: str) -> Metric:
    """Only separate evaluator evidence bound to this exact output can assess quality."""
    matches = [r for r in records if r.get("metric") == name and r.get("row_id") == row_id
               and r.get("result_hash") == result_hash]
    if len(matches) != 1 or not matches[0].get("assessor") or not matches[0].get("evidence"):
        return metric()
    match matches[0].get("status"):
        case "pass":
            return metric(True)
        case "fail":
            return metric(False)
        case "unsupported":
            return metric(unsupported=True)
        case "unassessed":
            return metric()
    raise ValueError("Invalid evaluator assessment status")


def summarize(rows: list[dict[str, Metric]]) -> dict[str, Metric]:
    """Assessed denominators are distinct from planned row counts."""
    output: dict[str, Metric] = {}
    for name in METRICS:
        assessed = sum(row[name]["assessed"] for row in rows)
        unsupported = sum(row[name]["unsupported"] for row in rows)
        numerator = sum(row[name]["numerator"] for row in rows)
        output[name] = {
            "status": "assessed" if assessed else ("unsupported" if unsupported else "unassessed"),
            "assessed": assessed, "unsupported": unsupported,
            "unassessed": sum(row[name]["unassessed"] for row in rows),
            "numerator": numerator, "denominator": assessed,
            "rate": numerator / assessed if assessed else None,
        }
    return output


def observation(manifest_mode: str, declared: str | None, manifest_input: str | None,
                row_mode: str | None, row_input: str | None, provenance: Provenance,
                receipts: list[ProviderReceipt]) -> Observation:
    """Manifest labels cannot override actual provider and input provenance."""
    tags = {r.get("provenance") for r in receipts}
    kind = None
    provider_mode = None
    if tags and tags <= {"replay", "synthetic_fixture_seed"}:
        kind, provider_mode = "synthetic_replay", "replay"
    elif tags == {"http_substitute"}:
        kind, provider_mode = "http_substitute", "live"
    elif tags == {"openai_responses"}:
        provider_mode = "live"
        if row_input == "project_authored":
            kind = "authored_live"
        elif row_input == "representative":
            kind = "representative_live"
    conflicts = []
    if kind is None:
        conflicts.append("unknown_or_mixed_provider_provenance")
    modes = [manifest_mode, provenance.get("mode")]
    if row_mode is not None:
        modes.append(row_mode)
    if provider_mode is None or any(mode != provider_mode for mode in modes):
        conflicts.append("mode_provider_mismatch")
    if not manifest_input or row_input != manifest_input:
        conflicts.append("input_provenance_mismatch")
    if provenance.get("input_provenance", row_input) != row_input:
        conflicts.append("result_input_provenance_mismatch")
    if declared is not None and (declared not in OBSERVATIONS or declared != kind):
        conflicts.append("observation_kind_mismatch")
    return {"observationKind": kind, "provenance_conflict": bool(conflicts), "conflicts": conflicts}
