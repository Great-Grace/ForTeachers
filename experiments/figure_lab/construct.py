"""Prototype (not wired into the product): a figure as a construction, not as coordinates.

The illustrate stage today asks the model for exact coordinates and then checks them; about a third of its rejections
are coordinates that miss a condition the problem states (a confirmed length, a point on a curve, a printed length or
angle; QA rounds 2026-11-15..21). Here the model would write the order a teacher constructs the figure in, and every
coordinate is computed exactly (sympy), so a length or angle the construction states holds by construction.

A construction is a list of steps; each defines one point from earlier ones:

    {"point": "A", "at": ["0", "0"]}                       a free point (the first ones fix the layout)
    {"point": "B", "polar": ["A", "5", "0"]}               distance and direction (degrees) from a point
    {"point": "C", "polar": ["A", "3", "60"]}
    {"point": "M", "midpoint": ["B", "C"]}
    {"point": "H", "foot": ["A", "B", "C"]}                 foot of the perpendicular from A to line BC
    {"point": "P", "meet": [["A", "M"], ["B", "H"]]}        intersection of two lines
    {"point": "Q", "on_circle": ["A", "3", ["B", "C"], 1]}  where line BC meets the circle (centre A, radius 3), k-th
    {"point": "R", "rotate": ["B", "A", "90"]}              B turned about A
    {"point": "S", "on_curve": ["x^2-2*x", "3"]}            the point of y = f(x) at x = 3

Names come from a closed list (the problem's and the steps' point names), so a point no step names cannot appear.
"""

from __future__ import annotations

import sympy as sp

X = sp.Symbol("x")


class ConstructionError(ValueError):
    pass


def _num(text) -> sp.Expr:
    try:
        value = sp.nsimplify(sp.sympify(str(text).replace("^", "**"), locals={"pi": sp.pi, "sqrt": sp.sqrt}))
    except (sp.SympifyError, TypeError) as error:
        raise ConstructionError(f"not a number: {text!r}") from error
    if value.free_symbols:
        raise ConstructionError(f"not a number: {text!r}")
    return value


def _angle(degrees) -> sp.Expr:
    return _num(degrees) * sp.pi / 180


def _line(points, a, b):
    return sp.Line(sp.Point(*points[a]), sp.Point(*points[b]))


def build(steps: list[dict], allowed: set[str] | None = None) -> dict[str, tuple[sp.Expr, sp.Expr]]:
    """Exact coordinates for every named point, in construction order."""
    points: dict[str, tuple[sp.Expr, sp.Expr]] = {}

    def get(name):
        if name not in points:
            raise ConstructionError(f"point {name} is used before it is constructed")
        return points[name]

    for step in steps:
        name = step.get("point")
        if not isinstance(name, str) or (allowed is not None and name not in allowed):
            raise ConstructionError(f"point {name!r} is not a name the problem or the steps use")
        if name in points:
            raise ConstructionError(f"point {name} is constructed twice")
        kind = next((k for k in step if k != "point"), None)
        args = step.get(kind)
        if kind == "at":
            value = (_num(args[0]), _num(args[1]))
        elif kind == "polar":
            (ox, oy), r, t = get(args[0]), _num(args[1]), _angle(args[2])
            value = (ox + r * sp.cos(t), oy + r * sp.sin(t))
        elif kind == "midpoint":
            (ax, ay), (bx, by) = get(args[0]), get(args[1])
            value = ((ax + bx) / 2, (ay + by) / 2)
        elif kind == "foot":
            get(args[0]); get(args[1]); get(args[2])
            foot = _line(points, args[1], args[2]).projection(sp.Point(*points[args[0]]))
            value = (foot.x, foot.y)
        elif kind == "meet":
            (a, b), (c, d) = args
            for n in (a, b, c, d):
                get(n)
            hits = _line(points, a, b).intersection(_line(points, c, d))
            if len(hits) != 1 or not isinstance(hits[0], sp.Point):
                raise ConstructionError(f"lines {a}{b} and {c}{d} do not meet in one point")
            value = (hits[0].x, hits[0].y)
        elif kind == "on_circle":
            centre, r, (a, b), k = args[0], _num(args[1]), args[2], int(args[3])
            circle = sp.Circle(sp.Point(*get(centre)), r)
            get(a); get(b)
            hits = sorted(circle.intersection(_line(points, a, b)), key=lambda p: (float(p.x), float(p.y)))
            if not 1 <= k <= len(hits):
                raise ConstructionError(f"line {a}{b} meets the circle about {centre} in {len(hits)} points, not {k}")
            value = (hits[k - 1].x, hits[k - 1].y)
        elif kind == "rotate":
            (px, py), (cx, cy), t = get(args[0]), get(args[1]), _angle(args[2])
            value = (cx + (px - cx) * sp.cos(t) - (py - cy) * sp.sin(t), cy + (px - cx) * sp.sin(t) + (py - cy) * sp.cos(t))
        elif kind == "on_curve":
            f, x0 = sp.sympify(str(args[0]).replace("^", "**"), locals={"x": X}), _num(args[1])
            value = (x0, sp.simplify(f.subs(X, x0)))
        else:
            raise ConstructionError(f"unknown construction {kind!r}")
        points[name] = (sp.radsimp(sp.simplify(value[0])), sp.radsimp(sp.simplify(value[1])))
    return points


def length(points, a, b) -> sp.Expr:
    (ax, ay), (bx, by) = points[a], points[b]
    return sp.radsimp(sp.sqrt(sp.simplify((ax - bx) ** 2 + (ay - by) ** 2)))


def angle(points, a, vertex, b) -> sp.Expr:
    """The angle a-vertex-b in degrees, exact where sympy can say it."""
    (ax, ay), (vx, vy), (bx, by) = points[a], points[vertex], points[b]
    u, v = sp.Matrix([ax - vx, ay - vy]), sp.Matrix([bx - vx, by - vy])
    return sp.nsimplify(sp.acos(sp.simplify(u.dot(v) / (u.norm() * v.norm()))) * 180 / sp.pi)


def to_scene_points(points) -> list[dict]:
    """The scene's own point records (scene.py stores coordinates as formula strings), so the existing checks and
    renderer take a built construction unchanged."""
    return [{"name": n, "x": str(x).replace("**", "^"), "y": str(y).replace("**", "^"), "aux": False,
             "showCoordinates": False, "stage": 0} for n, (x, y) in points.items()]
