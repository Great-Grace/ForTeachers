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
from latex_input import latex_to_open
from open_math import MathSyntaxError, parse_statement
from scene_geometry import equation_texts, solved_for_y

X = sp.Symbol("x")
# A figure the explanation draws from points and lines, not from functions: the illustrate call places it.
FIGURE_WORDS = ("삼각형", "사각형", "다각형", "반지름", "지름", "원의", "원이", "원과", "원을", "원 위", "선분", "수선",
                "중점", "평행", "벡터", "\\overline", "\\triangle", "\\angle", "\\vec")
AREA_WORDS = ("넓이", "둘러싸인")
ANGLE_WORDS = ("각의 크기", "예각", "이루는 각", "사잇각")
# A caption names what the drawing shows: a figure of two lines and their angle was captioned 함수의 그래프 (2022
# CSAT review, 기하 25). _caption picks by content.
CAPTIONS = {"area": "둘러싸인 부분의 넓이", "meet": "두 그래프가 만나는 점", "one": "함수의 그래프",
            "line_meet": "곡선과 직선이 만나는 점", "angle": "두 직선이 이루는 각", "piecewise": "구간마다 식이 다른 함수의 그래프",
            "lines": {1: "직선", 2: "두 직선", 3: "세 직선"},
            "degree": {2: "이차함수의 그래프", 3: "삼차함수의 그래프", 4: "사차함수의 그래프"}}
MAX_CURVES, MAX_POINTS = 3, 6
LETTERS = "ABCDEFGHJKLMN"


def _clauses(text: str):
    """The equations of one text, split the way known_functions splits facts and step math. A fact written in LaTeX
    (\\frac{x-2}{3}=y-1) is read through latex_to_open: of two lines stated that way, only the one written in the
    grammar was drawn (2022 CSAT review, 기하 25)."""
    for part in equation_texts(text):
        try:
            clause = parse_statement(part).clauses[0]
        except (MathSyntaxError, IndexError):
            opened = latex_to_open(part) if "\\" in part else None
            try:
                clause = parse_statement(opened).clauses[0] if opened else None
            except (MathSyntaxError, IndexError):
                clause = None
            if clause is None:
                continue
        if clause.ops == ("=",):
            yield solved_for_y(*clause.operands)


def _variable(left):
    """The variable of a function named on the left: x for y and f(x), t for v(t) (a velocity graph is drawn with
    t along the horizontal axis); None when the left is not a function's name."""
    if getattr(left, "is_Symbol", False):
        return X if left.name == "y" else None
    if isinstance(left, sp.core.function.AppliedUndef) and len(left.args) == 1 and left.args[0].is_Symbol \
            and left.args[0].name not in ("y", "n"):
        return left.args[0]
    return None


def _is_y(left) -> bool:
    return _variable(left) is not None


def found_letters(texts: list[str]) -> dict:
    """The letters the texts give one number each (a=-3), for filling in a stated function."""
    return _letters(texts)


def _letters(texts: list[str]) -> dict:
    """The letters the facts and the solution give one number each (a=-3); a letter given two is left alone."""
    values: dict = {}
    for text in texts:
        for left, right in _clauses(text):
            if getattr(left, "is_Symbol", False) and left.name not in ("x", "y") and getattr(right, "is_number", False):
                values.setdefault(left, set()).add(right)
    return {letter: next(iter(found)) for letter, found in values.items() if len(found) == 1}


# A function of another variable, as the grammar cannot read it: v(t)=t^2-4t reads as v*t (a velocity graph)
NAMED_OTHER = re.compile(r"^\s*([a-zA-Z])\s*\(\s*([a-wz])\s*\)\s*=(.+)$")


def _in_x(text: str) -> tuple[str, list[str]]:
    """A function of t written as one of x, with the axes' names (t and v); the text as it is otherwise."""
    found = NAMED_OTHER.match(text or "")
    if not found or found.group(2) == "x":
        return text, []
    function, variable, right = found.groups()
    return "y=" + re.sub(rf"(?<![A-Za-z]){variable}(?![A-Za-z])", "x", right), [variable, function]


