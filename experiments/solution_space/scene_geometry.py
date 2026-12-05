"""Numbers, coordinates and plane geometry read from a scene: a formula as a number or a function of x, the points'
coordinates, the circles' values, and the tests the checks share (same point, on a segment, perpendicular)."""

from __future__ import annotations

import math
import re

from open_math import MathSyntaxError, parse_statement
from scene_schema import TOLERANCE


def _number(text: str) -> float:
    try:
        value = complex(parse_statement(text).clauses[0].operands[0].evalf())
    except (MathSyntaxError, TypeError, ValueError, AttributeError, IndexError) as error:
        raise ValueError(f"not a number: {text!r}") from error
    if abs(value.imag) > 1e-9 or not math.isfinite(value.real) or abs(value.real) > 1e4:
        raise ValueError(f"not a real number of a drawable size: {text!r}")
    return value.real


def _function(text: str):
    """A formula in x alone, as a sympy expression."""
    import sympy as sp
    try:
        clause = parse_statement(text).clauses[0]
    except (MathSyntaxError, IndexError) as error:
        raise ValueError(f"not a formula: {text!r}") from error
    expr = clause.operands[-1] if clause.ops == ("=",) else clause.operands[0]
    if {s.name for s in expr.free_symbols} - {"x"}:
        raise ValueError(f"a curve is a function of x alone: {text!r}")
    return expr, sp.Symbol("x")


def _at(expr, x: float) -> float | None:
    import sympy as sp
    try:
        value = complex(expr.subs(sp.Symbol("x"), x).evalf())
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return value.real if abs(value.imag) < 1e-9 and math.isfinite(value.real) else None


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE * max(1.0, abs(a), abs(b))


def solved_for_y(left, right):
    """An equation as y = ... when it is first-degree in y: extraction writes y = x^2 - 2x as y-(x^2-2x)=0 (left
    minus right, the extract task's normal form), and a graph read only as y = ... missed every such function; a
    correct curve was then refused as one the problem does not state (2026-12-05). Anything else is left as it is,
    a conic among them."""
    import sympy as sp
    y = sp.Symbol("y")
    if getattr(left, "is_Symbol", False) and left.name == "y":
        return left, right
    try:
        expr = sp.sympify(left - right)
    except (TypeError, ValueError, sp.SympifyError):
        return left, right
    named = {s.name: s for s in expr.free_symbols}
    if "y" not in named:
        return left, right
    expr = expr.subs(named["y"], y)
    try:
        if sp.degree(expr, y) != 1:
            return left, right
        solved = sp.solve(expr, y)
    except (sp.PolynomialError, NotImplementedError, TypeError, ValueError):
        return left, right
    return (y, solved[0]) if len(solved) == 1 else (left, right)


def known_functions(texts: list[str]) -> list:
    """Functions the problem or the solution states: right-hand sides of y=..., f(x)=... in x, from facts and step
    math, so a drawn curve can be matched to one of them.

    Three more count as stated, each put together only from what those texts say (illustrations of correct
    solutions were refused for them, measured 2026-12-04): a function with the values the solution found for its
    letters (f(x)=x^3+a*x^2 and a=-3 give x^3-3*x^2), a function written with another stated one (g(x)=f(x)-2),
    and the horizontal line at a stated value (y=2, k=4: the line a count of solutions is read against). A letter
    given two values (a case split) is not filled in."""
    from sympy.core.function import AppliedUndef
    found, rights, values, definitions = [], [], {}, {}
    for text in texts:
        for part in re.split(r"[,;]| and ", text or ""):
            if "=" not in part:
                continue
            try:
                clause = parse_statement(part.strip()).clauses[0]
            except (MathSyntaxError, IndexError):
                continue
            if clause.ops != ("=",):
                continue
            left, right = solved_for_y(*clause.operands)
            rights.append(right)
            if right.free_symbols and {s.name for s in right.free_symbols} <= {"x"}:
                found.append(right)
            if getattr(left, "is_Symbol", False) and left.name != "x" and getattr(right, "is_number", False):
                values.setdefault(left, set()).add(right)
            elif isinstance(left, AppliedUndef) and [getattr(a, "name", None) for a in left.args] == ["x"]:
                definitions.setdefault(left.func, []).append(right)
    letters = {symbol: next(iter(found_values)) for symbol, found_values in values.items()
               if len(found_values) == 1 and symbol.name != "y"}
    single = {function: rights_[0] for function, rights_ in definitions.items() if len(rights_) == 1}
    for right in rights:
        filled = right
        for _ in range(3):  # g is written with f, f with its letters
            calls = [call for call in filled.atoms(AppliedUndef)
                     if call.func in single and [getattr(a, "name", None) for a in call.args] == ["x"]]
            if not calls:
                break
            filled = filled.subs({call: single[call.func] for call in calls})
        filled = filled.subs(letters)
        if (filled != right and not filled.atoms(AppliedUndef) and filled.free_symbols
                and {s.name for s in filled.free_symbols} <= {"x"}):
            found.append(filled)
    found.extend(value for found_values in values.values() for value in found_values)
    return found


