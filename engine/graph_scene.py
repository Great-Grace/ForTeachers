"""A function-graph drawing put together without a model (FIGURE_STRATEGY step 2).

More than half of the explanation drawings are graphs of functions the problem states, and the illustrate call
that writes them is the costliest stage with the most repairs: the model re-types a stated function, or computes a
point's coordinates, and gets them wrong (FIGURE_STRATEGY.md section 1). Here the curves are the problem's own
functions (with the letters the solution found filled in), the points are their exact intersections, and an area the
problem asks for is shaded between them. The scene goes through the same check_scene as a model's, so it is drawn
only when it holds; when no such graph can be put together the illustrate call writes the drawing as before.

Left to the model: anything with a figure (triangles, circles, vectors, a problem image), conics (they have their
own exact placement in scene_repair), a curve given only as a picture, and more than three curves.
"""

from __future__ import annotations

import math
import re
from itertools import pairwise

import sympy as sp
from open_math import MathSyntaxError, parse_statement
from scene_geometry import solved_for_y

X = sp.Symbol("x")
# A figure the explanation draws from points and lines, not from functions: the illustrate call places it.
FIGURE_WORDS = ("삼각형", "사각형", "다각형", "반지름", "지름", "원의", "원이", "원과", "원을", "원 위", "선분", "수선",
                "중점", "평행", "벡터", "\\overline", "\\triangle", "\\angle", "\\vec")
AREA_WORDS = ("넓이", "둘러싸인")
CAPTIONS = {"area": "둘러싸인 부분의 넓이", "meet": "두 그래프가 만나는 점", "one": "함수의 그래프"}
MAX_CURVES, MAX_POINTS = 3, 6
LETTERS = "ABCDEFGHJKLMN"


def _clauses(text: str):
    """The equations of one text, split the way known_functions splits facts and step math."""
    for part in re.split(r"[,;]| and ", text or ""):
        if "=" not in part:
            continue
        try:
            clause = parse_statement(part.strip()).clauses[0]
        except (MathSyntaxError, IndexError):
            continue
        if clause.ops == ("=",):
            yield solved_for_y(*clause.operands)


def _is_y(left) -> bool:
    if getattr(left, "is_Symbol", False):
        return left.name == "y"
    return isinstance(left, sp.core.function.AppliedUndef) and [getattr(a, "name", None) for a in left.args] == ["x"]


def _letters(texts: list[str]) -> dict:
    """The letters the facts and the solution give one number each (a=-3); a letter given two is left alone."""
    values: dict = {}
    for text in texts:
        for left, right in _clauses(text):
            if getattr(left, "is_Symbol", False) and left.name not in ("x", "y") and getattr(right, "is_number", False):
                values.setdefault(left, set()).add(right)
    return {letter: next(iter(found)) for letter, found in values.items() if len(found) == 1}


def stated_curves(facts: list[str], step_math: list[str]) -> list | None:
    """The functions to draw: y=... and f(x)=... from the facts, and the lines y=... the solution finds (a tangent),
    each in x alone once the found letters are filled in. None when one cannot be drawn that way."""
    letters = _letters(facts + step_math)
    curves: list = []

    def add(right) -> bool:
        expr = sp.sympify(right).subs(letters)
        if expr.free_symbols - {X} or expr.has(sp.zoo, sp.nan) or expr.atoms(sp.core.function.AppliedUndef):
            return False
        if not any(sp.simplify(expr - known) == 0 for known in curves):
            curves.append(expr)
        return True

    for text in facts:
        for left, right in _clauses(text):
            if _is_y(left) and not add(right):
                return None
    if not curves:
        return None
    for text in step_math:
        for left, right in _clauses(text):
            # only a line the solution finds (y = m x + c); a step's y=... is otherwise the same curve rewritten
            if getattr(left, "is_Symbol", False) and left.name == "y":
                expr = sp.sympify(right).subs(letters)
                if expr.free_symbols <= {X} and expr.is_polynomial(X) and sp.degree(expr, X) <= 1:
                    add(expr)
    return curves if len(curves) <= MAX_CURVES else None


def _real_roots(expr) -> list:
    """Exact real roots of an expression in x, six at most; [] when they cannot be found exactly."""
    try:
        found = sp.solve(sp.Eq(expr, 0), X)
    except (NotImplementedError, TypeError, ValueError):
        return []
    roots = []
    for root in found:
        try:
            value = complex(root.evalf())
        except (TypeError, ValueError):
            continue
        if abs(value.imag) < 1e-9 and math.isfinite(value.real) and abs(value.real) < 1e3:
            roots.append(sp.nsimplify(root) if root.is_number else root)
    return sorted(set(roots), key=lambda r: float(r))[:6]


