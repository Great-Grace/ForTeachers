"""Parabolas, ellipses and hyperbolas in textbook form: read one from its equation, and place its special points exactly.

The illustrate stage writes a conic the problem states as one curve given by its equation in x and y
(x^2/9-y^2/16=1, y^2=8*x) instead of square-root halves; this module reads that equation into the textbook
parameters the drawing uses (server/scene_drawing.SceneConic) and corrects the points the model placed at a focus, a
vertex, the centre or on the curve to their exact coordinates. server/conic_template.py builds whole figures with it.

    parabola, axis x: (y-k)^2 = 4p(x-h); axis y: (x-h)^2 = 4p(y-k).
    ellipse: (x-h)^2/a^2 + (y-k)^2/b^2 = 1.
    hyperbola, axis x: (x-h)^2/a^2 - (y-k)^2/b^2 = 1; axis y: (y-k)^2/a^2 - (x-h)^2/b^2 = 1.
"""

from __future__ import annotations

import sympy as sp

X, Y = sp.symbols("x y", real=True)


class ConicError(ValueError):
    pass


def number(text) -> sp.Expr:
    try:
        value = sp.nsimplify(sp.sympify(str(text).replace("^", "**"), locals={"pi": sp.pi, "sqrt": sp.sqrt}))
    except (sp.SympifyError, TypeError) as error:
        raise ConicError(f"not a number: {text!r}") from error
    if value.free_symbols:
        raise ConicError(f"not a number: {text!r}")
    return value


def text(value: sp.Expr) -> str:
    return str(sp.radsimp(sp.simplify(value))).replace("**", "^")


class Conic:
    def __init__(self, spec: dict):
        self.kind = spec.get("kind")
        if self.kind not in ("parabola", "ellipse", "hyperbola"):
            raise ConicError(f"unknown conic {self.kind!r}")
        self.axis = spec.get("axis", "x")
        self.h, self.k = number(spec.get("h", "0")), number(spec.get("k", "0"))
        self.a, self.b, self.p = (number(spec.get(name, "1")) for name in ("a", "b", "p"))

    def params(self) -> dict:
        """The textbook parameters as the scene stores them."""
        return {"kind": self.kind, "h": text(self.h), "k": text(self.k), "a": text(self.a), "b": text(self.b),
                "p": text(self.p), "axis": self.axis}

    def equation(self) -> sp.Expr:
        """Zero on the curve."""
        u, v = X - self.h, Y - self.k
        if self.kind == "parabola":
            return v ** 2 - 4 * self.p * u if self.axis == "x" else u ** 2 - 4 * self.p * v
        if self.kind == "ellipse":
            return u ** 2 / self.a ** 2 + v ** 2 / self.b ** 2 - 1
        return (u ** 2 / self.a ** 2 - v ** 2 / self.b ** 2 - 1 if self.axis == "x"
                else v ** 2 / self.a ** 2 - u ** 2 / self.b ** 2 - 1)

    def _major(self) -> str:
        if self.kind == "ellipse":
            return "x" if self.a >= self.b else "y"
        return self.axis

    def _along(self, distance: sp.Expr, index: int) -> tuple[sp.Expr, sp.Expr]:
        sign = 1 if index == 1 else -1
        return ((self.h + sign * distance, self.k) if self._major() == "x"
                else (self.h, self.k + sign * distance))

    def focus(self, index: int = 1) -> tuple[sp.Expr, sp.Expr]:
        if self.kind == "parabola":
            return (self.h + self.p, self.k) if self.axis == "x" else (self.h, self.k + self.p)
        if self.kind == "ellipse":
            return self._along(sp.sqrt(abs(self.a ** 2 - self.b ** 2)), index)
        return self._along(sp.sqrt(self.a ** 2 + self.b ** 2), index)

    def vertex(self, index: int = 1) -> tuple[sp.Expr, sp.Expr]:
        if self.kind == "parabola":
            return self.h, self.k
        semi = max(self.a, self.b) if self.kind == "ellipse" else self.a
        return self._along(semi, index)

    def special_points(self) -> list[tuple[str, tuple[sp.Expr, sp.Expr]]]:
        """Foci, vertices and the centre, each once."""
        out = [("focus", self.focus(1)), ("vertex", self.vertex(1)), ("center", (self.h, self.k))]
        if self.kind != "parabola":
            out += [("focus", self.focus(2)), ("vertex", self.vertex(2))]
        unique: list[tuple[str, tuple[sp.Expr, sp.Expr]]] = []
        for label, point in out:
            if all(sp.simplify(point[0] - q[0]) != 0 or sp.simplify(point[1] - q[1]) != 0 for _, q in unique):
                unique.append((label, point))
        return unique

    def on(self, coordinate: str, value: sp.Expr, sign: int = 1, near: float | None = None) -> tuple[sp.Expr, sp.Expr]:
        """The point of the curve with x (or y) = value: the one nearest `near` in the other coordinate when given,
        else the larger (sign 1) or smaller (sign -1) of the two."""
        known, unknown = (X, Y) if coordinate == "x" else (Y, X)
        roots = [r for r in sp.solve(self.equation().subs(known, value), unknown) if r.is_real]
        if not roots:
            raise ConicError(f"the curve has no point with {coordinate} = {value}")
        if near is not None:
            root = min(roots, key=lambda r: abs(float(r) - near))
        else:
            roots.sort(key=float)
            root = roots[-1] if sign >= 0 else roots[0]
        return (value, root) if coordinate == "x" else (root, value)

    def foot_on_directrix(self, point: tuple[sp.Expr, sp.Expr]) -> tuple[sp.Expr, sp.Expr]:
        if self.kind != "parabola":
            raise ConicError("only a parabola has a directrix here")
        return (self.h - self.p, point[1]) if self.axis == "x" else (point[0], self.k - self.p)

    def same_as(self, other: Conic) -> bool:
        return (self.kind == other.kind and self.axis == other.axis
                and all(sp.simplify(getattr(self, n) - getattr(other, n)) == 0 for n in self._defining()))

    def _defining(self) -> tuple[str, ...]:
        return ("h", "k", "p") if self.kind == "parabola" else ("h", "k", "a", "b")


