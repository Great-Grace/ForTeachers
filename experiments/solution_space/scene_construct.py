"""Points written as constructions instead of coordinates (FIGURE_STRATEGY step 3).

About a third of the illustrate stage's rejections are coordinates that miss a condition the problem states: a
confirmed length, a foot that is not perpendicular, a point not quite on its curve (QA rounds 2026-11-15..21). Here the
model may write a point's x as the way a teacher constructs it, with y "", and its exact coordinates are computed
before the scene is checked, so the condition holds by construction:

    midpoint(A, B)            the midpoint of AB
    divide(A, B, m, n)        the point dividing AB internally in the ratio m:n
    foot(P, A, B)             the foot of the perpendicular from P to line AB
    meet(A, B, C, D)          where lines AB and CD meet
    polar(A, r, t)            r from A in direction t degrees (counter-clockwise from the positive x-axis)
    rotate(P, C, t)           P turned t degrees about C
    reflect(P, A, B)          P mirrored in line AB
    circle_line(O, r, A, B, k) the k-th (1 or 2, by x then y) point where line AB meets the circle centred O, radius r
    on(k, a)                  the point of curve k (index into curves) at x = a; on(k, a, -1) the lower one on a conic
    focus(k, i), vertex(k, i) the i-th (1 or 2) focus or vertex of the conic curve k
    centre(k)                 the centre of the conic curve k
    directrix_foot(k, P)      the foot of P on the directrix of the parabola curve k

A point may use points listed after it; a cycle, an unknown point, a curve that is not there or a construction that
has no point (parallel lines) is reported, and the point is left as written so salvage can drop it.
"""

from __future__ import annotations

import re

import sympy as sp
from conics import ConicError, read_conic
from scene_geometry import _function

CALL = re.compile(r"^\s*([a-z_]+)\s*\((.*)\)\s*$")
WORDS = {"midpoint": 2, "divide": 4, "foot": 3, "meet": 4, "polar": 3, "rotate": 3, "reflect": 3,
         "circle_line": 5, "on": (2, 3), "focus": (1, 2), "vertex": (1, 2), "centre": 1, "center": 1,
         "directrix_foot": 2}


class ConstructionError(ValueError):
    pass


def _number(text: str) -> sp.Expr:
    try:
        value = sp.nsimplify(sp.sympify(text.strip().replace("^", "**"), locals={"pi": sp.pi, "sqrt": sp.sqrt,
                                                                                  "e": sp.E}))
    except (sp.SympifyError, TypeError, SyntaxError) as error:
        raise ConstructionError(f"not a number: {text.strip()!r}") from error
    if value.free_symbols or not value.is_real:
        raise ConstructionError(f"not a number: {text.strip()!r}")
    return value


def _exact(value) -> str:
    return re.sub(r"\bE\b", "e", str(sp.radsimp(sp.simplify(value))).replace("**", "^"))


def construction(text) -> tuple[str, list[str]] | None:
    """The construction word and its arguments when a coordinate is written as one, else None."""
    found = CALL.match(text) if isinstance(text, str) else None
    if not found or found.group(1) not in WORDS:
        return None
    args = [part.strip() for part in found.group(2).split(",")] if found.group(2).strip() else []
    return found.group(1), args


def _line(a, b) -> sp.Line:
    if a == b:
        raise ConstructionError("a line needs two different points")
    return sp.Line(sp.Point(*a), sp.Point(*b))


def _curve(output: dict, index: str):
    """Curve `index` of the scene: ("conic", Conic) or ("function", expr in x)."""
    curves = output.get("curves") or []
    try:
        expr = curves[int(index)]["expr"]
    except (ValueError, IndexError, KeyError, TypeError) as error:
        raise ConstructionError(f"there is no curve {index}") from error
    conic = read_conic(expr)
    if conic is not None:
        return "conic", conic
    try:
        return "function", _function(str(expr))[0]
    except ValueError as error:
        raise ConstructionError(f"curve {index} is neither a function of x nor a conic") from error


def _conic(output: dict, index: str):
    kind, conic = _curve(output, index)
    if kind != "conic":
        raise ConstructionError(f"curve {index} is not a parabola, ellipse or hyperbola")
    return conic


def _which(text: str) -> int:
    value = _number(text)
    if value not in (1, 2):
        raise ConstructionError(f"choose 1 or 2, not {text}")
    return int(value)


