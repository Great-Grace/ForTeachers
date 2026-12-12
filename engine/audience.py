"""Audience resolution, prompt context and curriculum standard checks."""
from __future__ import annotations

import json
from typing import Any

from contracts import CheckReport, ContractError
from curriculum_levels import (
    AUDIENCES,
    MATH_2022_PATH,
    OP_CONCEPTS,
    PLACEMENT_2022_PATH,
    PRIOR,
    STAGES,
    above_audience_ops,
    audience_ceiling,
    audience_label,
    audience_level,
    audience_op_limits,
    density,
    normalize_audience,
    recent_standards,
    stage_level,
    stage_name,
)


def resolve_audience(direction: dict | None, facts: Any) -> str:
    """Return direction["audience"] if it is a known id (a pre-amendment course id counts as its successor), else
    the problem's estimated stage, which is itself an audience."""
    known_ids = {a["id"] for a in AUDIENCES}
    if isinstance(direction, dict):
        aud = normalize_audience(direction.get("audience") or "")
        if aud in known_ids:
            return aud
    estimate = facts.get("audience") if isinstance(facts, dict) else getattr(facts, "audience", None)
    estimate = normalize_audience(estimate or "")
    return estimate if estimate in known_ids else "h1s1"


# High-school stages by the 2022 courses placed there, with the 2015 courses a paper of that semester comes from.
_HIGH_STAGE = {
    "h1s1": (("10공수1",), "공통수학1 (2015: 수학(상))"),
    "h1s2": (("10공수2",), "공통수학2 (2015: 수학(하))"),
    "h2s1": (("12대수",), "대수 (2015: 수학Ⅰ)"),
    "h2s2": (("12미적Ⅰ", "12확통"), "미적분Ⅰ, 확률과 통계 (2015: 수학Ⅱ, 확률과 통계)"),
    "h3": (("12미적Ⅱ", "12기하"), "미적분Ⅱ, 기하 (2015: 미적분, 기하)"),
}


def audience_unit_guide() -> list[dict]:
    """Per stage, the units its semester covers (for estimating a problem's own level)."""
    placement = json.loads(PLACEMENT_2022_PATH.read_text(encoding="utf-8"))
    standards = json.loads(MATH_2022_PATH.read_text(encoding="utf-8"))["standards"]
    guide = []
    for stage in STAGES:
        sid = stage["id"]
        label = stage["label"]
        if sid in _HIGH_STAGE:
            prefixes, courses = _HIGH_STAGE[sid]
            label = f"{label} {courses}"
            # Area names repeat across courses (경우의 수), so the standards themselves tell courses apart.
            names = [s["text"] for s in standards if s["prefix"] in prefixes]
        else:
            grade, semester = int(sid[1]), int(sid[3])
            names = [u for u, gs in placement["middle_units"].items() if list(gs) == [grade, semester]]
        guide.append({"id": sid, "label": label, "covers": "; ".join(names)})
    return guide


def extraction_direction(direction: dict) -> dict:
    """Direction without the requested audience, so extract estimates the problem's own level, and without the
    figure's file: that is a path on the server (a new temporary one every run), sent as the call's image instead."""
    return {k: v for k, v in (direction or {}).items() if k not in ("audience", "figure_image")}


def problem_above_audience(facts: Any, audience_id: str) -> str | None:
    """Return the problem's estimated stage if it is above the requested audience's ceiling, else None."""
    if stage_level(facts.audience) > audience_ceiling(audience_id):
        return facts.audience
    return None


