"""Problem-responsive depth (ADR-008): what the problem looks like before solving decides the solving effort,
what the verified solution looks like decides the explanation's shape. Both are computed here without a model,
so the same problem and solution always get the same plan, and a teacher's choice overrides it.
"""
from __future__ import annotations

import re
from typing import Any

from contracts import STEP_ROLES as STEP_ROLES  # noqa: PLC0414 - explicit re-export
from contracts import TRAP_KINDS as TRAP_KINDS  # noqa: PLC0414 - explicit re-export
from curriculum_levels import audience_level, stage_level

DEPTHS = ("short", "standard", "deep")

# Solving effort per depth; a failed attempt is repaired one step up (escalation)
SOLVE_PLANS = {
    "short": {"max_paths": 1, "effort": "low"},
    "standard": {"max_paths": 1, "effort": "medium", "standard_one": True},
    "deep": {"max_paths": 3, "effort": "high"},
}
_EFFORT_UP = {"low": "medium", "medium": "high", "high": "high"}

# Wording that usually means more than one direct computation: a restricted domain or range, a parameter to
# determine, a condition over all values, an extremum, absolute values or a count of cases.
_STRUCTURE = {
    "range": re.compile(r"정의역|치역|범위|구간|[0-9a-z]\s*(<=|≤|<)\s*[a-z]\s*(<=|≤|<)|[a-z]\s*(>=|≥|>|<=|≤|<)\s*[0-9]"),
    "parameter": re.compile(r"상수|실수\s*[a-z]|[a-z](?:_[0-9a-z]+)?\s*의\s*값|모든\s*값"),
    "for_all": re.compile(r"모든|항상|임의의"),
    "extremum": re.compile(r"최댓값|최솟값|최대|최소|극댓값|극솟값"),
    "absolute": re.compile(r"\|[^|]+\|"),
    "count": re.compile(r"개수|경우의 수|가짓수"),
    "proof": re.compile(r"증명"),
    "condition_box": re.compile(r"\(가\)|\(나\)"),
    "smoothness": re.compile(r"미분가능|연속|극한값"),
    "relation": re.compile(r"교점|둘러싸인|만나는\s*(?:서로\s*다른\s*)?점"),
    "sequence": re.compile(r"수열|첫째항|공차|공비|a_\{?n"),
    "tangent": re.compile(r"접선|접점|접하는|변곡점"),
}

# A condition that quantifies over a range of values, leaves a constant undetermined, takes an absolute value or
# comes in two sub-conditions usually needs more than one direct computation, so it counts double a single-case
# signal and one of them is enough for deep. Calibrated on the CSAT dev split: 4-point items go deep 77%, 2-point
# items 0%.
_SIGNAL_WEIGHT = {name: 2 for name in ("for_all", "range", "parameter", "absolute", "condition_box")}
_DEEP_WEIGHT = 2


def _level_gap(facts: Any, audience: str) -> int:
    try:
        return stage_level(getattr(facts, "audience", None) or audience) - audience_level(audience)
    except KeyError:
        return 0


def pre_profile(facts: Any, problem_text: str, audience: str, catalog_type: bool) -> dict:
    """Signals visible before solving and the solving depth they suggest."""
    text = problem_text or ""
    signals = sorted(name for name, pattern in _STRUCTURE.items() if pattern.search(text))
    if len(getattr(facts, "facts", []) or []) >= 3:
        signals.append("many_conditions")
    # A catalog type is a direct formula problem, so it counts against depth.
    weight = sum(_SIGNAL_WEIGHT.get(name, 1) for name in signals) - (1 if catalog_type else 0)
    # One structural signal on content from earlier semesters is routine for this class; on this semester's
    # content it is what the class is learning, so it is not cut short.
    gap = _level_gap(facts, audience)
    single = len(signals) - (1 if catalog_type else 0) <= 1
    if "proof" in signals:
        depth = "deep"
    elif weight <= 0 or (single and gap < 0):
        depth = "short"
    elif weight >= _DEEP_WEIGHT:
        depth = "deep"
    else:
        depth = "standard"
    return {"signals": signals, "level_gap": gap, "depth": depth}


def solve_plan(depth: str) -> dict:
    return dict(SOLVE_PLANS[depth])


def path_budget(plan: dict, compiled: dict) -> int:
    """How many paths explore is asked for. A standard explanation shows one path, and in recorded runs F-J the
    first path was the one kept in 31 of 45 two-path runs while the second never reached the page (it is shown as
    다른 풀이 only at deep depth; ADR-016 B3, measured 2026-12-06), so one path is asked for. A second path is
    asked for only when the teacher's methods can choose between paths: a method to use, avoid or prefer."""
    budget = plan["max_paths"]
    if budget == 1 and plan.get("standard_one") and (
            compiled.get("must_use") or compiled.get("must_not_use")
            or any(compiled.get("move_preferences", {}).values())):
        return 2
    return budget


def escalated(effort: str) -> str:
    return _EFFORT_UP.get(effort, "high")


_EFFORT_ORDER = ("low", "medium", "high", "xhigh", "max")


def at_least_xhigh(effort: str) -> str:
    """The effort of an escalated run's solving stages: xhigh unless the plan already asks for more."""
    return effort if effort in _EFFORT_ORDER[3:] else "xhigh"