def _build(word: str, args: list[str], get, output: dict) -> tuple[sp.Expr, sp.Expr]:
    expected = WORDS[word]
    if len(args) not in (expected if isinstance(expected, tuple) else (expected,)):
        raise ConstructionError(f"{word} takes {expected} arguments, got {len(args)}")
    if word == "midpoint":
        (ax, ay), (bx, by) = get(args[0]), get(args[1])
        return (ax + bx) / 2, (ay + by) / 2
    if word == "divide":
        (ax, ay), (bx, by) = get(args[0]), get(args[1])
        m, n = _number(args[2]), _number(args[3])
        if m <= 0 or n <= 0:
            raise ConstructionError("an internal division needs a positive ratio")
        return (n * ax + m * bx) / (m + n), (n * ay + m * by) / (m + n)
    if word == "foot":
        foot = _line(get(args[1]), get(args[2])).projection(sp.Point(*get(args[0])))
        return foot.x, foot.y
    if word == "meet":
        hits = _line(get(args[0]), get(args[1])).intersection(_line(get(args[2]), get(args[3])))
        if len(hits) != 1 or not isinstance(hits[0], sp.Point):
            raise ConstructionError(f"lines {args[0]}{args[1]} and {args[2]}{args[3]} do not meet in one point")
        return hits[0].x, hits[0].y
    if word == "polar":
        (ox, oy), r, t = get(args[0]), _number(args[1]), _number(args[2]) * sp.pi / 180
        return ox + r * sp.cos(t), oy + r * sp.sin(t)
    if word == "rotate":
        (px, py), (cx, cy), t = get(args[0]), get(args[1]), _number(args[2]) * sp.pi / 180
        return (cx + (px - cx) * sp.cos(t) - (py - cy) * sp.sin(t),
                cy + (px - cx) * sp.sin(t) + (py - cy) * sp.cos(t))
    if word == "reflect":
        p = sp.Point(*get(args[0]))
        foot = _line(get(args[1]), get(args[2])).projection(p)
        return 2 * foot.x - p.x, 2 * foot.y - p.y
    if word == "circle_line":
        r = _number(args[1])
        if r <= 0:
            raise ConstructionError("a circle needs a positive radius")
        hits = sp.Circle(sp.Point(*get(args[0])), r).intersection(_line(get(args[2]), get(args[3])))
        hits = sorted(hits, key=lambda p: (float(p.x), float(p.y)))
        k = _which(args[4])
        if k > len(hits):
            raise ConstructionError(f"line {args[2]}{args[3]} meets the circle about {args[0]} in {len(hits)} "
                                    f"points, not {k}")
        return hits[k - 1].x, hits[k - 1].y
    if word == "on":
        kind, curve = _curve(output, args[0])
        a = _number(args[1])
        if kind == "function":
            y = sp.simplify(curve.subs(sp.Symbol("x"), a))
            if not y.is_real:
                raise ConstructionError(f"curve {args[0]} is not defined at x = {args[1]}")
            return a, y
        sign = int(_number(args[2])) if len(args) == 3 else 1
        try:
            return curve.on("x", a, sign=sign)
        except ConicError as error:
            raise ConstructionError(str(error)) from error
    if word in ("focus", "vertex"):
        conic = _conic(output, args[0])
        index = _which(args[1]) if len(args) == 2 else 1
        return conic.focus(index) if word == "focus" else conic.vertex(index)
    if word in ("centre", "center"):
        conic = _conic(output, args[0])
        return conic.h, conic.k
    # directrix_foot
    try:
        return _conic(output, args[0]).foot_on_directrix(get(args[1]))
    except ConicError as error:
        raise ConstructionError(str(error)) from error


def with_constructions(output) -> tuple[object, list[str]]:
    """The scene with every constructed point's x and y replaced by its exact coordinates, and what could not be
    built. Points written with coordinates are used as written."""
    if not isinstance(output, dict) or not isinstance(output.get("points"), list):
        return output, []
    points = output["points"]
    pending = {i: construction(p.get("x")) for i, p in enumerate(points) if isinstance(p, dict)}
    pending = {i: c for i, c in pending.items() if c is not None}
    if not pending:
        return output, []
    names = {p.get("name"): i for i, p in enumerate(points) if isinstance(p, dict)}
    built: dict[str, tuple[sp.Expr, sp.Expr]] = {}
    issues: list[str] = []

    class Waiting(Exception):
        pass

    def get(name: str) -> tuple[sp.Expr, sp.Expr]:
        if name in built:
            return built[name]
        if name not in names:
            raise ConstructionError(f"there is no point {name}")
        index = names[name]
        if index in pending:
            raise Waiting(name)
        point = points[index]
        try:
            value = (_number(str(point.get("x", ""))), _number(str(point.get("y", ""))))
        except ConstructionError as error:
            raise ConstructionError(f"point {name} has no coordinates") from error
        built[name] = value
        return value

    resolved: dict[int, tuple[sp.Expr, sp.Expr]] = {}
    while pending:
        progress = False
        for index, (word, args) in list(pending.items()):
            name = points[index].get("name")
            try:
                value = _build(word, args, get, output)
            except Waiting:
                continue
            except ConstructionError as error:
                issues.append(f"point {name}: {points[index].get('x')} cannot be built: {error}")
            else:
                resolved[index] = (sp.radsimp(sp.simplify(value[0])), sp.radsimp(sp.simplify(value[1])))
                built[name] = resolved[index]
            del pending[index]
            progress = True
        if not progress:
            for index in pending:
                issues.append(f"point {points[index].get('name')}: {points[index].get('x')} depends on itself "
                              f"through other constructed points")
            break
    new_points = [{**p, "x": _exact(resolved[i][0]), "y": _exact(resolved[i][1])} if i in resolved else p
                  for i, p in enumerate(points)]
    return {**output, "points": new_points}, issues