def stated_curves(facts: list[str], step_math: list[str], sentences: list[str] | None = None) -> list | None:
    """The functions to draw: y=... and f(x)=... from the facts, and the lines y=... the solution finds (a tangent),
    each in x alone once the found letters are filled in. None when one cannot be drawn that way. `sentences` are
    formulas the problem's own text writes: a line stated only there is drawn too, and one that cannot be drawn
    (y=f(x)) is passed over. A function of t (v(t)) is drawn with t along the horizontal axis."""
    letters = _letters(facts + step_math)
    curves: list = []

    def add(right, variable=X) -> bool:
        expr = sp.sympify(right).subs(letters)
        if variable != X:
            expr = expr.subs(variable, X)
        if expr.free_symbols - {X} or expr.has(sp.zoo, sp.nan) or expr.atoms(sp.core.function.AppliedUndef):
            return False
        if not any(sp.simplify(expr - known) == 0 for known in curves):
            curves.append(expr)
        return True

    for text in facts:
        for left, right in _clauses(_in_x(text)[0]):
            if _is_y(left) and not add(right, _variable(left)):
                return None
    for text in sentences or []:
        for left, right in _clauses(_in_x(text)[0]):
            if _is_y(left):
                add(right, _variable(left))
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
    return re.sub(r"\bE\b", "e", re.sub(r"\blog\(", "ln(", printed)).replace("Abs(", "abs(")


def _label(curve, names: list[str] | None = None) -> str:
    """The curve's printed name: y= its function, without the grammar's * and spaces; v=t^2-4t on a graph against t."""
    if names:
        curve, left = curve.subs(X, sp.Symbol(names[0])), names[1]
    else:
        left = "y"
    return f"{left}=" + function_text(curve).replace("*", "").replace(" ", "")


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


def _kind(curve) -> str:
    """What one curve is, in the words of a caption: 삼차함수의 그래프, 지수함수의 그래프."""
    if curve.is_polynomial(X):
        return CAPTIONS["degree"].get(sp.degree(curve, X), CAPTIONS["one"])
    if curve.has(sp.log):
        return "로그함수의 그래프"
    if curve.has(sp.sin, sp.cos, sp.tan):
        return "삼각함수의 그래프"
    if any(isinstance(power, sp.Pow) and power.exp.has(X) for power in curve.atoms(sp.Pow)) or curve.has(sp.exp):
        return "지수함수의 그래프"
    return CAPTIONS["one"]


def _is_line(curve) -> bool:
    return curve.is_polynomial(X) and sp.degree(curve, X) <= 1


def _caption(curves: list, regions: list, problem_text: str) -> str:
    """The caption by what the drawing shows: an area, the angle of two lines, lines, a curve and a line, or the
    kind of the one curve."""
    if regions:
        return CAPTIONS["area"]
    lines = [curve for curve in curves if _is_line(curve)]
    if len(lines) == len(curves):
        if len(lines) == 2 and any(word in problem_text for word in ANGLE_WORDS):
            return CAPTIONS["angle"]
        return CAPTIONS["lines"].get(len(lines), CAPTIONS["one"])
    if len(curves) >= 2:
        return CAPTIONS["line_meet"] if lines else CAPTIONS["meet"]
    return _kind(curves[0])


def _angle_mark(curves: list, vertex: dict, span: float) -> tuple[list[dict], list[dict]]:
    """Two unnamed points, one on each line, with the acute angle between the lines marked at their meeting point."""
    (m1, m2) = (sp.Poly(curve, X).coeff_monomial(X) for curve in curves)
    x0 = sp.nsimplify(vertex["x"])
    step = sp.nsimplify(max(1, round(span / 4)))
    # the second line's direction turned to make an acute angle with the first's (1, m1)
    second = step if 1 + m1 * m2 >= 0 else -step
    ends = []
    for k, (curve, dx) in enumerate(((curves[0], step), (curves[1], second)), start=1):
        x = x0 + dx
        ends.append({"name": f"U{k}", "x": function_text(x), "y": function_text(curve.subs(X, x)), "aux": False,
                     "show_coordinates": False, "named": False, "hidden": True})
    mark = {"kind": "angle", "vertex": vertex["name"], "from": "U1", "to": "U2", "value": ""}
    return ends, [mark]


