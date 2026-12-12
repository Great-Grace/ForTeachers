"""Narration document schema, instructions and verification for multi-block explanations."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from contracts import ContractError, object_schema
from contracts import rejected as _rejected
from curriculum_levels import density
from method_levels import move_standard
from open_checks import bounded
from open_verification import CURRICULUM_TERMS, answer_text
from prose_checks import (
    MATH_SEGMENT,
    TIMED_OUT,
    checkable,
    formula_problem,
    formula_results,
    normalize_prose,
    register_problems,
    text_problems,
)
from stage_contract_adapter import STRING
from style_features import FEATURES, valid_rules
from style_features import instructions as style_instructions
from style_features import problems as style_problems

FRAMES = ("standard", "lesson", "mistakes")
CATEGORIES = ("concept", "condition", "case", "direction", "reading", "arithmetic")
# A trap found while solving becomes a caution right after its step, labelled with the matching mistake category.
# Explore names a condition the solution must not leave out as equality_condition (6 of 6 in the 2022 수능 run,
# 2026-12-13: "미분계수 조건까지 써야 a가 정해져요", "코사인을 곱해야 한다"), so it is labelled 조건·범위 누락,
# which also fits an equality kept or dropped at a boundary; 부등식 방향·부호 was wrong on every one.
TRAP_CATEGORY = {"extraneous_root": "condition", "domain_restriction": "condition", "endpoint_comparison": "case",
                 "case_split": "case", "sign_condition": "condition", "equality_condition": "condition",
                 "rounding": "arithmetic", "index_boundary": "case"}
# A trap whose caution needs to say something the general caution line does not; only emitted when the plan has it
CAUTION_HINTS = {"index_boundary": "The boundary caution names the term or index that does not follow the general "
                                   "formula and the one check that catches it."}
# Traps whose verification tells the student something, so the check block is required
CHECK_TRAPS = frozenset({"extraneous_root", "domain_restriction", "endpoint_comparison", "case_split", "rounding"})
# Sentences per full step by frame and depth. The standard frame is "간결하게 핵심만": judged explanations of 12-20
# sentences scored 1-2 on length while 4-8 scored 2-3 (2026-10-21), so it runs one sentence tighter than lesson.
FULL_TARGET = {"standard": {"short": [1, 2], "standard": [1, 2], "deep": [2, 3]},
               "lesson": {"short": [2, 3], "standard": [2, 3], "deep": [2, 4]},
               "mistakes": {"short": [1, 2], "standard": [2, 3], "deep": [2, 4]}}
# The whole student-visible explanation (concept, steps, check, cautions, 다른 풀이) at most this many sentences,
# plus one per step beyond four
TOTAL_BASE = {"standard": {"short": 6, "standard": 9, "deep": 13},
              "lesson": {"short": 9, "standard": 13, "deep": 16},
              "mistakes": {"short": 9, "standard": 13, "deep": 16}}
# Cautions shown per frame and depth. Judged 2027-09 (v5): three cautions on one standard explanation and cautions
# that only restated their step were flagged as excess in a frame meant to be brief; the mistakes frame keeps three.
CAUTION_LIMIT = {"standard": {"short": 1, "standard": 1, "deep": 2},
                 "lesson": {"short": 1, "standard": 2, "deep": 2},
                 "mistakes": {"short": 3, "standard": 3, "deep": 3}}
_DEPTH_UP = {"short": "standard", "standard": "deep", "deep": "deep"}

NARRATE_DOC_SCHEMA = object_schema({
    "title": STRING,
    "concept": STRING,
    "steps": {
        "type": "array",
        "items": object_schema({
            "source_step_id": STRING,
            "heading": STRING,
            "explanation": STRING,
        }),
    },
    "mistakes": {
        "type": "array",
        "items": object_schema({
            "step_id": STRING,
            "category": {"type": "string", "enum": list(CATEGORIES)},
            "wrong_math": STRING,
            "text": STRING,
        }),
    },
    "check": STRING,
    "teacher_points": STRING,
    "alternative": object_schema({"path_id": STRING, "explanation": STRING}),
    # Last, so the fields before it are written as they were before it existed. Recordings made without it are read
    # as leaving it empty (HarnessPipeline._validate_output).
    "summary": STRING,
})
# One sentence; the instructions ask for less so that a slightly long one is not thrown away
SUMMARY_LIMIT = 120


def frame_instructions(frame: str) -> str:
    common = (
        "title is a Korean noun phrase of at most 30 characters (spaces count) naming the approach, no English words, math only inside $...$. "
        "each step heading is one Korean sentence in the document's register saying what the step does, math only inside $...$. "
        "ALL Korean prose (title excepted) uses the one register plan_instructions names (the plain -다 register unless "
        "the teacher chose another). "
        "Do not address the student (너, 여러분). "
        "Use a connective (이때/따라서/즉/한편) only to join a reason to what follows from it, never the same one twice in a row. "
        "Mark cases (i), (ii). "
        "Skip mechanical arithmetic and show the key transformation. "
        "concept states the core concept and key idea for this problem. "
        "teacher_points gives 1-2 instructional sentences for teachers in the document's register (e.g. ~하도록 지도한다; empty string if none). "
        "In mistakes, wrong_math is a common incorrect mathematical statement made by students "
        "in the open grammar without $ delimiters, math only and no words (empty string if none). "
        "It may be a true calculation applied to the wrong quantities. "
        # Judged weaknesses on real explanations (2026-10-21): missing reasons at key steps, repeated cautions, check
        # blocks that re-derive a step, concept blocks that restate the problem or give the answer, filler clauses
        "A full key step first says why this move is made (what it achieves: …므로 / …하기 위해 / …하면 …이 된다) "
        "and then what is done with the specific numbers. "
        "concept names the idea that unlocks this problem; it never restates the problem and never gives the final answer. "
        # Judged E4b (2026-10-22): 32 of 101 findings were repetition, most of them a step's prose writing the formula
        # that is displayed on its own line right below it (48 of 64 steps)
        "Never restate the problem statement in any block: the student has it. "
        "Say each thing once: a condition, caution or reason stated in one block is not repeated in another block, and "
        "concept and check never reuse a step's sentence. "
        "Each step's own formula is displayed on its own line right below its explanation, so the explanation never writes "
        "that formula again and never redoes its arithmetic or states its result in a sentence: it says why the move is made "
        "and names the numbers it acts on in digits. No sentence only announces or rephrases the formula "
        "(…아래와 같이 정리된다, 즉 …이 된다), and the formula is never appended after the last sentence. Only when the "
        "formula shows several relations may a sentence name one of them to say which case or value it is about "
        "((i) $n=4$이면 …). The one exception is a step marked formula_shown false: nothing is displayed below it, "
        "so its explanation states the result (density_instructions). A step that applies the concept's idea names it in a clause and does not "
        "explain it again. "
        # 9 of 50 rejected narrations wrote a step id in a sentence (2026-11-15)
        "Never write a step id (s1, s2, …) in a sentence: the student does not see ids. Refer to an earlier step by "
        "what it found (앞에서 구한 관계식, 앞에서 구한 $a$의 값). "
        # Judged 2027-09 (v5): the C grades came from key values and conditions that appear without their source
        "When a step uses a value or relation found earlier, say in a clause where it came from (앞에서 구한 …). "
        "When a step asserts a condition (a point lies right above another, a root is shared, a sign is fixed), say "
        "in a clause why it holds. A value the step's claim states but its formula does not show is said with "
        "how it is obtained, using only numbers and relations of the step. In a step argued in words, keep every "
        "link of the claim's argument, and introduce each letter (p, α, x_0) in words before using it. "
        # Judged 2027-09 (v5, re-narrated): every C still came from a number or position the formula line shows with
        # no word on where it comes from (counts after two trials, a point right above another, a root's position)
        "Every number or condition that first appears in a step's formula is made in that step's sentences or "
        "formula: a count is found by splitting the cases and counting each, a position is fixed from the given "
        "lengths (a length equal to the height puts the point right above the other), a coordinate system says "
        "where each given point goes ($A(0, 0)$), and a value used later (a sine, a term of a sequence) is "
        "stated where it is found, in brief steps too. "
        "Notation as in Korean textbooks: a segment $\\overline{AB}$, an angle $\\angle ABC$, $\\cos A$ without "
        "brackets, a point with coordinates $A(1, 2)$ without an equals sign ($\\mathrm{P}(1, 2)$ for a point "
        "named C, P or H), an area in words (삼각형 ABC의 넓이), "
        "rationalised denominators. Use only terms and formulas of the school curriculum (중근, not 중복도); a "
        "formula outside it, such as a coordinate formula for a triangle's area, is replaced by a textbook route. "
        f"{CURRICULUM_TERMS} "
        "check never re-derives a step; it tests the answer another way (substituting into the original condition, a range, a sign) "
        "and shows that test with its numbers; it never only says the answer is in range or can be checked, and never "
        "repeats a caution. "
        "No filler clauses (…할 수 있게 해 준다, …임을 알 수 있다, …하는 것이 중요하다). "
        "Use letters such as $r$, $h$, $S$ only when the problem or the step's math uses them; for a middle-school audience "
        "name quantities in words (밑넓이, 옆넓이, 둘레) and show the numbers. "
        # Shown where a solution is listed by one line; the headings of folded steps are empty, so joining the first
        # two headings gave lines such as "풀이 1 → 풀이 2" (2026-11-16)
        "summary is exactly one Korean sentence in the document's register, about 40-80 characters, saying how this solution "
        "gets from the given conditions to the answer (which idea or method is applied to what, in order). It names "
        "the approach, not the result: it never gives the final answer and never restates the problem. No formula is "
        "needed; a formula, if any, is inside $...$ like everywhere else, and a number in plain words must come from "
        "problem_text or the steps. It is not part of the explanation's sentence total and gets no budget entry. "
    )
    if frame == "lesson":
        return (
            common
            + "Frame 'lesson': concept must be 2-3 sentences explaining why this solution method is chosen. "
            "mistakes holds only the cautions explanation_plan lists (empty [] when it lists none). "
            "check explains how to verify the answer by substitution, conditions, or range."
        )
    if frame == "mistakes":
        return (
            common
            + "Frame 'mistakes': concept must be 1-2 sentences. "
            "mistakes must contain 2-3 items. Do not list only arithmetic mistakes: at most 1 item may be 'arithmetic', "
            "and at least 1 item must be a non-arithmetic category (concept, condition, case, direction, reading). "
            "Each step_id must refer to the step where the error arises, and every caution in explanation_plan "
            "must be one of the items. "
            "text explains why the error occurs at that step and how to correct it. "
            "check is required (explain how to verify the answer)."
        )
    return (
        common
        + "Frame 'standard': concept must be 1-2 sentences. "
        "mistakes holds only the cautions explanation_plan lists (empty [] when it lists none). "
        "check is a verification that adds something, such as a discarded root or a range (empty string if none)."
    )


def _field(item, name: str, default=None):
    """A field of a step, check or trap, whether it is held as an object or as the dict it was recorded as."""
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)


def _trap_steps(selected) -> set[str]:
    """Step ids a trap of the path names. Only the id is read, so traps recorded before or after any later flag on
    them (a checker's confirmation, a trap added by the checker itself) count alike."""
    return {step_id for trap in _field(selected, "traps", None) or []
            if isinstance(step_id := _field(trap, "step_id"), str) and step_id}


def formula_shown(math) -> bool:
    """Whether a step's formula reaches the page. The page prints a step's math through open_math.to_latex
    (server.presentation.open_latex) and prints nothing for a formula it cannot read, such as one with words in it
    (2027-09: three judged steps showed neither the formula nor the value it found)."""
    text = str(math or "").strip()
    if not text:
        return False
    from open_math import MathSyntaxError, to_latex
    try:
        to_latex(text)
    except (MathSyntaxError, ValueError, TypeError, RecursionError):
        return False
    return True


def unfold_reason(steps, index: int, trap_steps: set[str] | frozenset[str] = frozenset()) -> str | None:
    """Why a routine computation step must not be shown as its formula alone, or None when it may be folded.

    A rubric review of folded steps (2026-11-16) found 4 of 9 harmful: each showed only a factorisation identity and
    hid where the expression came from or which root was chosen. A bare formula is harmless only when the line above
    it shows what it continues and nothing is decided in it, so the step keeps one sentence when:
    'trap' - a trap of the path names it (a root or case is dropped, a condition applies here);
    'reasoning' - one of its checks is verbal reasoning, which no formula line can carry;
    'no_formula' - it has no formula the page can print, so folded it would show nothing at all;
    'no_anchor' - it is the first step with a formula, or the step before it has none the page can print: nothing on
    screen says where its expression comes from;
    'new_name' - its formula brings in a letter no earlier step wrote (a substitution t = x + 1).
    A formula the page cannot print counts as no formula both for the step itself and as the anchor of the next one
    (handoff 2026-11-17 §9-3): counting it as an anchor would fold the next step under a line the student never sees,
    and the page must never hold a step with neither a formula nor a sentence.
    """
    step = steps[index]
    if _field(step, "id") in trap_steps:
        return "trap"
    if any(_field(check, "kind") == "reasoning" for check in _field(step, "checks", None) or []):
        return "reasoning"
    if not formula_shown(_field(step, "math", "")):
        return "no_formula"
    if index == 0 or not formula_shown(_field(steps[index - 1], "math", "")):
        return "no_anchor"
    if _new_letters(steps, index):
        return "new_name"
    return None


def _new_letters(steps, index: int) -> set[str]:
    """Single letters the step's formula writes that no earlier step wrote: a variable brought in (f(t) with t = x+1)
    needs a sentence saying what it is (수능 20번, 2026-12-13, showed f(t) = ... under a heading alone)."""
    def letters(math: str) -> set[str]:
        return set(re.findall(r"(?<![A-Za-z_])[a-z](?![A-Za-z(])", math or ""))
    earlier = set().union(*(letters(_field(s, "math", "")) for s in steps[:index])) if index else set()
    # The name a clause computes (y in y=x+2=5) is its result, not a variable brought in
    used = " ".join(re.sub(r"^\s*[a-z]\s*=(?!=)", " ", clause) for clause in (_field(steps[index], "math", "") or "").split(","))
    return letters(used) - earlier


def step_densities(selected, audience_id: str, frame: str = "standard") -> dict[str, str]:
    """Map each selected step id to its explanation density ('full', 'brief', 'fold').

    Unknown codes and 'above' count as 'full'. A key step (the problem's central idea) is always 'full', and the
    lesson frame explains every step in at least one sentence (user decision, 2026-10-18). Only routine computation
    is folded: a step that sets the problem up or checks the result gets one sentence in every frame, because a
    formula alone does not say what was set up or what was checked (user decision, 2026-11-15: a quarter of a
    mock exam's steps came out as bare formulas). A computation step is folded only when its formula continues the
    line above it and nothing is decided in it (unfold_reason, 2026-11-16).
    """
    densities: dict[str, str] = {}
    steps = list(selected.steps)
    trap_steps = _trap_steps(selected)
    for index, step in enumerate(steps):
        code = getattr(step, "standard", None) or "PRIOR"
        if code == "PRIOR" and (taught := move_standard(getattr(step, "move", None))) not in (None, "PRIOR"):
            # A step labelled as earlier work whose own move is taught in a later course is explained as that course:
            # a 수능 미적분 explanation showed its two trigonometric limits (labelled PRIOR) as bare formulas, 2026-12-13
            code = taught
        try:
            d = density(code, audience_id)
        except KeyError:
            d = "full"
        role = getattr(step, "role", "compute")
        if d == "above" or getattr(step, "key", False):
            d = "full"
        elif d == "fold" and (frame == "lesson" or role in ("setup", "check")
                              or unfold_reason(steps, index, trap_steps)):
            d = "brief"
        densities[step.id] = d
    return densities


def density_instructions(densities: dict[str, str]) -> str:
    """Return English instructions describing step density rules for narrate context."""
    return (
        "full: heading plus sentences explaining what is done and why (how many: explanation_plan); "
        "brief: heading plus exactly 1 sentence; "
        "fold: explanation must be an empty string and heading is a short Korean title of at most 20 characters "
        "naming what the step computes (it may be empty) "
        "(the formula is shown without long words because the audience learned it long ago; judged 2027-09: a "
        "formula with no title read as a stray line); "
        "the fold step still has its own entry in steps, in order. "
        # 2027-09 (v5): three judged steps had a formula the page cannot print, and their prose, written for a
        # formula line below it, never said the value the step found
        "A step marked formula_shown false has a formula the page cannot print, so nothing is displayed below it: "
        "its explanation itself states the result the step finds (the value, point or relation, inside $...$, "
        "taken from the step's math or claim)."
    )


def legacy_plan(frame: str) -> dict:
    """The fixed rules before ADR-008, for callers without an explanation plan."""
    return {"depth": None, "concept": [2, 3] if frame == "lesson" else [1, 2], "full": [2, 4], "brief": [1, 1],
            "check": "required" if frame in ("lesson", "mistakes") else "optional", "teacher_points": "optional",
            "cautions": []}


def explanation_plan(selected, frame: str, depth: str, densities: dict[str, str], alternative=None,
                     traps: list | None = None) -> dict:
    """Which blocks the explanation has and how long it runs, from the verified solution (ADR-008). The model writes
    the sentences; a block planned out is dropped if written anyway, and a required one must be there."""
    # Only the traps the problem's wording supports become cautions (problem_profile.supported_traps); a verified
    # check still covers every one of them, while the cautions shown stop at the frame's limit
    traps = list(getattr(selected, "traps", []) if traps is None else traps)[:3]
    shown = CAUTION_LIMIT.get(frame, CAUTION_LIMIT["standard"]).get(depth, 3)
    cautions = [{**trap, "category": TRAP_CATEGORY[trap["kind"]]} for trap in traps[:shown]]
    key_full = any((getattr(s, "key", False) or getattr(s, "role", "") == "key") and densities.get(s.id) == "full"
                   for s in selected.steps)
    if frame == "lesson":
        concept = [1, 2] if depth == "short" else [2, 3]
    elif depth == "short":
        concept = [1, 1] if cautions or key_full else "omit"
    elif frame == "standard":
        concept = [1, 1] if depth == "standard" else [1, 2]
    else:
        concept = [1, 2] if depth == "standard" else [2, 3]
    covered_check = False
    if any(t["kind"] in CHECK_TRAPS for t in traps):
        # The standard frame checks what no caution already shows: judged 2027-09 (v5, twice), five check blocks
        # there restated the caution on the same discarded root or range, or only said the answer was in range
        shown_steps = {c["step_id"] for c in cautions}
        uncovered = any(t["kind"] in CHECK_TRAPS and t.get("step_id") not in shown_steps for t in traps)
        check = "required" if uncovered or frame != "standard" else "optional"
        covered_check = check == "optional"
    elif depth == "short":
        check = "optional" if frame in ("lesson", "mistakes") else "omit"
    else:
        check = "required" if frame in ("lesson", "mistakes") else "optional"
    teacher = "required" if cautions or depth == "deep" else "omit" if depth == "short" else "optional"
    # The lesson frame exists to say why, so its full steps keep 2-3 sentences even when short (2026-10-20: short lesson
    # explanations dropped the reason for completing the square and for a cylinder's side area)
    full = FULL_TARGET.get(frame, FULL_TARGET["standard"])[depth]
    steps = len(getattr(selected, "steps", []))
    total = TOTAL_BASE.get(frame, TOTAL_BASE["standard"])[depth] + max(0, steps - 4)
    # Sentence counts below are the target; the hard limits per block stay wide so wording, not length, is what gets
    # checked there; the document total is the one hard length limit
    budget = sentence_budget(selected, densities, concept, full, check, cautions, alternative, total,
                             mistakes=max(2, len(cautions)) if frame == "mistakes" else 0)
    total = max(total, sum(budget.values()))
    # The hard total sits one depth above the target: the budget is what the model writes to, and a document a few
    # sentences over it costs a paid retry (or the whole explanation) for no gain in correctness. The one sentence a
    # check step is budgeted is a target too, so the hard total keeps the sentences such a step had before.
    ceiling = TOTAL_BASE.get(frame, TOTAL_BASE["standard"])[_DEPTH_UP.get(depth, "deep")] + max(0, steps - 4)
    ceiling = max(ceiling, total + sum(full[0] - 1 for s in selected.steps if densities.get(s.id) == "full"
                                       and getattr(s, "role", "") == "check" and not _is_key(s))
                  # a check the cautions already cover is optional now, but one written stays within the total
                  + (1 if covered_check else 0))
    return {"depth": depth, "concept": concept, "full": full, "brief": [1, 1], "check": check,
            "teacher_points": teacher, "cautions": cautions, "alternative": alternative.id if alternative else None,
            "total": total, "budget": budget,
            "hard": {"concept": [1, 3], "full": [1, 4], "brief": [1, 2], "alternative": [2, 5],
                     "total": max(total, ceiling)}}


def sentence_budget(selected, densities, concept, full, check, cautions, alternative, total,
                    mistakes: int = 0) -> dict[str, int]:
    """Sentences per student-visible block, summing to at most the document total. The per-block ranges alone add up
    past the total (a short problem's concept 1 + two full steps of 2 + a brief step + a check is 7 against 6), and
    the model, left to count, overran it in 8 of 17 rejected narrations (E0, 2026-10-22); a fixed allotment it can copy
    does not need counting. Minimums first, then the spare goes to key steps, other full steps and the concept. The
    mistakes frame writes 2-3 items whether or not the plan lists cautions; left out of the
    budget they overran the total in 181 of 189 rejected narrations (f1-mistakes, 2026-10-23)."""
    budget: dict[str, int] = {}
    if concept != "omit":
        budget["concept"] = concept[0]
    full_steps = []
    for step in selected.steps:
        density = densities.get(step.id)
        if density == "full" and getattr(step, "role", "") == "check" and not _is_key(step):
            # A step that only checks the result says what it checks in one sentence: judged 2027-09 (v5), full
            # check steps read as the answer worked out twice. A target, not a density: the hard limit stays wide.
            budget[step.id] = 1
        elif density == "full":
            budget[step.id] = full[0]
            full_steps.append(step)
        elif density == "brief":
            budget[step.id] = 1
    if check == "required":
        budget["check"] = 1
    # A mistakes-frame item says why the error happens and how to fix it: two sentences, which the model wrote anyway
    # when allotted one (41 overruns in the f2-mistakes rerun, 2026-10-23)
    per_item = 2 if mistakes else 1
    for caution in cautions:
        budget[f"caution {caution['step_id']}"] = per_item
    for n in range(len(cautions), mistakes):
        budget[f"mistake {n + 1}"] = per_item
    if alternative:
        budget["alternative"] = 2
    spare = total - sum(budget.values())
    key_first = sorted(full_steps, key=lambda s: not (getattr(s, "key", False) or getattr(s, "role", "") == "key"))
    growth = [(s.id, full[1]) for s in key_first] + ([("concept", concept[1])] if concept != "omit" else [])
    while spare > 0 and any(budget[name] < top for name, top in growth):
        for name, top in growth:
            if spare > 0 and budget[name] < top:
                budget[name] += 1
                spare -= 1
    return budget


def plan_instructions(plan: dict) -> str:
    def count(span):
        return f"{span[0]} sentence" if span[0] == span[1] == 1 else f"{span[0]}-{span[1]} sentences"
    budget = plan.get("budget")

    def allotted(name, span):
        # With a budget every length line repeats the budget's number: left a range beside it, the model took the
        # range's top and overran the total in most rejected narrations (2026-10-22)
        if budget is None:
            return count(span)
        n = budget.get(name, 0)
        return f"{n} sentence" if n == 1 else f"{n} sentences"
    parts = [f"Explanation depth {plan['depth']}: follow explanation_plan, which overrides any length in frame_instructions."]
    # The teacher's approved style (ADR-016 A): the register is always named, plain -다 by default
    parts.append("Style: " + "; ".join(style_instructions(plan.get("style"))) + ".")
    parts.append("concept must be the empty string." if plan["concept"] == "omit"
                 else f"concept: {allotted('concept', plan['concept'])}.")
    if budget is None:
        parts.append(f"full steps: {count(plan['full'])}; brief steps: exactly 1 sentence; fold steps: empty.")
    else:
        # The budget is a ceiling: written as an exact count, the model filled every allotted sentence and the judge
        # still found filler or repetition in 26-28 places over 22 explanations (2026-10-27, subscription CLI)
        parts.append("full and brief steps: at most the sentences the budget gives each step id; one sentence is enough "
                     "when the formula line shows the rest, and a key step still says why; fold steps: empty.")
    if plan.get("total"):
        # What _sentence_count and _Checking.add_text count (2022 수능 dogfood, 2026-12-13: agents could not tell)
        parts.append(f"The whole explanation (concept, steps, check, cautions, 다른 풀이 together) is at most "
                     f"{plan['total']} sentences: fold routine steps into one sentence and cut filler before cutting reasons. "
                     "A sentence ends at . ! or ? followed by a space or the end of the field (a formula counts as a "
                     "word); title, headings, teacher_points and summary are not counted.")
    if budget:
        listed = ", ".join(f"{name} {n}" for name, n in budget.items())
        parts.append(f"Sentence budget, the most each block may use, summing to the total: {listed}. "
                     "A block not listed gets no sentences (an optional check stays empty unless listed).")
    parts.append({"omit": "check must be the empty string.", "optional": "check only if it adds something; else empty.",
                  "required": "check is required: verify what this problem can get wrong (a discarded root, a range, "
                              "the cases, an approximation)."}[plan["check"]])
    parts.append({"omit": "teacher_points must be empty.", "optional": "teacher_points: 1 sentence or empty.",
                  "required": "teacher_points: 1-2 sentences."}[plan["teacher_points"]])
    if plan.get("alternative"):
        parts.append(f"alternative: path_id {plan['alternative']}; in {allotted('alternative', [2, 4])} present "
                     "alternative_path as 다른 풀이, its idea and decisive steps, with formulas only from that path.")
    else:
        parts.append("alternative: path_id and explanation empty strings.")
    if plan["cautions"]:
        steps = ", ".join(c["step_id"] for c in plan["cautions"])
        length = "the sentences the budget gives its caution entry" if budget else "1-2 sentences"
        # Judged 2027-09 (v5): six cautions restated their step's sentence or gave a general rule
        parts.append(f"cautions: for each item in explanation_plan.cautions write one entry in mistakes with that step_id "
                     f"({steps}), its category, {length} in text naming the concrete wrong value or wrong move a "
                     "student makes at that step and the fact that corrects it; it never restates the step's "
                     "explanation (a reason or case the step already says is not said again) and is never a general "
                     "rule, and wrong_math the empty string unless a wrong statement makes it clearer: wrong_math is "
                     "false as written, never a formula of the solution. No other cautions.")
        for kind in (c.get("kind") for c in plan["cautions"]):
            if kind in CAUTION_HINTS:
                parts.append(CAUTION_HINTS[kind])
    extra = [name for name in budget or {} if name.startswith("mistake ")]
    if extra:
        items = len(plan["cautions"]) + len(extra)
        parts.append(f"mistakes: exactly {items} items, the cautions first; text of each further item has the sentences "
                     f"its budget entry ({', '.join(extra)}) gives.")
    # The budget says a block it does not list gets no sentences; the summary is not a block of the explanation
    parts.append("summary: always exactly 1 sentence, outside the sentence budget and the total.")
    return " ".join(parts)


# A reason is given: a causal or purposive connective in the prose of a key step (…므로, …하기 위해, …하면 …이 된다)
WHY = re.compile(r"므로|때문|위해|위한|려면|니까|도록|려고|이유|그래서|(?<=[가-힣])(?<!그러)(?<!그렇다)면[\s,]")
SENTENCE_END = re.compile(r"(?<=[.!?。])\s+")


def _is_key(step) -> bool:
    return bool(getattr(step, "key", False) or getattr(step, "role", "") == "key")


def _sentence_keys(text: str) -> list[tuple[str, str]]:
    """(normalized, original) for each sentence long enough to be a repeat rather than a stock phrase."""
    out = []
    for sentence in SENTENCE_END.split(text.strip()):
        normalized = re.sub(r"[^가-힣0-9□]", "", MATH_SEGMENT.sub("□", sentence))
        if len(normalized) >= 10:
            out.append((normalized, sentence.strip()))
    return out


# A concept or check sentence sharing more than this share of its character trigrams with the problem restates it, and
# a step sentence whose trigrams the concept or check sentence covers beyond it is copied there (judged E4b: the highest
# legitimate concept sentence shared 0.59 with a step; over the three 2026-10-27 subscription runs the highest share of a
# step sentence a legitimate concept covered was 0.56)
OVERLAP_LIMIT = 0.6


def _trigrams(text: str) -> set[str]:
    """Character trigrams of the words and the math (LaTeX commands dropped), so $2x+3=11$ and 2x + 3 = 11 match."""
    flat = re.sub(r"\\[A-Za-z]+", "", MATH_SEGMENT.sub(r" \1 ", text))
    flat = re.sub(r"[^가-힣0-9A-Za-z]", "", flat).lower()
    return {flat[i:i + 3] for i in range(len(flat) - 2)}


def _overlap(sentence: str, other: str) -> float:
    grams = _trigrams(sentence)
    return len(grams & _trigrams(other)) / len(grams) if grams else 0.0


def _restatements(label: str, text: str, source_text: str, steps: list[tuple[str, str]]) -> list[str]:
    """A concept or check sentence that restates the problem or a step's explanation, as a reason the retry can act on."""
    found = []
    for _, sentence in _sentence_keys(text):
        if source_text and _overlap(sentence, source_text) > OVERLAP_LIMIT:
            found.append(f"{label}: restates the problem statement ('{sentence[:40]}', overlap "
                         f"{_overlap(sentence, source_text):.2f}); the student has the problem, say the idea instead")
            continue
        # Measured as the share of the step's sentence found in this one: a step citing the concept's principle in a
        # clause keeps its own move and numbers, so the concept covers little of it; a copied step sentence is covered
        # almost whole however the block words around it
        for step_id, explanation in steps:
            share = max((_overlap(original, sentence) for _, original in _sentence_keys(explanation)), default=0.0)
            if share > OVERLAP_LIMIT:
                found.append(f"{label}: repeats the explanation of step {step_id} ('{sentence[:40]}', overlap "
                             f"{share:.2f}); {label} adds something the steps do not say")
                break
    return found


def _clauses(segment: str):
    from open_math import MathSyntaxError, parse_statement
    try:
        return parse_statement(checkable(segment), evaluate=False).clauses
    except (MathSyntaxError, ValueError, TypeError):
        return ()


def _formula_repeats(text: str, step_math: str) -> list[str]:
    """Formulas in a step's prose that restate the step's own displayed formula. One relation of a formula that shows
    several ($n=4$이면 beside n=4 or n=7) names a case or a value the sentence is about, and is not a repeat."""
    shown = [c for c in _clauses(step_math) if c.ops]
    return [match.group(1) for match in MATH_SEGMENT.finditer(text)
            if (written := [c for c in _clauses(match.group(1)) if c.ops]) and all(c in shown for c in written)
            and not (len(written) == 1 and len(shown) > 1)
            and not _NAMES_ITS_SOLUTION.match(text, match.end())]


# "$k\ln k=2$의 해 $k_0$": the equation names the number the sentence goes on to use, it is not a restatement
_NAMES_ITS_SOLUTION = re.compile(r"\s*(?:의|을|를)\s*(?:해|근|만족)")


# The step's formula appended after the last sentence, alone or as its parts joined by or / 또는 / commas
_TRAILING_FORMULAS = re.compile(r"(?<=[.!?。])((?:\s*\$[^$]{1,400}\$(?:\s*(?:or|and|또는|그리고|,))?)+)\s*$")


def _without_trailing_formula(text: str, step_math: str) -> str:
    """The explanation without the step's own formula written after its last sentence: that formula is displayed on
    the next line anyway, so dropping the copy changes nothing the student reads."""
    tail = _TRAILING_FORMULAS.search(text)
    if not tail or not text[:tail.start()].strip():
        return text
    shown = [c for c in _clauses(step_math) if c.ops]
    for segment in MATH_SEGMENT.findall(tail.group(1)):
        written = [c for c in _clauses(segment) if c.ops]
        if not written or any(c not in shown for c in written):
            return text
    return text[:tail.start()].rstrip()


_EARLIER_STEP = re.compile(r"(?<![A-Za-z0-9$])(s\d{1,2})(의 |에서 (?=구한|얻은|찾은|정한))")


def _name_earlier_steps(text, earlier: set[str]):
    """'s2의 관계식' written for an earlier step becomes '앞에서 구한 관계식', the wording the instructions ask for.
    Any other use of a step id (the step's own, a later one, a different sentence shape) is left to be rejected."""
    if not isinstance(text, str) or not earlier:
        return text
    parts = re.split(r"(\$[^$]{1,400}\$)", text)
    for index in range(0, len(parts), 2):
        parts[index] = _EARLIER_STEP.sub(
            lambda m: m.group(0) if m.group(1) not in earlier else "앞에서 구한 " if m.group(2) == "의 " else "앞에서 ",
            parts[index])
    return "".join(parts)


def _own_formula(wrong_math, selected) -> bool:
    """Whether a caution's wrong example is written in some step's math of the solution: the whole math, one of its
    comma-separated relations, or the head of one (a=36*(r+1)/(r-1) of a=36*(r+1)/(r-1)<0)."""
    if not isinstance(wrong_math, str) or not wrong_math.strip():
        return False
    wrong = re.sub(r"\s+", "", wrong_math)
    for step in selected.steps:
        math = re.sub(r"\s+", "", step.math or "")
        if not math:
            continue
        if math == wrong:
            return True
        for part in math.split(","):
            if part == wrong or (part.startswith(wrong) and part[len(wrong)] in "<>=≤≥≠"):
                return True
    return False


def _repair_structure(output: dict, selected, densities: dict[str, str] | None) -> None:
    """Mechanical slips fixed in place before checking: a fold step left out of the list gets its empty row, a fold
    step written anyway is emptied (its formula is shown without words), a step's formula appended after its
    explanation is dropped, and a reference to an earlier step by id is named as the instructions ask."""
    items = output.get("steps")
    if not isinstance(items, list) or not all(isinstance(row, dict) for row in items):
        return
    expected = [s.id for s in selected.steps]
    written = [row.get("source_step_id") for row in items]
    folded = {step_id for step_id, density in (densities or {}).items() if density == "fold"}
    if written != expected and written == [step_id for step_id in expected if step_id not in folded]:
        rows = iter(items)
        items = output["steps"] = [{"source_step_id": step_id, "heading": "", "explanation": ""}
                                   if step_id in folded else next(rows) for step_id in expected]
    if [row.get("source_step_id") for row in items] != expected:
        return
    earlier: set[str] = set()
    for row, step in zip(items, selected.steps):
        if step.id in folded:
            # A folded step keeps its short title (the server shows it only if it passes the label checks)
            row["explanation"] = ""
            row["heading"] = _name_earlier_steps(row.get("heading"), earlier) if isinstance(row.get("heading"), str) else ""
        else:
            for key in ("heading", "explanation"):
                row[key] = _name_earlier_steps(row.get(key), earlier)
            if isinstance(row.get("explanation"), str) and formula_shown(step.math):
                row["explanation"] = _without_trailing_formula(row["explanation"], step.math)
        earlier.add(step.id)
    for key in ("check", "teacher_points"):
        output[key] = _name_earlier_steps(output.get(key), earlier)
    for mistake in output.get("mistakes") or []:
        if isinstance(mistake, dict) and mistake.get("step_id") in expected:
            upto = set(expected[:expected.index(mistake["step_id"]) + 1])
            mistake["text"] = _name_earlier_steps(mistake.get("text"), upto)


def _normalize_output(output: dict, plain: bool = True) -> dict[str, list[str]]:
    """Prose fields made regular in place (x² -> $x^2$, $<=$ -> $\\le$, k=3 -> $k=3$), so what is checked is what is
    stored. Returns, by normalized text, the formulas that were written without dollars."""
    repaired: dict[str, list[str]] = {}

    def regular(text):
        found: list[str] = []
        text = normalize_prose(text, found, plain)
        if found:
            repaired.setdefault(text, []).extend(found)
        return text
    for key in ("title", "concept", "check", "teacher_points"):
        output[key] = regular(output.get(key))
    if "summary" in output:
        output["summary"] = regular(output["summary"])
    for row in output.get("steps") or []:
        if isinstance(row, dict):
            for key in ("heading", "explanation"):
                row[key] = regular(row.get(key))
    for mistake in output.get("mistakes") or []:
        if isinstance(mistake, dict):
            mistake["text"] = regular(mistake.get("text"))
    alternative = output.get("alternative")
    if isinstance(alternative, dict):
        alternative["explanation"] = regular(alternative.get("explanation"))
    return repaired


def _drop_repeats(output: dict) -> None:
    """A sentence a later block says again is taken out of that block (in place), in the order the blocks are
    checked: steps, concept, cautions, check, teacher_points. Said once is what the repeat rule asks for, so the
    rewrite it used to cost is not needed (one narration in thirty was refused for it alone, measured 2026-12-04).
    A block that would be left empty keeps its text and is refused as before."""
    said: set[str] = set()

    def once(text):
        if not isinstance(text, str) or not text.strip():
            return text
        pieces = SENTENCE_END.split(text.strip())
        keys = [re.sub(r"[^가-힣0-9□]", "", MATH_SEGMENT.sub("□", piece)) for piece in pieces]
        kept = [piece for piece, key in zip(pieces, keys) if len(key) < 10 or key not in said]
        said.update(key for key in keys if len(key) >= 10)
        return " ".join(kept) if kept and len(kept) < len(pieces) else text

    for row in output.get("steps") or []:
        if isinstance(row, dict):
            row["explanation"] = once(row.get("explanation"))
    output["concept"] = once(output.get("concept"))
    for mistake in output.get("mistakes") if isinstance(output.get("mistakes"), list) else []:
        if isinstance(mistake, dict):
            mistake["text"] = once(mistake.get("text"))
    for key in ("check", "teacher_points"):
        output[key] = once(output.get(key))


def _sentence_count(text: str) -> int:
    """Sentences of the prose alone: a formula counts as a word, so a period inside $...$ ends nothing."""
    return len([s for s in SENTENCE_END.split(MATH_SEGMENT.sub(" ", text).strip()) if s.strip()])


@dataclass
class _Checking:
    """One document being checked: what validate_document was given and what its block checks have found so far.
    Problems are appended in the order the blocks are checked; the repair prompt and the callers read them in it."""
    output: dict
    selected: Any
    source_text: str
    frame: str
    densities: dict[str, str] | None
    plan: dict
    limits: dict
    repaired: dict[str, list[str]]
    problems: list[str] = field(default_factory=list)
    jobs: list[list] = field(default_factory=list)
    owners: list[tuple[str, str, str]] = field(default_factory=list)
    first_said: dict[str, str] = field(default_factory=dict)  # normalized sentence -> the block that said it first
    student_sentences: int = 0

    @property
    def rules(self) -> dict:
        return valid_rules(self.plan.get("style"))

    def style(self, label: str, text: str, full: bool = True) -> list[str]:
        """What breaks the teacher's style in one block: the register always, the other rules (sentence length,
        connectives) only in blocks of several sentences (`full`). The plain -다 register keeps its own check."""
        rules = self.rules
        if rules.get("register", "da") == "da":
            found = register_problems(label, text)
            others = {name: rule for name, rule in rules.items() if name != "register"}
            if full:
                for name, rule in others.items():
                    found += FEATURES[name].problems(label, text, rule)
            return found
        return style_problems(label, text, rules) if full else FEATURES["register"].problems(label, text,
                                                                                             rules["register"])

    def add_text(self, label: str, text: str, seen: str) -> None:
        found, new_jobs, new_owners = text_problems(label, text, seen, self.source_text, self.repaired.get(text, ()))
        self.problems.extend(found)
        self.jobs.extend(new_jobs)
        self.owners.extend((owner[0], owner[1], "formula") for owner in new_owners)
        if label == "title" or label.endswith(" heading"):
            return
        if label != "teacher_points":
            self.student_sentences += _sentence_count(text)
        for normalized, sentence in _sentence_keys(text):
            earlier = self.first_said.setdefault(normalized, label)
            if earlier != label:
                self.problems.append(f"{label}: repeats a sentence of {earlier} ('{sentence[:40]}'); say it once")


def _check_step(doc: _Checking, index: int, row: dict) -> None:
    selected, densities, problems = doc.selected, doc.densities, doc.problems
    seen = " ".join(f"{s.claim} {s.math}" for s in selected.steps[:index + 1])
    step_id = row.get("source_step_id", index)
    step_density = densities.get(str(step_id), "full") if densities is not None else None

    if step_density == "fold":
        return  # emptied by _repair_structure: the formula is shown without words

    heading = row.get("heading")
    if not isinstance(heading, str) or not heading.strip():
        problems.append(f"{step_id}: empty heading")
    else:
        doc.add_text(f"{row['source_step_id']} heading", heading, seen)
        problems.extend(doc.style(f"{row['source_step_id']} heading", heading, full=False))

    text = row.get("explanation")
    if not isinstance(text, str) or not text.strip():
        raise ContractError("Empty explanation")
    doc.add_text(row["source_step_id"], text, seen)
    problems.extend(doc.style(row["source_step_id"], text))
    # A formula the page cannot print is not shown below the prose, so saying it there is no repeat
    repeats = _formula_repeats(text, selected.steps[index].math) if formula_shown(selected.steps[index].math) else []
    for segment in repeats:
        problems.append(f"{step_id}: writes ${segment}$, the step's own formula, which is displayed on its own line "
                        "right below the explanation; say why the move is made and name its numbers instead")

    if densities is not None:
        without_math = MATH_SEGMENT.sub(" ", text).strip()
        count = _sentence_count(text)
        low, high = doc.limits.get(step_density, (0, 99))
        if step_density in ("brief", "full") and not low <= count <= high:
            span = f"{low} sentence" if low == high == 1 else f"{low}-{high} sentences"
            problems.append(f"{step_id}: expected {span} for {step_density} step, got {count}")
        if step_density == "full" and _is_key(selected.steps[index]) and not WHY.search(without_math):
            problems.append(f"{step_id}: a key step says why this move is made (…므로 / …하기 위해 / …하면 …이 된다) "
                            "before what is done")


def _check_title(doc: _Checking, seen_all: str):
    title = doc.output.get("title")
    if not isinstance(title, str) or not title.strip():
        doc.problems.append("title: empty title")
    else:
        title_inner = MATH_SEGMENT.sub(r"\1", title).strip()
        if len(title_inner) > 30:
            doc.problems.append(f"title: expected at most 30 characters, got {len(title_inner)}")
        prose_title = MATH_SEGMENT.sub("", title)
        # A lone letter (x좌표, f(x)) or a figure's capitals (ABCD) is a name from the problem, as in any sentence
        if any(not word.isupper() for word in re.findall(r"[A-Za-z]{2,}", prose_title)):
            doc.problems.append("title: English words are not allowed outside $...$")
        doc.add_text("title", title, seen_all)
    return title


def _check_concept(doc: _Checking, seen_all: str, step_texts: list[tuple[str, str]]):
    concept = doc.output.get("concept")
    problems = doc.problems
    if doc.plan["concept"] == "omit":
        concept = ""  # planned out: dropped, not rejected
    elif not isinstance(concept, str) or not concept.strip():
        problems.append("concept: empty concept")
    else:
        count = _sentence_count(concept)
        low, high = doc.limits["concept"]
        if not low <= count <= high:
            problems.append(f"concept: expected {low}-{high} sentences, got {count}")
        doc.add_text("concept", concept, seen_all)
        problems.extend(doc.style("concept", concept))
        problems.extend(_restatements("concept", concept, doc.source_text, step_texts))
        answer = answer_text(doc.selected.final_answer)
        if answer.strip().lower() != "proof":
            for segment in MATH_SEGMENT.findall(concept):
                doc.jobs.append(["same_answer", [checkable(segment), answer]])
                doc.owners.append(("concept", segment, "answer"))
    return concept


def _planned_mistakes(doc: _Checking) -> list:
    """The mistakes the plan and the frame allow, with the problems of the list as a whole (how many, which
    categories, which steps); a caution the plan does not list is dropped here."""
    frame, plan, problems = doc.frame, doc.plan, doc.problems
    mistakes = doc.output.get("mistakes", [])
    if not isinstance(mistakes, list):
        problems.append("mistakes: must be an array")
        mistakes = []
    categories = [m.get("category") for m in mistakes if isinstance(m, dict)]
    if frame == "mistakes":
        if not 2 <= len(mistakes) <= 3:
            problems.append(f"mistakes: expected 2-3 items for mistakes frame, got {len(mistakes)}")
        if categories.count("arithmetic") > 1:
            problems.append(f"mistakes: at most 1 arithmetic mistake allowed, got {categories.count('arithmetic')}")
        if not any(c in CATEGORIES and c != "arithmetic" for c in categories):
            problems.append("mistakes: at least 1 non-arithmetic mistake required")
    caution_steps = [c["step_id"] for c in plan["cautions"]]
    if frame != "mistakes":
        # A caution for a step the plan does not list is a block planned out: dropped, not rejected (the plan shows
        # at most CAUTION_LIMIT of the traps, and the model may still write one for a trap it found)
        mistakes = [m for m in mistakes if not isinstance(m, dict) or m.get("step_id") in caution_steps]
        written = [m.get("step_id") for m in mistakes if isinstance(m, dict)]
        if sorted(written) != sorted(caution_steps):
            problems.append(f"mistakes: expected one caution for each of the steps {caution_steps} for {frame} frame, "
                            f"got {written}")
    missing = [s for s in caution_steps if s not in {m.get("step_id") for m in mistakes if isinstance(m, dict)}]
    if frame == "mistakes" and missing:
        problems.append(f"mistakes: the caution steps {missing} need an item")
    return mistakes


def _check_mistakes(doc: _Checking, seen_all: str) -> list:
    mistakes = _planned_mistakes(doc)
    problems = doc.problems
    valid_step_ids = {s.id for s in doc.selected.steps}
    for i, m in enumerate(mistakes):
        if not isinstance(m, dict):
            problems.append(f"mistake[{i}]: must be an object")
            continue
        if m.get("step_id") not in valid_step_ids:
            problems.append(f"mistake[{i}]: unknown step_id '{m.get('step_id')}'")
        if m.get("category") not in CATEGORIES:
            problems.append(f"mistake[{i}]: invalid category '{m.get('category')}'")
        wrong_math = m.get("wrong_math")
        if isinstance(wrong_math, str) and wrong_math.strip():
            doc.jobs.append(["check", [checkable(wrong_math.strip()), "closed"]])
            doc.owners.append((f"mistake[{i}]", wrong_math.strip(), "wrong_math"))
        if isinstance(m.get("text"), str) and m["text"].strip():
            doc.add_text(f"mistake[{i}]", m["text"], seen_all)
            problems.extend(doc.style(f"mistake[{i}]", m["text"]))
    return mistakes


def _check_planned_block(doc: _Checking, name: str, seen_all: str, step_texts: list[tuple[str, str]] | None):
    """check or teacher_points: emptied when the plan leaves it out, needed when the plan requires it, and held to
    what any sentence is held to when written. `step_texts` is given for the block that must not restate the problem
    or a step (check); teacher_points is for the teacher and may."""
    text = doc.output.get(name)
    if doc.plan[name] == "omit":
        text = ""
    elif doc.plan[name] == "required" and (not isinstance(text, str) or not text.strip()):
        doc.problems.append(f"{name}: required for this problem")
    if isinstance(text, str) and text.strip():
        doc.add_text(name, text, seen_all)
        doc.problems.extend(doc.style(name, text))
        if step_texts is not None:
            doc.problems.extend(_restatements(name, text, doc.source_text, step_texts))
    return text


def _check_summary(doc: _Checking, seen_all: str) -> str:
    """The one-line summary sits outside the explanation (no budget, no repeat check). It is held to what any sentence
    is held to, but a summary that fails is left out instead of costing another paid attempt at the whole document:
    the caller then falls back to the step headings."""
    summary = doc.output.get("summary")
    summary = summary.strip() if isinstance(summary, str) else ""
    if summary:
        found, summary_jobs, summary_owners = text_problems("summary", summary, seen_all, doc.source_text,
                                                            doc.repaired.get(doc.output.get("summary"), ()))
        found += doc.style("summary", summary, full=False)
        if (found or _sentence_count(summary) != 1 or len(MATH_SEGMENT.sub(r"\1", summary)) > SUMMARY_LIMIT
                or any(not word.isupper() for word in re.findall(r"[A-Za-z]{2,}", MATH_SEGMENT.sub("", summary)))):
            summary = ""
        else:
            doc.jobs.extend(summary_jobs)
            doc.owners.extend((owner[0], owner[1], "summary") for owner in summary_owners)
    return summary


def _check_alternative(doc: _Checking, alternative) -> str:
    alt_text = ""
    if doc.plan.get("alternative") and alternative is not None:
        written = doc.output.get("alternative") if isinstance(doc.output.get("alternative"), dict) else {}
        alt_text = written.get("explanation") if isinstance(written.get("explanation"), str) else ""
        if written.get("path_id") != alternative.id or not alt_text.strip():
            doc.problems.append(f"alternative: explain path {alternative.id} as 다른 풀이")
        else:
            count = _sentence_count(alt_text)
            low, high = doc.limits.get("alternative", (2, 5))
            if not low <= count <= high:
                doc.problems.append(f"alternative: expected {low}-{high} sentences, got {count}")
            # Its formulas are checked against its own verified steps
            doc.add_text("alternative", alt_text, " ".join(f"{s.claim} {s.math}" for s in alternative.steps))
            doc.problems.extend(doc.style("alternative", alt_text))
    return alt_text


def _within_total(doc: _Checking, check):
    """The check block as it stays once the document's sentence total is applied: an optional check that alone
    puts the explanation over the total is left out, with everything that was found in it."""
    plan = doc.plan
    hard_total = doc.limits.get("total") or plan.get("total")
    check_count = _sentence_count(check) if isinstance(check, str) and check.strip() else 0
    if (hard_total and plan["check"] == "optional" and doc.student_sentences > hard_total
            and doc.student_sentences - check_count <= hard_total):
        # An optional check is the block the plan lets go: leaving it out keeps the explanation instead of paying for
        # a rewrite to cut one or two sentences (63 recorded narrations were refused for the total alone, 2026-11-22)
        check, doc.student_sentences = "", doc.student_sentences - check_count
        doc.problems[:] = [p for p in doc.problems if not p.startswith("check")]
        kept = [i for i, owner in enumerate(doc.owners) if owner[0] != "check"]
        doc.jobs[:], doc.owners[:] = [doc.jobs[i] for i in kept], [doc.owners[i] for i in kept]
    if hard_total and doc.student_sentences > hard_total:
        doc.problems.append(f"document: {doc.student_sentences} sentences for students, at most {hard_total}; fold routine "
                            "steps into one sentence and cut filler and repeats, not reasons")
    return check


def _apply_results(doc: _Checking, results: list, summary: str, mistakes: list) -> str:
    """What the CAS found, by what each formula was checked for. Returns the summary, emptied if a formula in it is
    false or unreadable."""
    for (label, expr, kind), result in zip(doc.owners, results):
        if kind == "answer":
            if result is True:
                doc.problems.append(f"concept: ${expr}$ gives the final answer; concept names the idea, the steps reach the answer")
            continue
        outcome, _detail = result
        if kind == "summary":
            if outcome in ("fail", "syntax"):
                summary = ""  # a false or unreadable formula: the summary is left out, the explanation stands
            continue
        if kind == "formula":
            problem = formula_problem(label, expr, result)
            if problem:
                doc.problems.append(problem)
        elif kind == "wrong_math" and outcome == "syntax":
            # Optional and shown as a formula: one that cannot be read is left out, the caution's sentence stays
            mistakes[int(label[len("mistake["):-1])]["wrong_math"] = ""
    return summary


def _shown_mistakes(mistakes: list, frame: str, plan: dict, selected) -> list:
    by_step = {c["step_id"]: c["category"] for c in plan["cautions"]}
    # A caution whose wrong example is a formula of the solution itself shows a true statement as the mistake
    # (judged 2027-09, 미적분 29). The closed check cannot tell: a true calculation on the wrong quantities is a valid
    # wrong example. So the caution is left out, like a block planned out, rather than costing a retry; the mistakes
    # frame, whose items are its body, keeps the item without the formula.
    if frame == "mistakes":
        mistakes = [{**m, "wrong_math": ""} if isinstance(m, dict) and _own_formula(m.get("wrong_math"), selected)
                    else m for m in mistakes]
    else:
        mistakes = [m for m in mistakes if not (isinstance(m, dict) and _own_formula(m.get("wrong_math"), selected))]
    if frame != "mistakes":  # a caution's label comes from the trap found while solving, not the model's guess
        mistakes = [{**m, "category": by_step.get(m.get("step_id"), m.get("category"))} for m in mistakes]
    return mistakes


def step_order_problems(items, selected) -> list[str]:
    """Why the narrated steps do not follow the solution one to one, in words a repair can act on. Live run L
    (2026-12-06) narrated step s2 twice and was sent back with no reason, then spent another repair."""
    expected = [step.id for step in selected.steps]
    if not isinstance(items, list):
        return [f"steps: a list with one entry per solution step, in order: {', '.join(expected)}"]
    given = [item.get("source_step_id") if isinstance(item, dict) else None for item in items]
    if given == expected:
        return []
    problems = [f"step {step_id}: narrated {given.count(step_id)} times; narrate it once, and put anything more "
                f"about it in that one explanation" for step_id in dict.fromkeys(given) if given.count(step_id) > 1]
    problems += [f"step {step_id}: missing" for step_id in expected if step_id not in given]
    problems += [f"step {step_id!r}: not a step of this solution" for step_id in dict.fromkeys(given)
                 if step_id not in expected]
    if not problems:
        problems.append(f"steps: follow the solution's order {', '.join(expected)}")
    return [*problems, f"steps: exactly one entry per solution step, in order: {', '.join(expected)}"]


def validate_document(output: dict, selected, source_text: str = "", frame: str = "standard",
                      densities: dict[str, str] | None = None, plan: dict | None = None,
                      alternative=None) -> tuple[list, dict]:
    if not isinstance(output, dict):
        raise ContractError("Invalid narration document format")
    _repair_structure(output, selected, densities)
    items = output.get("steps")
    order = step_order_problems(items, selected)
    if order:
        raise _rejected("Narration step omission, duplication or reordering", order)
    plan = plan or legacy_plan(frame)
    # -니다 is rewritten as -다 only for a document in the plain register; a teacher's -습니다 style keeps it
    repaired = _normalize_output(output, valid_rules(plan.get("style")).get("register", "da") == "da")
    _drop_repeats(output)

    limits = plan.get("hard") or {"concept": plan["concept"], "full": plan["full"], "brief": plan["brief"]}
    checking = _Checking(output, selected, source_text, frame, densities, plan, limits, repaired)

    # The blocks in the order the problems are reported
    for index, row in enumerate(items):
        _check_step(checking, index, row)
    seen_all = " ".join(f"{s.claim} {s.math}" for s in selected.steps)
    step_texts = [(row.get("source_step_id"), row["explanation"]) for row in items
                  if isinstance(row.get("explanation"), str) and row["explanation"].strip()]
    title = _check_title(checking, seen_all)
    concept = _check_concept(checking, seen_all, step_texts)
    mistakes = _check_mistakes(checking, seen_all)
    check = _check_planned_block(checking, "check", seen_all, step_texts)
    teacher_points = _check_planned_block(checking, "teacher_points", seen_all, None)
    summary = _check_summary(checking, seen_all)
    alt_text = _check_alternative(checking, alternative)
    check = _within_total(checking, check)

    results = formula_results(checking.jobs, bounded)
    if results is None:
        # A timed-out check is not a pass: unverified formulas must not be released.
        raise _rejected("Narration document could not be checked", [TIMED_OUT])
    summary = _apply_results(checking, results, summary, mistakes)
    if checking.problems:
        raise _rejected("Narration document is invalid", checking.problems)

    mistakes = _shown_mistakes(mistakes, frame, plan, selected)
    document = {
        "title": title if isinstance(title, str) else "",
        "frame": frame,
        "concept": concept if isinstance(concept, str) else "",
        "mistakes": mistakes if isinstance(mistakes, list) else [],
        "check": check if isinstance(check, str) else "",
        "teacher_points": teacher_points if isinstance(teacher_points, str) else "",
        "alternative": {"path_id": alternative.id, "explanation": alt_text.strip()} if alt_text.strip() else None,
        "summary": summary,
    }
    return items, document
