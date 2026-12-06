"""Steps of a generation that are plain functions of what they are given. The pipeline calls them, and so does the
offline bench (experiments/live_eval/rerun_recorded.py), so the bench measures the pipeline's rules and not a copy."""
from __future__ import annotations

from typing import Any, NamedTuple

from contracts import ContractError
from doc_narration import FRAMES, explanation_plan, step_densities, validate_document
from problem_profile import alternative_for, post_profile, pre_profile, supported_traps
from verification import PROBLEM_METHODS

# What a check may raise on text it cannot read. Such a crash counts as a rejection: the solution is verified and
# must not be lost to an error in reading the sentences written about it (QA 2026-11-15).
CHECK_CRASHES = (ArithmeticError, LookupError, TypeError, ValueError, AttributeError, NotImplementedError,
                 RecursionError)
RELEASED_LEVELS = ("verified", "cross_checked")


class CheckCrashed(ContractError):
    """A check broke on what the model wrote; the crash is the error's cause."""


class ExplanationPlan(NamedTuple):
    """What the narrate call is asked for and checked against."""
    frame: str
    densities: dict
    alternative: Any
    plan: dict


def first_profile(facts, text: str, audience: str) -> dict:
    """The problem's look before it is solved, which sets the solving effort."""
    return pre_profile(facts, text, audience, facts.problem_type in PROBLEM_METHODS)


def explanation_depth(selected, eligible: list, pre: dict, text: str, requested: str | None) -> tuple[dict, str]:
    """The verified solution's profile and the depth it is explained at; the teacher's choice overrides the
    profile's."""
    post = post_profile(selected, eligible, pre, text)
    return post, requested or post["depth"]


def plan_explanation(selected, eligible: list, pre: dict, audience: str, text: str, frame, depth: str) -> ExplanationPlan:
    """Densities, plan and alternative as they stand before the narrate call. An unknown frame is the standard
    one."""
    if frame not in FRAMES:
        frame = "standard"
    densities = step_densities(selected, audience, frame)
    alternative = alternative_for(selected, eligible, depth)
    plan = explanation_plan(selected, frame, depth, densities, alternative, supported_traps(selected, pre, text))
    return ExplanationPlan(frame, densities, alternative, plan)


def narration_check(output, selected, text: str, frame: str, densities, plan, alternative):
    """(narration, document) of an explanation that passes. A check that breaks on what the model wrote is a
    rejected document (CheckCrashed)."""
    try:
        return validate_document(output, selected, text, frame, densities, plan, alternative)
    except ContractError:
        raise
    except CHECK_CRASHES as error:
        raise CheckCrashed("Narration document is invalid") from error


def guessed_source(facts) -> bool:
    """A stated condition that could not be quoted: the problem goes to teacher review."""
    return any(f.origin == "derived" for f in facts.facts)


def release_level(level: str, source_confirmed: bool) -> str:
    """The level a solution is released at: an unconfirmed or guessed source is never more than needs_review."""
    return level if source_confirmed else "needs_review"


def release_state(released_level: str) -> str:
    return "draft_ready" if released_level in RELEASED_LEVELS else "needs_review"
