"""What every drawing shares: reading a formula as a number, the visible range, safe labels and coordinate labels.

A leaf module: the function graphs (server/diagrams.py), the scenes (server/scene_drawing.py), the scene models
(server/scene_spec.py) and the auxiliary constructions (server/geometry_aux.py) all build on it and it imports none of
them. Names, numbers and formulas reach the page only through `label`, never as raw markup.
"""

from __future__ import annotations

import math

from server.typst_text import string


class DiagramError(ValueError):
    """The spec is well formed but cannot be drawn (no finite values, an unknown formula)."""


def number(text: str) -> float:
    from open_math import MathSyntaxError, parse_statement
    try:
        value = complex(parse_statement(text).clauses[0].operands[0].evalf())
    except (MathSyntaxError, TypeError, ValueError) as error:
        raise DiagramError(f"Not a number: {text}") from error
    if abs(value.imag) > 1e-9 or not math.isfinite(value.real):
        raise DiagramError(f"Not a real number: {text}")
    return value.real


def bounds(values: list[float], keep: tuple[float, ...] = ()) -> tuple[float, float]:
    """A range covering the values, cut back at poles (beyond 4 interquartile spans), with 8% margins."""
    ordered = sorted(values)
    q1, q3 = ordered[len(ordered) // 4], ordered[(3 * len(ordered)) // 4]
    spread = max(q3 - q1, 1e-9)
    inside = [v for v in ordered if q1 - 4 * spread <= v <= q3 + 4 * spread] + list(keep)
    low, high = min(inside), max(inside)
    if high - low < 1e-9:
        low, high = low - 1, high + 1
    margin = (high - low) * 0.08
    return low - margin, high + margin


def label(text: str) -> str:
    """Open-grammar label as Typst math; anything else as a plain string. Never raw markup."""
    from server.typst_math import to_typst
    body = to_typst(text) if text else None
    return f"${body}$" if body else f"text({string(text)})"


def short(value: float) -> str:
    """A coordinate in the grammar: an integer or a short fraction when it is one, else at most two decimals.

    Six significant digits printed an irrational point as T(6.12372, -1.22474) (2026-10-30); a coordinate label only
    needs the place on the axes, and the exact value comes from the scene's own formula through `coordinates`.
    """
    from fractions import Fraction
    fraction = Fraction(value).limit_denominator(64)
    if abs(float(fraction) - value) < 1e-9:
        return str(fraction.numerator) if fraction.denominator == 1 else f"{fraction.numerator}/{fraction.denominator}"
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _radical(expr) -> str | None:
    """The irrational factor a short exact coordinate can be written with: √6, π."""
    import sympy as sp
    if expr == sp.pi:
        return "π"
    if expr.is_Pow and expr.exp == sp.Rational(1, 2) and expr.base.is_Integer:
        return f"√{expr.base}"
    return None


def _exact_coordinate(text: str) -> str | None:
    """The scene formula as an exact label (5√6/2, -√6/2, 3), None when only a decimal says it faithfully."""
    import sympy as sp
    from open_math import MathSyntaxError, parse_statement
    try:
        value = parse_statement(text).clauses[0].operands[0]
    except (MathSyntaxError, TypeError, ValueError, IndexError, AttributeError):
        return None
    if value.has(sp.Float) or getattr(value, "free_symbols", None):
        return None
    if value.is_Integer:
        return str(value)
    if value.is_Rational:
        return f"{value.p}/{value.q}"
    if not value.is_Mul or len(value.args) > 2:
        return None
    coefficient, rest = value.as_coeff_Mul()
    radical = _radical(rest)
    if radical is None or not coefficient.is_Rational:
        return None
    numerator, denominator = abs(coefficient.p), coefficient.q
    if coefficient.p == 0:
        return "0"
    body = radical if numerator == 1 else f"{numerator}{radical}"
    text = f"{body}/{denominator}" if denominator != 1 else body
    return f"-{text}" if coefficient.p < 0 else text


def coordinates(x: str, y: str) -> str:
    """A point's coordinate label from the scene's formulas: exact when short, else at most two decimals."""
    labels = []
    for formula in (x, y):
        exact = _exact_coordinate(formula)
        if exact is None:
            try:
                exact = short(number(formula))
            except DiagramError:
                return f"({x}, {y})"
        labels.append(exact)
    return f"({labels[0]}, {labels[1]})"