OVERLINE = re.compile(r"\\overline\{\\?(?:mathrm\{)?([A-Z])\}?([A-Z])\}?\}?\s*=\s*([0-9.]+|\\sqrt\{[0-9]+\}|[0-9]+\\sqrt\{[0-9]+\})")


def _latex_length(text: str) -> float:
    match = re.fullmatch(r"([0-9.]*)\\sqrt\{([0-9]+)\}", text)
    if match:
        return (float(match.group(1)) if match.group(1) else 1.0) * math.sqrt(float(match.group(2)))
    return float(text)


def _segment_key(segment: dict) -> frozenset[str]:
    return frozenset((segment.get("from", ""), segment.get("to", "")))


def _stage(item) -> int:
    value = item.get("stage", 0) if isinstance(item, dict) else 0
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _angle_at(vertex: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float | None:
    u, v = (a[0] - vertex[0], a[1] - vertex[1]), (b[0] - vertex[0], b[1] - vertex[1])
    if math.hypot(*u) < 1e-9 or math.hypot(*v) < 1e-9:
        return None
    return math.degrees(math.acos(max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) /
                                               (math.hypot(*u) * math.hypot(*v))))))


def _formatted(value: float) -> str:
    return f"{value:.6g}"


def _coords(output: dict) -> dict[str, tuple[float, float]]:
    points = {}
    for p in output.get("points", []):
        if not isinstance(p, dict):
            continue
        try:
            points[p.get("name", "")] = (_number(p.get("x", "")), _number(p.get("y", "")))
        except ValueError:
            continue
    return points


def _center_of(output: dict, circle: dict) -> tuple[float, float] | None:
    """The coordinates of the first point named as the circle's centre, when they are numbers."""
    for p in output.get("points", []):
        if isinstance(p, dict) and p.get("name") == circle.get("center"):
            try:
                return (_number(p.get("x", "")), _number(p.get("y", "")))
            except ValueError:
                return None
    return None


def _circle_values(output: dict) -> list[tuple[tuple[float, float], float, str]]:
    circles = []
    for c in output.get("circles", []):
        center = _center_of(output, c)
        try:
            radius = _number(c.get("radius", ""))
        except ValueError:
            continue
        if center is not None and radius > 0:
            circles.append((center, radius, c.get("center", "")))
    return circles


def _midpoint(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def _same_point(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return _close(a[0], b[0]) and _close(a[1], b[1])


def _on_line(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> bool:
    """Whether p lies on the segment ab: collinear and between the ends."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    if length < 1e-12:
        return False
    cross = (p[0] - a[0]) * dy - (p[1] - a[1]) * dx
    if abs(cross) > 1e-6 * max(1.0, math.sqrt(length)):
        return False
    projection = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length
    return -1e-6 <= projection <= 1 + 1e-6


def _perpendicular(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float],
                   d: tuple[float, float]) -> bool:
    ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
    scale = math.hypot(ux, uy) * math.hypot(vx, vy)
    return scale > 1e-9 and abs(ux * vx + uy * vy) <= 1e-6 * scale


def _right_angle_vertices(output: dict) -> set[str]:
    return {m.get("vertex", "") for m in output.get("marks", []) if m.get("kind") == "right_angle"}


def _conic_shaped(expr: str) -> bool:
    """An equation in x and y that is not y = f(x): read as a conic, never as a function curve."""
    left, _, right = str(expr).partition("=")
    return "y" in str(expr) and left.strip() != "y" and right.strip() != "y"
