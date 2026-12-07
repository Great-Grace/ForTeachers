"""The curves of a scene as points to draw: a function of x sampled into finite runs, a conic in its textbook form as
its oval or branches, and the conic's guide lines (asymptotes, directrix) clipped to the view.

Numbers only, in scene coordinates; server/scene_drawing.py puts them on the page.
"""

from __future__ import annotations

import math

from server.drawing_base import DiagramError
from server.drawing_base import number as _number
from server.scene_spec import SceneConic

Spot = tuple[float, float]


def _function(text: str):
    import sympy as sp
    from open_math import MathSyntaxError, parse_statement

    try:
        expr = parse_statement(text).clauses[0].operands[-1]
    except (MathSyntaxError, IndexError) as error:
        raise DiagramError(f"Not a formula: {text}") from error
    symbol = sp.Symbol("x")
    if expr.free_symbols - {symbol}:
        raise DiagramError("A curve is a function of x alone")
    # A function the problem names but never writes out (f(x) in "x(x^2-2)f(x)") has no values to draw: lambdify
    # would only fail when the curve is first evaluated, as a NameError no check turns into a rejection.
    unknown = sorted({str(call.func) for call in expr.atoms(sp.core.function.AppliedUndef)})
    if unknown:
        raise DiagramError(f"A curve uses {', '.join(unknown)}, which has no formula to draw: {text}")
    return sp.lambdify(symbol, expr, modules=["math"])


def _samples(function, start: float, end: float, count: int = 160) -> list[list[tuple[float, float]]]:
    runs, current = [], []
    for i in range(count + 1):
        x = start + (end - start) * i / count
        try:
            y = complex(function(x))
            ok = abs(y.imag) < 1e-9 and math.isfinite(y.real)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            ok = False
        if ok:
            current.append((x, y.real))
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    return runs


def _ellipse_run(conic: SceneConic, h: float, k: float) -> list[Spot]:
    a, b = _number(conic.a), _number(conic.b)
    if a <= 0 or b <= 0:
        raise DiagramError("An ellipse needs positive a and b")
    return [(h + a * math.cos(t * math.pi / 60), k + b * math.sin(t * math.pi / 60)) for t in range(121)]


def _parabola_run(conic: SceneConic, across: list[float], flip) -> list[Spot]:
    p = _number(conic.p)
    if p == 0:
        raise DiagramError("A parabola needs p other than 0")
    # past the farthest point and the focal chord's ends (±2p); 4p zoomed a p = 8 figure out until its points
    # crowded together (2027 수능 기하 29)
    reach = _number(conic.reach) if conic.reach else max([abs(v) for v in across] + [2 * abs(p)]) * 1.15
    return [flip(s * s / (4 * p), s) for s in (reach * (i / 60 - 1) for i in range(121))]


def _hyperbola_runs(conic: SceneConic, along: list[float], flip) -> list[list[Spot]]:
    a, b = _number(conic.a), _number(conic.b)
    if a <= 0 or b <= 0:
        raise DiagramError("A hyperbola needs positive a and b")
    reach = _number(conic.reach) if conic.reach else max([abs(v) for v in along] + [2.5 * a]) * 1.15
    if reach <= a:
        raise DiagramError("A hyperbola's reach must pass its vertex")
    top = math.acosh(reach / a)
    branch = lambda sign: [flip(sign * a * math.cosh(u), b * math.sinh(u))
                           for u in (top * (i / 40 - 1) for i in range(81))]
    return [branch(1), branch(-1)]


def conic_runs(conic: SceneConic, points: list[Spot]) -> list[list[Spot]]:
    """The conic as drawn runs of points: one closed oval, one open parabola, or the two branches of a hyperbola."""
    h, k = _number(conic.h), _number(conic.k)
    upright = conic.axis == "y"
    flip = (lambda u, v: (h + v, k + u)) if upright else (lambda u, v: (h + u, k + v))
    if conic.kind == "ellipse":
        return [_ellipse_run(conic, h, k)]
    if conic.kind == "parabola":
        return [_parabola_run(conic, [(x - h) if upright else (y - k) for x, y in points], flip)]
    return _hyperbola_runs(conic, [(y - k) if upright else (x - h) for x, y in points], flip)


def conic_lines(conic: SceneConic) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Asymptotes and directrix as a point and a direction each, drawn across the view later."""
    h, k = _number(conic.h), _number(conic.k)
    lines = []
    if conic.kind == "hyperbola" and conic.asymptotes:
        a, b = _number(conic.a), _number(conic.b)
        slope = (a / b) if conic.axis == "y" else (b / a)
        lines += [((h, k), (1.0, slope)), ((h, k), (1.0, -slope))]
    if conic.kind == "parabola" and conic.directrix:
        p = _number(conic.p)
        lines.append(((h, k - p), (1.0, 0.0)) if conic.axis == "y" else ((h - p, k), (0.0, 1.0)))
    return lines


def _clip_line(origin: tuple[float, float], direction: tuple[float, float],
               box: tuple[float, float, float, float]) -> list[tuple[float, float]] | None:
    """The part of an infinite line inside the box (x0, x1, y0, y1), or None."""
    x0, x1, y0, y1 = box
    (ox, oy), (dx, dy) = origin, direction
    low, high = -math.inf, math.inf
    for o, d, lo, hi in ((ox, dx, x0, x1), (oy, dy, y0, y1)):
        if abs(d) < 1e-12:
            if not lo <= o <= hi:
                return None
            continue
        t1, t2 = (lo - o) / d, (hi - o) / d
        low, high = max(low, min(t1, t2)), min(high, max(t1, t2))
    if low >= high:
        return None
    return [(ox + dx * low, oy + dy * low), (ox + dx * high, oy + dy * high)]