# A trap counts only when the problem's own wording supports it. Measured 2026-10-20 (free DeepSeek, 15 standard
# cases): the model listed traps on 15 of 15 problems, such as an "equality condition" in a cylinder's area or a
# positive length, and every explanation was lifted and judged too long.
_TRAP_SUPPORT = {
    "endpoint_comparison": lambda sig, text: "range" in sig,
    "domain_restriction": lambda sig, text: "range" in sig,
    "case_split": lambda sig, text: bool({"absolute", "for_all", "count", "range", "condition_box", "sequence"} & sig),
    "extraneous_root": lambda sig, text: bool(re.search(r"/|분수|log|√|sqrt|root|분모", text)),
    "sign_condition": lambda sig, text: bool({"parameter", "extremum", "range"} & sig) or _INEQUALITY.search(text) is not None,
    "equality_condition": lambda sig, text: bool({"parameter", "extremum", "range"} & sig) or _INEQUALITY.search(text) is not None,
    "rounding": lambda sig, text: bool(re.search(r"약|반올림|어림", text)),
    # A term that breaks the general formula only exists where the problem sums terms or works with a general
    # term or a partial sum. On the CSAT dev split this holds for 11 of 138 problems and for every dev problem
    # whose silver label names a first-term, index or grouping boundary (4 of 4).
    "index_boundary": lambda sig, text: "sequence" in sig and _TERM_BOUNDARY.search(text) is not None,
}
_INEQUALITY = re.compile(r"[<>≤≥]|부등식")
_TERM_BOUNDARY = re.compile(r"\\sum|∑|S_\{?n")


def supported_traps(selected: Any, pre: dict, problem_text: str) -> list[dict]:
    """The selected path's traps that the problem's wording supports; the rest are the model's generic warnings.
    A trap the verifier confirmed (it saw a root or a case dropped at that step, open_verification._note_path) is
    kept whatever the wording, and comes first: an explanation shows only the first few, and a root discarded
    without a reason is the one a reader misses (rubric review of exam explanations, 2026-11-15)."""
    signals = set(pre.get("signals", []))
    kept = [t for t in getattr(selected, "traps", []) or []
            if t.get("confirmed") or _TRAP_SUPPORT.get(t["kind"], lambda sig, text: False)(signals, problem_text or "")]
    return sorted(kept, key=lambda t: not t.get("confirmed"))


def post_profile(selected: Any, eligible: list, pre: dict, problem_text: str = "") -> dict:
    """Signals of the verified solution and the explanation depth they call for. Deep comes from the problem's
    structure or a long solution, standard from a supported trap, many key steps or length."""
    steps = list(getattr(selected, "steps", []) or [])
    traps = supported_traps(selected, pre, problem_text)
    key_steps = sum(1 for s in steps if getattr(s, "role", "") == "key" or getattr(s, "key", False))
    signals = []
    if traps:
        signals.append("traps")
    if key_steps >= 3:
        signals.append("several_key_steps")
    if len(steps) >= 5:
        signals.append("long")
    if len(eligible) >= 2:
        signals.append("alternative_paths")
    rank = DEPTHS.index(pre["depth"])
    # The look of the problem sets the solving effort; the explanation is deep only when the verified solution
    # bears it out. Judged 2027-09 (v5): 3-point items guessed deep from their wording (a sequence, a parameter, a
    # condition over all x) were solved in four steps and explained at 13 sentences, and judged twice too long.
    if rank == 2 and len(steps) < 5 and len(traps) < 2 and key_steps < 3:
        rank = 1
        signals.append("short_solution")
    if traps or key_steps >= 3 or len(steps) >= 5:
        rank = max(rank, 1)
    if len(steps) >= 7:
        rank = 2
    return {"signals": signals, "steps": len(steps), "key_steps": key_steps, "traps": len(traps),
            "trap_kinds": [t["kind"] for t in traps], "listed_traps": len(getattr(selected, "traps", []) or []),
            "paths": len(eligible), "depth": DEPTHS[rank]}


def standardness(path: Any, audience: str, step_methods: dict[str, list[str]] | None = None) -> tuple[float, int]:
    """How textbook-standard a path is for this class: the share of steps whose method belongs to the audience's own
    course or semester (what the class is learning now), then fewer steps. A share, not a count, so a longer path
    does not win by having more steps. Uses the classified methods when the method check ran, otherwise the step's
    curriculum code."""
    from curriculum_levels import level_of
    from method_levels import method_level
    level = audience_level(audience)
    current = 0
    for step in getattr(path, "steps", []):
        labels = (step_methods or {}).get(f"{path.id}/{step.id}")
        if labels:
            levels = [method_level(m) for m in labels]
        else:
            try:
                levels = [level_of(step.standard)] if step.standard != "PRIOR" else [0]
            except KeyError:
                levels = [0]
        current += any(lv == level for lv in levels if lv is not None)
    steps = len(getattr(path, "steps", [])) or 1
    return round(current / steps, 2), -steps


SHORTER_BY = 2  # steps fewer than the selected path's for a verified route to be shown at any depth


def alternative_for(selected: Any, eligible: list, depth: str) -> Any | None:
    """A verified path that solves it another way, shown as 다른 풀이 in a deep explanation, and at any depth when it
    is markedly shorter: the textbook route is explained first, and a teacher wants the short one beside it (2022
    수능 dogfood, 2026-12-13: the symmetry of 6x-x^2 about x=3 ended a problem solved through a cubic)."""
    others = [p for p in eligible if p.id != selected.id and set(p.moves) != set(selected.moves)]
    shorter = [p for p in others if len(p.steps) <= len(selected.steps) - SHORTER_BY]
    if shorter:
        return min(shorter, key=lambda p: len(p.steps))
    return others[0] if others and depth == "deep" else None


def requested_depth(direction: dict | None) -> str | None:
    """The teacher's choice for this problem, if any ("auto" or missing means the harness decides)."""
    value = (direction or {}).get("depth")
    return value if value in DEPTHS else None