def _piecewise_scene(function, problem_text: str) -> dict | None:
    """A piecewise function drawn row by row, with a closed dot where it takes its value at a row's end and an open
    dot at a one-sided limit it does not take (scene_piecewise)."""
    from scene_piecewise import X as PX
    ends = function.ends()
    low, high = (min(ends), max(ends)) if ends else (-2.0, 2.0)
    margin = max(1.5, (high - low) * 0.35)
    start, end = math.floor(low - margin), math.ceil(high + margin)
    curves = []
    for piece in function.pieces:
        if piece.point():
            continue
        a, b = max(piece.lo, start), min(piece.hi, end)
        expr = piece.expr.subs(PX, X)
        if a >= b or _defined(expr, (a + b) / 2) is None:
            continue
        curves.append({"expr": function_text(expr), "from": function_text(sp.nsimplify(a)),
                       "to": function_text(sp.nsimplify(b)), "label": "", "aux": False})
    if not curves or len(curves) > MAX_CURVES:
        return None
    points: list[dict] = []

    def dot(x, y, hollow: bool) -> None:
        if any(abs(float(sp.sympify(p["x"])) - float(x)) < 1e-9 and abs(float(sp.sympify(p["y"])) - y) < 1e-9
               for p in points):
            return
        points.append({"name": f"P{len(points) + 1}", "x": function_text(sp.nsimplify(x)),
                       "y": function_text(sp.nsimplify(y)), "aux": False, "show_coordinates": False,
                       "named": False, "open": hollow})

    for at in ends:
        if not start <= at <= end:
            continue
        value = function.value(at)
        if value is not None:
            dot(at, value, False)
        for side in (-1, 1):
            limit = function.limit(at, side)
            if limit is not None and (value is None or abs(limit - value) > 1e-9):
                dot(at, limit, True)
    if len(points) > MAX_POINTS * 2:
        return None
    return {"draw": True, "caption": CAPTIONS["piecewise"], "axes": True, "stages": [], "points": points,
            "segments": [], "polygons": [], "circles": [], "curves": curves, "regions": [], "marks": [], "aux": [],
            "on_curves": []}


def _sentences(problem_text: str) -> list[str]:
    from scene_stated import formulas_in
    try:
        return formulas_in(problem_text)
    except (TypeError, ValueError, AttributeError):
        return []


MOTION_CAPTIONS = (("속도", "시각에 따른 속도의 그래프"), ("가속도", "시각에 따른 가속도의 그래프"),
                   ("위치", "시각에 따른 위치의 그래프"))


def _motion_caption(problem_text: str) -> str:
    """The caption of a graph against time by what it shows: a v(t) graph captioned 이차함수의 그래프 hid that it is a
    velocity (2022 CSAT review, render sheet). 가속도 is checked before 속도, which it contains."""
    for word, caption in sorted(MOTION_CAPTIONS, key=lambda pair: -len(pair[0])):
        if word in problem_text:
            return caption
    return ""


def _axis_names(facts: list[str], problem_text: str) -> list[str]:
    """t and its function's letter for a function of t (v(t): t and v); [] for x and y."""
    for text in [*facts, *_sentences(problem_text)]:
        names = _in_x(text)[1]
        if names:
            return names
    return []


def graph_scene(facts: list[str], step_math: list[str], problem_text: str, *, has_image: bool = False,
                piecewise: list | None = None) -> dict | None:
    """The drawing of a problem about stated functions, in the illustrate stage's own (decoded) scene form, or None
    when the problem is about a figure, states no function the code can draw, or a conic. A piecewise function the
    problem states (`piecewise`, read by scene_piecewise with its letters filled in) is drawn with its dots."""
    if has_image or any(word in problem_text for word in FIGURE_WORDS):
        return None
    drawable = [function for function in piecewise or [] if function.drawable()]
    if len(drawable) == 1:
        return _piecewise_scene(drawable[0], problem_text)
    curves = stated_curves(facts, step_math, _sentences(problem_text))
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

    # the points: where the curves meet (or where the one curve meets the x-axis for its area), named in x order;
    # check_scene takes the letters off again unless a step or the problem uses them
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
    if len(curves) == 1 and not area:
        # one curve is read where it crosses the axis: a velocity changes its sign there (t=0 and t=4)
        xs += [float(root) for root in _real_roots(curves[0])]
    low, high = min(xs), max(xs)
    margin = max(1.0 if len(xs) > 1 else 2.0, (high - low) * 0.35)
    start, end = math.floor(low - margin), math.ceil(high + margin)
    drawn = []
    names = _axis_names(facts, problem_text)
    for curve in curves:
        # a logarithm or a root is drawn where it is defined: from just inside its domain
        left = start
        while left < end and _defined(curve, left + 1e-9) is None:
            left += 0.5
        if left >= end:
            return None
        drawn.append({"expr": function_text(curve), "from": function_text(sp.nsimplify(left)),
                      "to": function_text(sp.Integer(end)),
                      "label": _label(curve, names), "aux": False})
    caption = _caption(curves, regions, problem_text)
    if names and len(curves) == 1 and not regions:
        caption = _motion_caption(problem_text) or caption
    marks: list[dict] = []
    if caption == CAPTIONS["angle"] and len(points) == 1:
        ends, marks = _angle_mark(curves, points[0], end - start)
        points += ends
    scene = {"draw": True, "caption": caption, "axes": True, "stages": [], "points": points, "segments": [],
             "polygons": [], "circles": [], "curves": drawn, "regions": regions, "marks": marks, "aux": [],
             "on_curves": on_curves}
    return {**scene, "axis_names": names} if names else scene
