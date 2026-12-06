"""What the explanation's steps say about a drawing: the point names a step uses, the values its text and math
print, and the relations (a height, a chord, a distance) it talks about."""

from __future__ import annotations

import math
import re

from open_math import MathSyntaxError, parse_statement
from scene_geometry import _close, _number

NAME_RUN = re.compile(r"[A-Z][A-Z0-9']{0,7}")
NUMBER_TOKEN = re.compile(r"\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?")
# A step that talks about these relations can tie the construction it asks for even when it omits the point's name.
DISTANCE_STEP_WORDS = ("피타고라스", "직각삼각형", "빗변", "두 점 사이", "거리", "가로", "세로")
HEIGHT_STEP_WORDS = ("높이", "수선", "수직", "직각")
CHORD_STEP_WORDS = ("현", "중심", "반지름")
RADIUS_STEP_WORDS = ("반지름", "중심")  # a radius belongs to a step about the radius, not to any chord step


def _run_names(run: str) -> list[str]:
    """The point names in a capital run: AB names A and B, OA·OB names four points, but P' is its own point."""
    names, i = [], 0
    while i < len(run):
        if not run[i].isupper():
            i += 1
            continue
        j = i + 1
        while j < len(run) and run[j] == "'":
            j += 1
        while j < len(run) and run[j].isdigit():
            j += 1
        names.append(run[i:j])
        i = j
    return names


def _mentions(name: str, texts: list[str]) -> bool:
    """Whether an explanation text names this point. A run of capital letters is a point or a line through points
    (AB names A and B, \\overline{CD} names C and D), so any run whose names include it counts."""
    if not name:
        return False
    return any(name in _run_names(run) for text in texts for run in NAME_RUN.findall(text or ""))


def _step_names(steps: list[str]) -> list[str]:
    """The point and line names the steps use, for telling the model what it may rename an addition to."""
    found = {run for text in steps for run in NAME_RUN.findall(text or "")}
    return sorted(found)


def _has_step(steps: list[str], words: tuple[str, ...]) -> bool:
    return any(word in (text or "") for word in words for text in steps)


def _normalized_formula(text: str) -> str:
    return (text or "").replace("\\", "").replace("{", "").replace("}", "").replace("$", "").replace(" ", "").replace(
        "√", "sqrt")


def _step_values(steps: list[str]) -> list[float]:
    values = []
    for text in steps:
        for token in NUMBER_TOKEN.findall(text or ""):
            try:
                values.append(_number(token))
            except ValueError:
                pass
    return values


def _value_used(text: str, steps: list[str]) -> bool:
    """Whether a step's text or math uses this printed value, exactly or as the same number."""
    if not text:
        return False
    try:
        value = _number(text)
    except ValueError:
        value = None
    if value is not None and any(_close(value, seen) for seen in _step_values(steps)):
        return True
    wanted = _normalized_formula(text)
    if "/" not in wanted and "sqrt" not in wanted:
        return False  # a bare number was already compared numerically
    return any(wanted and wanted in _normalized_formula(step) for step in steps)


def _pretty_form(text: str) -> str:
    """How the step's math reads to a teacher: 3*sqrt(3) -> 3√3, 2*sqrt(7) -> 2√7."""
    form = str(text).replace(" ", "").replace("*", "·").replace("·√", "√")
    while "sqrt(" in form:
        start = form.index("sqrt(")
        end = form.find(")", start)
        if end < 0:
            break
        form = f"{form[:start]}√{form[start + 5:end]}{form[end + 1:]}"
    return form.replace("·√", "√")


def _closed_value(operand) -> float | None:
    """A closed operand's value when it is a real number of a drawable size."""
    try:
        if operand.free_symbols:
            return None
        value = complex(operand.evalf())
    except (AttributeError, TypeError, ValueError):
        return None
    if abs(value.imag) < 1e-9 and math.isfinite(value.real) and abs(value.real) <= 1e4:
        return value.real
    return None


def _math_forms(text: str) -> list[tuple[float, str]]:
    """The values a step's math computes, with the exact form they are written in (`r=sqrt(3)/2` -> (0.866, √3/2))."""
    forms: list[tuple[float, str]] = []
    if not isinstance(text, str) or not text:
        return forms
    try:
        clauses = parse_statement(text).clauses
    except (MathSyntaxError, IndexError):
        return forms
    for clause in clauses:
        for operand in clause.operands:
            value = _closed_value(operand)
            if value is not None and not any(_close(value, seen) for seen, _form in forms):
                forms.append((value, _pretty_form(operand)))
    return forms


def _math_exprs(text: str) -> list[tuple[float, str]]:
    """The values a step's math computes, each with its expression in the grammar (`CH=sqrt(3)` -> (1.732, sqrt(3)))."""
    found: list[tuple[float, str]] = []
    try:
        clauses = parse_statement(text).clauses if isinstance(text, str) and text else []
    except (MathSyntaxError, IndexError):
        return found
    for clause in clauses:
        for operand in clause.operands:
            value = _closed_value(operand)
            if value is not None and not any(_close(value, seen) for seen, _ in found):
                found.append((value, str(operand)))
    return found


def _math_values(text: str) -> list[float]:
    return [value for value, _form in _math_forms(text)]


def _point_hint(steps: list[str]) -> str:
    names = sorted({name for text in steps for run in NAME_RUN.findall(text or "") for name in _run_names(run)})
    return f"the step names {', '.join(names[:12])}" if names else "the step names no points"


def _names_hint(steps: list[str]) -> str:
    names = _step_names(steps)
    if not names:
        return "name it in a step's text or math"
    return f"the steps name {', '.join(names[:12])}; rename it to one of those names"


def _mention_count(name: str, steps: list[str]) -> int:
    return sum(1 for text in steps for run in NAME_RUN.findall(text or "") if name in _run_names(run))


def _scene_name_for(name: str, names: set[str], steps: list[str]) -> str:
    """The variant of a point name the steps use most (or the only one they use) when the scene has just one."""
    if not name:
        return name
    base = name.rstrip("'")
    primed = base + "'"
    other = base if name.endswith("'") else primed
    if other in names:
        return name  # both the plain and the primed point are drawn: they are different points
    base_count, primed_count = _mention_count(base, steps), _mention_count(primed, steps)
    if not base_count and not primed_count:
        return name
    return base if base_count >= primed_count else primed


def _stage_text(stage, steps: list[str], step_ids: list[str] | None) -> list[str]:
    """The step text a stage adds its construction for, from its stepId (empty when the id is unknown)."""
    step_id = stage.get("stepId", "") if isinstance(stage, dict) else ""
    if step_ids and step_id in step_ids:
        index = step_ids.index(step_id)
        if index < len(steps):
            return [steps[index]]
    return []
