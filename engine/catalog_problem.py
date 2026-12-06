"""Problem model built from extracted facts, plus answer reading and comparison."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from catalog_contract import PROBLEM_METHODS
from catalog_parser import (
    InvalidMath,
    UnsupportedMath,
    _equal,
    _sympy,
    parse_expression,
)
from contracts import ExtractedFacts


def _positive(value, key: str):
    number = parse_expression(value)
    if number.is_positive is not True:
        raise InvalidMath(f"{key} must be positive")
    return number


@dataclass
class _Problem:
    kind: str
    answer: Any
    required: set[str]
    values: dict
    expression: Any = None
    variable: Any = None
    relation: str = "="
    formula: Any = None


def _problem(facts: ExtractedFacts) -> _Problem:
    sp = _sympy()
    kind = facts.problem_type
    if kind not in PROBLEM_METHODS:
        raise UnsupportedMath(f"Unsupported problem type: {kind}")
    if facts.multiple_problems or facts.unknowns:
        raise UnsupportedMath("Ambiguous or incomplete source facts")
    if len({f.key for f in facts.facts}) != len(facts.facts) or len({f.id for f in facts.facts}) != len(facts.facts):
        raise InvalidMath("Duplicate fact keys or IDs")
    v = facts.values()
    required: set[str] = set()

    def require(*keys):
        required.update(keys)
        if any(key not in v for key in keys):
            raise InvalidMath("Missing authoritative facts: " + ", ".join(keys))

    def dimension(key):
        require(key)
        return _positive(v[key], key)

    if kind in {"linear_equation", "quadratic_equation", "quadratic_inequality", "vertex"}:
        require("expression")
        variable_name = v.get("variable", "x")
        if "variable" in v:
            required.add("variable")
        expression = parse_expression(v["expression"], (variable_name,))
        variable = sp.Symbol(variable_name, real=True)
        try:
            polynomial = sp.Poly(expression, variable)
        except sp.PolynomialError as exc:
            raise UnsupportedMath("Only polynomial algebra is supported") from exc
        degree = 1 if kind == "linear_equation" else 2
        if polynomial.degree() != degree:
            raise InvalidMath(f"{kind} requires a degree-{degree} expression")
        relation = v.get("relation", "=")
        if "relation" in v:
            required.add("relation")
        if kind == "quadratic_inequality":
            if relation not in {"<", "<=", ">", ">="}:
                raise InvalidMath("Missing or invalid inequality relation")
            answer = sp.solve_univariate_inequality(_relation(expression, 0, relation), variable, relational=False)
        elif kind == "vertex":
            a, b, _ = polynomial.all_coeffs()
            x = -b / (2 * a)
            answer = (x, sp.simplify(expression.subs(variable, x)))
        else:
            if relation != "=":
                raise InvalidMath("Equation requires equality relation")
            roots = sp.solveset(expression, variable, domain=sp.S.Reals)
            if not isinstance(roots, sp.FiniteSet) and roots != sp.S.EmptySet:
                raise UnsupportedMath("Nonfinite root sets are unsupported")
            answer = roots
        return _Problem(kind, answer, required, v, expression, variable, relation)
    if kind in {"distance", "midpoint", "slope"}:
        require("points")
        points = v["points"]
        if not isinstance(points, list) or len(points) != 2 or any(not isinstance(p, list) or len(p) != 2 for p in points):
            raise InvalidMath("points must contain two coordinate pairs")
        (x1, y1), (x2, y2) = [[parse_expression(c) for c in p] for p in points]
        if kind == "distance":
            answer = sp.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
        elif kind == "midpoint":
            answer = ((x1 + x2) / 2, (y1 + y2) / 2)
        else:
            if _equal(x2, x1):
                raise UnsupportedMath("Vertical slope is undefined")
            answer = (y2 - y1) / (x2 - x1)
        return _Problem(kind, answer, required, v, formula=answer)
    if kind in {"pythagorean", "similarity"}:
        premise = "right_angle" if kind == "pythagorean" else "similar"
        require(premise)
        if v[premise] is not True:
            raise InvalidMath(f"Explicit {premise} premise is false")
        fact = next(f for f in facts.facts if f.key == premise)
        if fact.origin not in {"explicit_text", "explicit_mark"}:
            raise UnsupportedMath(f"{premise} requires explicit source evidence")
        if kind == "pythagorean":
            answer = sp.sqrt(dimension("a") ** 2 + dimension("b") ** 2)
        else:
            answer = dimension("known_length") * dimension("scale_factor")
        return _Problem(kind, answer, required, v, formula=answer)
    if kind == "prism_volume":
        answer = dimension("base_area") * dimension("height")
    else:
        radius = dimension("radius")
        if kind.startswith("sphere_"):
            answer = 4 * sp.pi * radius ** 3 / 3 if kind == "sphere_volume" else 4 * sp.pi * radius ** 2
        else:
            height = dimension("height")
            if kind == "cylinder_volume":
                answer = sp.pi * radius ** 2 * height
            elif kind == "cylinder_surface":
                answer = 2 * sp.pi * radius * (radius + height)
            elif kind == "cone_volume":
                answer = sp.pi * radius ** 2 * height / 3
            else:
                slant = dimension("slant_height")
                if not _equal(slant ** 2, radius ** 2 + height ** 2):
                    raise InvalidMath("Cone slant height contradicts radius and height")
                answer = sp.pi * radius * (radius + slant)
    return _Problem(kind, sp.simplify(answer), required, v, formula=answer)


def _relation(left, right, operator):
    sp = _sympy()
    return {"=": sp.Eq, "<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}[operator](left, right)


def _statement(text: str, problem: _Problem):
    parts = re.split(r"(<=|>=|=|<|>)", text.strip())
    if len(parts) != 3:
        raise UnsupportedMath("A check needs one mathematical comparison")
    variables = (str(problem.variable),) if problem.variable is not None else ()
    return parse_expression(parts[0], variables), parts[1], parse_expression(parts[2], variables)


def _read_answer(value: Any, problem: _Problem):
    sp = _sympy()
    if isinstance(value, str) and value.strip().startswith(("[", "{")):
        try:
            value = json.loads(value)
        except (ValueError, TypeError) as exc:
            raise InvalidMath("Malformed structured answer") from exc
    if problem.kind in {"linear_equation", "quadratic_equation"}:
        if not isinstance(value, list):
            raise InvalidMath("Equation answer must be a list of real roots")
        roots = [parse_expression(root) for root in value]
        if len(set(roots)) != len(roots):
            raise InvalidMath("Duplicate roots")
        return sp.FiniteSet(*roots)
    if problem.kind in {"vertex", "midpoint"}:
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            raise InvalidMath("Coordinate answer must have two entries")
        return tuple(parse_expression(c) for c in value)
    if problem.kind == "quadratic_inequality":
        if not isinstance(value, dict) or set(value) != {"intervals"} or not isinstance(value["intervals"], list):
            raise InvalidMath("Inequality answer must contain canonical intervals")
        intervals = []
        for item in value["intervals"]:
            if not isinstance(item, dict) or set(item) != {"lower", "upper", "lower_closed", "upper_closed"}:
                raise InvalidMath("Malformed interval")
            lower, upper = item["lower"], item["upper"]
            lc, uc = item["lower_closed"], item["upper_closed"]
            if not isinstance(lc, bool) or not isinstance(uc, bool):
                raise InvalidMath("Interval closure must be boolean")
            if (lower is None and lc) or (upper is None and uc):
                raise InvalidMath("Infinity cannot be a closed boundary")
            low = -sp.oo if lower is None else parse_expression(lower)
            high = sp.oo if upper is None else parse_expression(upper)
            if (low > high) is sp.true or (low == high and not (lc and uc)):
                raise InvalidMath("Empty or reversed interval")
            intervals.append(sp.Interval(low, high, left_open=not lc, right_open=not uc))
        return sp.Union(*intervals)
    return parse_expression(value)


def _same_answer(actual, expected) -> bool:
    sp = _sympy()
    if isinstance(expected, sp.Set):
        return actual == expected
    if isinstance(expected, tuple):
        return isinstance(actual, tuple) and len(actual) == len(expected) and all(_equal(a, b) for a, b in zip(actual, expected))
    return _equal(actual, expected)
