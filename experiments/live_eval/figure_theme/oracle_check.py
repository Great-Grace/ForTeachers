"""Two independent sympy computations of every figure-theme oracle, and the case file's own answers.

Each case is computed twice along different routes: a formula route (law of sines/cosines, series sums) and a
construction route (coordinates, circle intersections, numeric partial sums). Both must agree with each other and
with `cases.json`, so a mistyped number or a copied answer cannot pass. Angles are in degrees (`unit: "deg"`).

Usage: python oracle_check.py [--cases cases.json]
Exit status 0 only when all 20 cases agree.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import sympy as sp

HERE = Path(__file__).parent
SQRT, PI, SIN, COS, TAN, ASIN, ACOS, RATIONAL, SIMPLIFY = (
    sp.sqrt, sp.pi, sp.sin, sp.cos, sp.tan, sp.asin, sp.acos, sp.Rational, sp.simplify)


def deg(angle):
    return sp.rad(angle)


def norm(vector):
    return SQRT(sum(v * v for v in vector))


def point_line_intersection(p, q, a, b):
    """Intersection of line pq and line ab as a sympy point (both in the plane)."""
    x, y = sp.symbols("x y", real=True)
    (px, py), (qx, qy), (ax, ay), (bx, by) = p, q, a, b
    sol = sp.solve([(x - px) * (qy - py) - (y - py) * (qx - px), (x - ax) * (by - ay) - (y - ay) * (bx - ax)], [x, y])
    return (sol[x], sol[y])


def circumcenter(p, q, r):
    ax, ay = p
    bx, by = q
    cx, cy = r
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax ** 2 + ay ** 2) * (by - cy) + (bx ** 2 + by ** 2) * (cy - ay) + (cx ** 2 + cy ** 2) * (ay - by)) / d
    uy = ((ax ** 2 + ay ** 2) * (cx - bx) + (bx ** 2 + by ** 2) * (ax - cx) + (cx ** 2 + cy ** 2) * (bx - ax)) / d
    return (SIMPLIFY(ux), SIMPLIFY(uy))


def circle_intersections(center, radius, other_center, other_radius):
    """Both intersection points of two circles, exactly."""
    (x1, y1), (x2, y2) = center, other_center
    x, y = sp.symbols("x y", real=True)
    sols = sp.solve([(x - x1) ** 2 + (y - y1) ** 2 - radius ** 2,
                     (x - x2) ** 2 + (y - y2) ** 2 - other_radius ** 2], [x, y], dict=True)
    return [(sol[x], sol[y]) for sol in sols]


def angle_between(u, v):
    """The (smaller) angle between two vectors in degrees."""
    dot = sum(a * b for a, b in zip(u, v))
    value = dot / (norm(u) * norm(v))
    return sp.deg(ACOS(sp.nsimplify(value))) if value.free_symbols == set() else sp.deg(ACOS(value))


def numeric_series(term, ratio, count=200):
    """A partial sum of a geometric series to `count` terms, as a float (independent of the closed form)."""
    return float(sum(float(term * ratio ** k) for k in range(count)))


# ----------------------------------------------------------------------------- trigonometry (ft-T)

def t01_formula():
    return RATIONAL(1, 2) * 5 * 7 * SIN(deg(60))


def t01_construction():
    b, c = (5, 0), (7 * COS(deg(60)), 7 * SIN(deg(60)))
    return abs(b[0] * c[1] - b[1] * c[0]) / 2


def t02_area_ratio():
    """Triangles ABD and ADC share AD, so their areas (half AB·AD·sin30 and half AC·AD·sin90) give BD:DC."""
    return (3 * SIN(deg(30))) / (4 * SIN(deg(90)))


def t02_construction():
    b = (3 * COS(deg(30)), 3 * SIN(deg(30)))
    c = (4 * COS(deg(-90)), 4 * SIN(deg(-90)))
    d = point_line_intersection(b, c, (0, 0), (1, 0))
    return SIMPLIFY(norm((d[0] - b[0], d[1] - b[1])) / norm((c[0] - d[0], c[1] - d[1])))


def t03_sine_rule():
    return 8 / (2 * SIN(deg(180 - 45 - 105)))


def t03_construction():
    a = (8 * COS(deg(105)), 8 * SIN(deg(105)))
    bc = 8 * SIN(deg(45)) / SIN(deg(30))
    c = (bc, 0)
    o = circumcenter(a, (0, 0), c)
    return SIMPLIFY(norm((a[0] - o[0], a[1] - o[1])))


def t04_cosine_rule():
    return SQRT(6 ** 2 + 10 ** 2 - 2 * 6 * 10 * COS(deg(120)))


def t04_construction():
    c = (10 * COS(deg(120)), 10 * SIN(deg(120)))
    return norm((c[0] - 6, c[1]))


def t05_cyclic_angles():
    ac2 = 2 ** 2 + 4 ** 2 - 2 * 2 * 4 * COS(deg(120))
    ad = sp.symbols("ad", positive=True)
    roots = sp.solve(sp.Eq(ac2, ad ** 2 + 4 ** 2 - 2 * ad * 4 * COS(deg(60))), ad)
    return max(roots)


def t05_construction():
    a = (2 * COS(deg(120)), 2 * SIN(deg(120)))
    b, c = (0, 0), (4, 0)
    o = circumcenter(a, b, c)
    radius = norm((a[0] - o[0], a[1] - o[1]))
    for d in circle_intersections(c, 4, o, radius):
        # the vertex that puts A, B, C, D in order round the circle: D on the opposite arc from B
        if SIMPLIFY(d[1]) > 0:
            return SIMPLIFY(norm((d[0] - a[0], d[1] - a[1])))
    raise AssertionError("no cyclic quadrilateral position")


def t06_sine_rule():
    bad = 180 - 30 - 30  # triangle ABD: angles 30 at B, 30 at D (D on the extension past C)
    return 6 * SIN(deg(bad)) / SIN(deg(30))


def t06_construction():
    """A from B and AB=6 (angle ABD=30); D is where the ray from A that makes 30 degrees with DA meets the base."""
    a = (6 * COS(deg(30)), 6 * SIN(deg(30)))
    d = point_line_intersection(a, (a[0] + COS(deg(150)), a[1] + SIN(deg(150))), (0, 0), (1, 0))
    return SIMPLIFY(sp.Abs(d[0]))


def t07_area_rule():
    ac = 6 * SIN(deg(60)) / SIN(deg(90))
    return RATIONAL(1, 2) * 6 * ac * SIN(deg(30))


def t07_construction():
    c = (9 * RATIONAL(1, 2), 3 * SQRT(3) * RATIONAL(1, 2))
    return abs(6 * c[1]) / 2


def t08_altitudes():
    return 4 / TAN(deg(30)) + 4 / TAN(deg(45))


def t08_sine_rule():
    return 8 * SIN(deg(180 - 30 - 45)) / SIN(deg(45))


def t09_inscribed_angle():
    return sp.deg(ASIN(6 * SQRT(3) / (2 * 6)))


def t09_construction():
    a, b = (-3 * SQRT(3), 3), (3 * SQRT(3), 3)
    p = (0, -6)
    return SIMPLIFY(angle_between((a[0] - p[0], a[1] - p[1]), (b[0] - p[0], b[1] - p[1])))


def t10_area_to_angle():
    sin_a = 2 * 6 * SQRT(3) / (4 * 6)
    cos_a = SQRT(1 - sin_a ** 2)  # angle A is acute
    return SQRT(4 ** 2 + 6 ** 2 - 2 * 4 * 6 * cos_a)


def t10_construction():
    height = 2 * 6 * SQRT(3) / 4
    x = SQRT(6 ** 2 - height ** 2)  # C above B, the foot 3 to the right of A
    c = (x, height)
    return norm((c[0] - 4, c[1]))


def t11_diagonal_bd():
    """The diagonal BD fixes the angle at A: cosine law in ABD and in BCD, and the two angles are supplementary."""
    cos_a = sp.symbols("cos_a", real=True)
    bd2 = 3 ** 2 + 4 ** 2 - 2 * 3 * 4 * cos_a
    bd2_other = 5 ** 2 + 6 ** 2 - 2 * 5 * 6 * (-cos_a)
    return sp.solve(sp.Eq(bd2, bd2_other), cos_a)[0]


def t11_construction():
    """Build the quadrilateral from its four side lengths alone and read the angle at A off the coordinates."""
    def intersections(c1, r1, c2, r2):
        (x1, y1), (x2, y2) = c1, c2
        dx, dy = x2 - x1, y2 - y1
        d = math.hypot(dx, dy)
        a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
        h = math.sqrt(max(0.0, r1 * r1 - a * a))
        mx, my = x1 + a * dx / d, y1 + a * dy / d
        return [(mx - h * dy / d, my + h * dx / d), (mx + h * dy / d, my - h * dx / d)]

    def circle3(p, q, r):
        ax, ay = p
        bx, by = q
        cx, cy = r
        d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
        ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay)
              + (cx * cx + cy * cy) * (ay - by)) / d
        uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx)
              + (cx * cx + cy * cy) * (bx - ax)) / d
        return (ux, uy), math.hypot(ax - ux, ay - uy)

    a, b = (0.0, 0.0), (3.0, 0.0)  # AB = 3

    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def residual(angle):
        d = (4 * math.cos(angle), 4 * math.sin(angle))  # AD = 4
        for c in intersections(b, 5, d, 6):
            if side(b, d, c) * side(b, d, a) < 0:  # C on the far side of BD from A: a convex quadrilateral
                (ox, oy), radius = circle3(a, b, d)
                return math.hypot(c[0] - ox, c[1] - oy) - radius
        return float("nan")

    low, high = math.radians(100), math.radians(170)
    for _ in range(80):
        mid = (low + high) / 2
        if residual(low) * residual(mid) <= 0:
            high = mid
        else:
            low = mid
    return math.cos((low + high) / 2)


def t12_angle_chase():
    return 50 - 30  # tangent-chord: the exterior angle at D between the tangent and the secant


def t12_construction():
    c = (10, 0)
    # triangle with angles 50 at B and 30 at C, BC = 10
    a = point_line_intersection((0, 0), (COS(deg(50)), SIN(deg(50))),
                                c, (c[0] + COS(deg(150)), c[1] + SIN(deg(150))))
    o = circumcenter(a, (0, 0), c)
    # the tangent at A is perpendicular to OA: the line through A with direction (-(a-o)_y, (a-o)_x)
    direction = (-(a[1] - o[1]), a[0] - o[0])
    d = point_line_intersection(a, (a[0] + direction[0], a[1] + direction[1]), (0, 0), c)
    return SIMPLIFY(angle_between((a[0] - d[0], a[1] - d[1]), (c[0] - d[0], c[1] - d[1])))


# ----------------------------------------------------------------------------- geometric series (ft-S)

def s01_series():
    r1, r2, r3 = 2 ** 2, (2 / SQRT(2)) ** 2, 1 ** 2  # the frames R1-R2, R3-R4, ... shrink by R3/R1
    return (r1 - r2) / (1 - r3 / r1)


def s01_partial_sums():
    side, total = 2.0, 0.0
    for k in range(200):
        inner = side / math.sqrt(2)
        total += (side ** 2 - inner ** 2) * (1 if k % 2 == 0 else 0)
        side = inner
    return total


def s02_series():
    area = PI * 2 ** 2
    return area / (1 - sp.Rational(1, 4))  # each triangle's incircle has half the radius of its circumcircle


def s02_partial_sums():
    radius, total = 2.0, 0.0
    for _ in range(200):
        total += math.pi * radius ** 2
        side = radius * math.sqrt(3)  # equilateral triangle inscribed in the circle
        radius = side / (2 * math.sqrt(3))  # its incircle
    return total


def s03_series():
    return 9 * SQRT(3) / (1 - sp.Rational(1, 4))


def s03_partial_sums():
    side, total = 6.0, 0.0
    for _ in range(200):
        total += math.sqrt(3) / 4 * side ** 2
        side /= 2
    return total


def s04_series():
    return 9 / (1 - sp.Rational(1, 2))


def s04_partial_sums():
    side, total = 3.0, 0.0
    for _ in range(200):
        total += 3 * side
        radius = side / (2 * math.sqrt(3))  # incircle of this triangle
        side = radius * math.sqrt(3)  # triangle inscribed in that circle
    return total


def s05_series():
    return PI / (1 - sp.Rational(1, 2))


def s05_partial_sums():
    radius, total = 1.0, 0.0
    for _ in range(200):
        total += math.pi * radius ** 2
        radius = radius * math.sqrt(2) / 2  # square inscribed in the circle, then its incircle
    return total


def s06_series():
    ratio = (1 - SIN(deg(30))) / (1 + SIN(deg(30)))  # circles tangent to both sides of the 60-degree angle
    return 9 * PI / (1 - ratio ** 2)


def s06_partial_sums():
    # centres lie on the bisector; a circle of radius r touching both sides is d = r/sin(30) from the vertex, and
    # each next circle touches the previous one: d_k - d_next = r_k + r_next
    sine = math.sin(math.radians(30))
    r, total = 3.0, 0.0
    for _ in range(200):
        total += math.pi * r ** 2
        r = r * (1 - sine) / (1 + sine)
    return total


def s07_series():
    return 16 / (1 - sp.Rational(1, 2))


def s07_partial_sums():
    side, total = 4.0, 0.0
    for _ in range(200):
        total += side ** 2
        side /= math.sqrt(2)
    return total


def s08_series():
    return 8 * SQRT(2) / (1 - 1 / SQRT(2))


def s08_partial_sums():
    side, total = 2 * math.sqrt(2), 0.0
    for _ in range(200):
        total += 4 * side
        side /= math.sqrt(2)
    return total


CHECKS = {
    "ft-T01": (t01_formula, t01_construction),
    "ft-T02": (t02_area_ratio, t02_construction),
    "ft-T03": (t03_sine_rule, t03_construction),
    "ft-T04": (t04_cosine_rule, t04_construction),
    "ft-T05": (t05_cyclic_angles, t05_construction),
    "ft-T06": (t06_sine_rule, t06_construction),
    "ft-T07": (t07_area_rule, t07_construction),
    "ft-T08": (t08_altitudes, t08_sine_rule),
    "ft-T09": (t09_inscribed_angle, t09_construction),
    "ft-T10": (t10_area_to_angle, t10_construction),
    "ft-T11": (t11_diagonal_bd, t11_construction),
    "ft-T12": (t12_angle_chase, t12_construction),
    "ft-S01": (s01_series, s01_partial_sums),
    "ft-S02": (s02_series, s02_partial_sums),
    "ft-S03": (s03_series, s03_partial_sums),
    "ft-S04": (s04_series, s04_partial_sums),
    "ft-S05": (s05_series, s05_partial_sums),
    "ft-S06": (s06_series, s06_partial_sums),
    "ft-S07": (s07_series, s07_partial_sums),
    "ft-S08": (s08_series, s08_partial_sums),
}


def agree(first, second, tolerance: float = 1e-9) -> bool:
    """Exact equality when both are exact, otherwise a relative numeric match."""
    try:
        if sp.simplify(sp.sympify(first) - sp.sympify(second)) == 0:
            return True
    except (sp.SympifyError, TypeError):
        pass
    try:
        a, b = complex(first), complex(second)
    except (TypeError, ValueError):
        return False
    return abs(a - b) <= tolerance * max(1.0, abs(a), abs(b))


def oracle_value(case: dict):
    if case["kind"] == "ratio":
        left, right = case["oracle"].split(":")
        return RATIONAL(int(left), int(right))
    return sp.sympify(case["oracle"], locals={"sqrt": SQRT, "pi": PI})


def check_case(case: dict) -> tuple:
    first, second = CHECKS[case["id"]]
    a, b = first(), second()
    return a, b, oracle_value(case)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=HERE / "cases.json")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text())
    missing = {c["id"] for c in cases} - set(CHECKS)
    assert not missing, f"cases without a check: {sorted(missing)}"
    failures = 0
    for case in cases:
        a, b, want = check_case(case)
        ok = agree(a, b) and agree(a, want) and agree(b, want)
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {case['id']:8s} {case['kind']:6s} oracle={case['oracle']:16s} "
              f"a={sp.sstr(sp.simplify(a))} b={sp.sstr(b)}")
    print(f"{len(cases) - failures}/{len(cases)} agree")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