def _complete(coefficient: sp.Expr, linear: sp.Expr) -> sp.Expr:
    """The shift t0 of coefficient*t^2 + linear*t = coefficient*(t - t0)^2 - coefficient*t0^2."""
    return -linear / (2 * coefficient)


def read_conic(equation: str) -> Conic | None:
    """A parabola, ellipse or hyperbola with axes parallel to the coordinate axes, read from an equation in x and y
    (open grammar: x^2/9-y^2/16=1, y^2=8*x, (x-1)^2+4*(y+2)^2=4); None for anything else (a function of x, a circle
    is an ellipse with a = b, a rotated conic)."""
    source = str(equation or "").replace("^", "**")
    if "y" not in source:
        return None
    left, _, right = source.partition("=")
    if left.strip() == "y" or right.strip() == "y":
        return None  # y = f(x) stays a function curve
    try:
        expr = sp.sympify(left, locals={"x": X, "y": Y}) - (sp.sympify(right, locals={"x": X, "y": Y}) if right else 0)
        poly = sp.Poly(sp.expand(sp.nsimplify(expr)), X, Y)
    except (sp.SympifyError, sp.PolynomialError, TypeError, SyntaxError):
        return None
    if any(c.free_symbols for c in poly.coeffs()):
        return None  # x^2/a^2+y^2/b^2=1 with a, b still unknown: no shape to draw yet
    if poly.total_degree() != 2 or poly.coeff_monomial(X * Y) != 0:
        return None
    A, C = poly.coeff_monomial(X ** 2), poly.coeff_monomial(Y ** 2)
    D, E, F = poly.coeff_monomial(X), poly.coeff_monomial(Y), poly.coeff_monomial(1)
    if A != 0 and C != 0:
        h, k = _complete(A, D), _complete(C, E)
        rhs = A * h ** 2 + C * k ** 2 - F  # A(x-h)^2 + C(y-k)^2 = rhs
        if rhs == 0:
            return None
        ax2, by2 = rhs / A, rhs / C  # (x-h)^2/ax2 + (y-k)^2/by2 = 1
        if ax2 > 0 and by2 > 0:
            return Conic({"kind": "ellipse", "h": text(h), "k": text(k), "a": text(sp.sqrt(ax2)), "b": text(sp.sqrt(by2))})
        if ax2 > 0 > by2:
            return Conic({"kind": "hyperbola", "axis": "x", "h": text(h), "k": text(k), "a": text(sp.sqrt(ax2)),
                          "b": text(sp.sqrt(-by2))})
        if by2 > 0 > ax2:
            return Conic({"kind": "hyperbola", "axis": "y", "h": text(h), "k": text(k), "a": text(sp.sqrt(by2)),
                          "b": text(sp.sqrt(-ax2))})
        return None
    if C != 0 and A == 0 and D != 0:  # C(y-k)^2 + D x + F' = 0 -> (y-k)^2 = 4p(x-h)
        k = _complete(C, E)
        h = (C * k ** 2 - F) / D
        return Conic({"kind": "parabola", "axis": "x", "h": text(h), "k": text(k), "p": text(-D / (4 * C))})
    if A != 0 and C == 0 and E != 0:
        h = _complete(A, D)
        k = (A * h ** 2 - F) / E
        return Conic({"kind": "parabola", "axis": "y", "h": text(h), "k": text(k), "p": text(-E / (4 * A))})
    return None


def stated_conics(texts: list[str]) -> list[Conic]:
    """The conics the problem's facts or the solution's step math state (one equation per comma- or 'and'-separated
    part)."""
    import re
    found: list[Conic] = []
    for chunk in texts:
        for part in re.split(r"[,;]| and ", chunk or ""):
            if part.count("=") != 1:
                continue
            try:
                conic = read_conic(part.strip())
            except (TypeError, ValueError, ArithmeticError):
                conic = None  # a figure aid never stops the explanation
            if conic is not None and not any(conic.same_as(c) for c in found):
                found.append(conic)
    return found