def function_text(value) -> str:
    """A value or a function of x in the open grammar: ^ for powers, ln for the natural logarithm and e for Euler's
    number. A polynomial is written expanded, the way a problem writes it (x^2 - 2*x, not x*(x - 2))."""
    value = sp.expand(value) if value.is_polynomial(X) else sp.radsimp(sp.simplify(value))
    printed = str(value).replace("**", "^")
    return re.sub(r"\bE\b", "e", re.sub(r"\blog\(", "ln(", printed))


def _label(curve) -> str:
    """The curve's printed name: y= its function, without the grammar's * and spaces."""
    return "y=" + function_text(curve).replace("*", "").replace(" ", "")


def _vertical_bounds(facts: list[str]) -> list:
    """The lines x = a the problem states (an area from x=1 to x=3)."""
    bounds = []
    for text in facts:
        for left, right in _clauses(text):
            if getattr(left, "is_Symbol", False) and left.name == "x" and getattr(right, "is_number", False):
                bounds.append(sp.nsimplify(right))
    return bounds


def _defined(expr, at: float) -> float | None:
    try:
        value = complex(expr.subs(X, at).evalf())
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return value.real if abs(value.imag) < 1e-9 and math.isfinite(value.real) else None


def _regions(curves: list, bounds: list) -> list[dict]:
    """Shaded pieces between consecutive bounds, the higher function on top in each piece."""
    pairs = [(curves[0], curves[1])] if len(curves) == 2 else [(curves[0], sp.Integer(0))]
    regions = []
    first, second = pairs[0]
    for low, high in pairwise(bounds):
        middle = (float(low) + float(high)) / 2
        a, b = _defined(first, middle), _defined(second, middle)
        if a is None or b is None or abs(a - b) < 1e-9:
            return []
        upper, lower = (first, second) if a > b else (second, first)
        regions.append({"upper": function_text(upper), "lower": function_text(lower), "from": function_text(low),
                        "to": function_text(high)})
    return regions


def graph_scene(facts: list[str], step_math: list[str], problem_text: str, *, has_image: bool = False) -> dict | None:
    """The drawing of a problem about stated functions, in the illustrate stage's own (decoded) scene form, or None
    when the problem is about a figure, states no function the code can draw, or a conic."""
    if has_image or any(word in problem_text for word in FIGURE_WORDS):
        return None
    curves = stated_curves(facts, step_math)
    if not curves:
        return None
    if any(curve.has(sp.Symbol("y")) for curve in curves):
        return None
    area = any(word in problem_text for word in AREA_WORDS)
    meets: list = []
    if len(curves) >= 2:
        for i in range(len(curves)):
            for j in range(i + 1, len(curves)):
                meets += [(x, i, j) for x in _real_roots(curves[i] - curves[j])]
    elif area:
        meets = [(x, 0, None) for x in _real_roots(curves[0])]
    bounds = sorted({x for x, _, _ in meets} | set(_vertical_bounds(facts)), key=float)
    regions = _regions(curves, bounds) if area and len(curves) <= 2 and len(bounds) >= 2 else []
    if area and not regions:
        return None  # an area problem without its shaded area is a worse drawing than the model's

    # the points: where the curves meet (or where the one curve meets the x-axis for its area), named in x order
    points, on_curves = [], []
    for x, i, j in sorted(meets, key=lambda m: float(m[0]))[:MAX_POINTS]:
        y = sp.simplify(curves[i].subs(X, x))
        if _defined(curves[i], float(x)) is None:
            continue
        name = LETTERS[len(points)]
        points.append({"name": name, "x": function_text(x), "y": function_text(y), "aux": False,
                       "show_coordinates": True})
        on_curves.append({"point": name, "curve": i})
        if j is not None:
            on_curves.append({"point": name, "curve": j})

    xs = [float(b) for b in bounds] or [0.0]
    low, high = min(xs), max(xs)
    margin = max(1.0, (high - low) * 0.35)
    start, end = math.floor(low - margin), math.ceil(high + margin)
    drawn = []
    for curve in curves:
        # a logarithm or a root is drawn where it is defined: from just inside its domain
        left = start
        while left < end and _defined(curve, left + 1e-9) is None:
            left += 0.5
        if left >= end:
            return None
        drawn.append({"expr": function_text(curve), "from": function_text(sp.nsimplify(left)),
                      "to": function_text(sp.Integer(end)),
                      "label": _label(curve), "aux": False})
    caption = CAPTIONS["area"] if regions else CAPTIONS["meet"] if len(curves) >= 2 else CAPTIONS["one"]
    return {"draw": True, "caption": caption, "axes": True, "stages": [], "points": points, "segments": [],
            "polygons": [], "circles": [], "curves": drawn, "regions": regions, "marks": [], "aux": [],
            "on_curves": on_curves}