def explore_audience_context(audience_id: str) -> dict:
    """Prompt context providing target audience label, recent standards + PRIOR, and rules."""
    label = audience_label(audience_id)
    if "@" in audience_id:
        # The id is in the input too (audience_id); what follows @ is said once, where the class is named
        level = audience_level(audience_id)
        label += f" (audience_id {audience_id}: @{level} is this problem's own semester, {stage_name(level)}, explained in full)"
    standards = recent_standards(audience_id) + [
        {"code": PRIOR, "text": "learned at least two semesters before the first listed standard"}
    ]
    forbidden, later = audience_op_limits(audience_id)
    rules = ["every step's standard must be one of the listed codes or PRIOR",
             "use only methods taught up to the end of this grade (the listed standards)"]
    if forbidden:
        rules.append("not taught to this class, never use: " + "; ".join(forbidden))
    if later:
        rules.append("taught later in this grade than the problem's own semester, use only when the problem itself "
                     "is about it: " + "; ".join(later))
    rules.append("prefer the method this course's textbook teaches for the problem type over a shortcut or a trick")
    if any(level > audience_ceiling(audience_id) for _, ops, level in OP_CONCEPTS if "sqrt" in ops):
        rules.append("the root sign is not available: write the positive root of a perfect square as the number "
                     "(h^2 = 16, so h = 4), never sqrt(16)")
    rule_text = "; ".join(rules) + "."
    return {
        "audience": label,
        "standards": standards,
        "audience_rules": rule_text,
    }


GRADE_KINDS = frozenset({"audience", "audience_method"})


def grade_rejection(message: str, reports: list[CheckReport], grade_only: bool) -> ContractError:
    """The error for an explore output with no eligible path. When some path failed only grade checks (and no path
    passed), a second rejection stops with above_audience instead of looking like a provider failure."""
    error = ContractError(message)
    error.details = [f"{c.target} {c.kind}: {c.evidence}" for c in reports if c.status == "fail"][:20]
    if grade_only:
        error.failure_code = "above_audience"
    return error


def audience_reports(path: Any, audience_id: str) -> list[CheckReport]:
    """Check each step's standard and formula, and the final answer's operations, against the target audience
    curriculum level."""
    reports: list[CheckReport] = []
    label = audience_label(audience_id)
    offered_codes = {s["code"] for s in recent_standards(audience_id)} | {PRIOR}
    path_id = path.get("id") if isinstance(path, dict) else getattr(path, "id", "")
    steps = path.get("steps", []) if isinstance(path, dict) else getattr(path, "steps", [])

    for step in steps:
        step_id = step.get("id") if isinstance(step, dict) else getattr(step, "id", "")
        target = f"{path_id}/{step_id}"
        standard = (step.get("standard") if isinstance(step, dict) else getattr(step, "standard", PRIOR)) or PRIOR

        # Check standard
        is_above = False
        try:
            d = density(standard, audience_id)
            if d == "above":
                is_above = True
        except KeyError:
            pass

        if is_above:
            reports.append(CheckReport(
                target=target,
                kind="audience",
                status="fail",
                evidence=f"standard {standard} is above {label}",
            ))
        elif standard not in offered_codes:
            # A code outside the offered list (an older one not written as PRIOR) is a labelling slip, not a
            # method above the audience, so it never makes the problem count as above the audience.
            reports.append(CheckReport(
                target=target,
                kind="audience_code",
                status="fail",
                evidence=f"standard {standard} is not in the offered list; write PRIOR for anything older",
            ))

        # Check above-audience operations in formula
        math_str = (step.get("math") if isinstance(step, dict) else getattr(step, "math", "")) or ""
        if math_str:
            ops = above_audience_ops(math_str, audience_id)
            if ops:
                ops_str = ", ".join(ops)
                reports.append(CheckReport(
                    target=target,
                    kind="audience",
                    status="fail",
                    evidence=f"uses {ops_str} which {label} has not learned",
                ))

    if not isinstance(path, dict):
        from method_levels import move_reports  # method_levels reads the catalog file; imported when first needed
        reports.extend(move_reports(path, audience_id))

    # An answer such as sqrt(13) needs square roots even when every step is written without them
    final = path.get("final_answer") if isinstance(path, dict) else getattr(path, "final_answer", "")
    final_text = final if isinstance(final, str) else json.dumps(final, ensure_ascii=False)
    if ops := above_audience_ops(final_text, audience_id):
        reports.append(CheckReport(target=f"{path_id}/answer", kind="audience", status="fail",
                                   evidence=f"final answer uses {', '.join(ops)} which {label} has not learned"))
    return reports
