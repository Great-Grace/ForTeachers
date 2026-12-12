"""A piecewise function the problem states (f(x) = \\begin{cases} ... \\end{cases}), read for its drawing.

A limit or continuity problem is about where the pieces of its function end: which end the function takes (a closed
dot) and which it only approaches (an open dot). The 2022 CSAT review found every end of such a graph drawn closed,
against the explanation. Read here, the pieces are curves the graph path can draw with the right dots, and the checks
can tell an open dot at the function's value, or a closed dot at a jump's other side, from the right one.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import sympy as sp
from latex_input import latex_to_open
from open_math import MathSyntaxError, parse_statement

X = sp.Symbol("x")
CASES = re.compile(r"([a-zA-Z])\s*\(\s*x\s*\)\s*=\s*\\left\s*\\\{|([a-zA-Z])\s*\(\s*x\s*\)\s*=\s*\\begin\s*\{cases\}")
END = re.compile(r"\\end\s*\{cases\}|\\right\s*\.")
OPS = re.compile(r"\\leqq|\\leq|\\le(?![a-z])|≤|<=|\\geqq|\\geq|\\ge(?![a-z])|≥|>=|\\lt(?![a-z])|<|\\gt(?![a-z])|>|\\neq|≠|=")
OP_NAMES = {"\\leqq": "<=", "\\leq": "<=", "\\le": "<=", "≤": "<=", "<=": "<=", "\\geqq": ">=", "\\geq": ">=",
            "\\ge": ">=", "≥": ">=", ">=": ">=", "\\lt": "<", "<": "<", "\\gt": ">", ">": ">", "\\neq": "!=",
            "≠": "!=", "=": "="}
FLIP = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "=": "=", "!=": "!="}
# words and wrappers around a condition: (x < 1), x \geq 1 일 때, \text{(x는 정수)}
NOISE = re.compile(r"\\left|\\right|\\text\s*\{[^}]*\}|\\quad|\\qquad|\\,|\\;|일\s*때|[()（）]|[가-힣]+|\$")
MAX_PIECES = 4


@dataclass(frozen=True)
class Piece:
    """One row: expr on the interval from lo to hi (each end in it or not); lo == hi is the single point x = lo."""
    expr: sp.Expr
    lo: float = -math.inf
    lo_in: bool = False
    hi: float = math.inf
    hi_in: bool = False

    def holds(self, x: float) -> bool:
        if self.lo == self.hi:
            return _near(x, self.lo)
        above = x > self.lo + 1e-9 or (self.lo_in and _near(x, self.lo))
        below = x < self.hi - 1e-9 or (self.hi_in and _near(x, self.hi))
        return above and below

    def point(self) -> bool:
        return self.lo == self.hi


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def _value(expr, x: float) -> float | None:
    try:
        value = complex(expr.subs(X, x).evalf())
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return value.real if abs(value.imag) < 1e-9 and math.isfinite(value.real) else None


@dataclass
class Piecewise:
    """A function given by pieces, as the drawing reads it."""
    name: str
    pieces: list[Piece] = field(default_factory=list)

    def filled(self, letters: dict) -> Piecewise | None:
        """The function with the letters the solution found filled in; None while a piece still has another letter."""
        pieces = []
        for piece in self.pieces:
            expr = sp.sympify(piece.expr).subs(letters)
            if expr.free_symbols - {X}:
                return None
            pieces.append(Piece(expr, piece.lo, piece.lo_in, piece.hi, piece.hi_in))
        return Piecewise(self.name, pieces)

    def drawable(self) -> bool:
        return all(not piece.expr.free_symbols - {X} for piece in self.pieces)

    def value(self, x: float) -> float | None:
        """f(x), from the point row first (x = a), else from the row whose interval holds x."""
        for piece in sorted(self.pieces, key=lambda p: not p.point()):
            if piece.holds(x):
                return _value(piece.expr, x)
        return None

    def limit(self, x: float, side: int) -> float | None:
        """The limit from the left (side -1) or the right (side 1): the row that holds the points just beside x."""
        beside = x + side * 1e-5
        for piece in self.pieces:
            if not piece.point() and piece.holds(beside):
                try:
                    found = sp.limit(piece.expr, X, sp.nsimplify(x), dir="-" if side < 0 else "+")
                    value = complex(found.evalf())
                except (TypeError, ValueError, NotImplementedError, ZeroDivisionError):
                    return _value(piece.expr, x)
                return value.real if abs(value.imag) < 1e-9 and math.isfinite(value.real) else None
        return None

    def ends(self) -> list[float]:
        """The finite ends of the rows, in order: where the graph may jump."""
        found = sorted({end for piece in self.pieces for end in (piece.lo, piece.hi) if math.isfinite(end)})
        return found

    def open_dot_issues(self, name: str, at: tuple[float, float]) -> list[str]:
        x, y = at
        value = self.value(x)
        if value is not None and _near(value, y):
            return [(f"open dot {name}: {self.name}({_short(x)}) = {_short(value)}, the function takes that value "
                     "there, so the dot is closed")]
        limits = [lim for side in (-1, 1) if (lim := self.limit(x, side)) is not None]
        if not any(_near(lim, y) for lim in limits):
            return [f"open dot {name}: neither one-sided limit of {self.name} at x={_short(x)} is {_short(y)}"]
        return []

    def closed_dot_issues(self, name: str, at: tuple[float, float]) -> list[str]:
        """A closed dot at an end of the rows that sits at a one-sided limit the function does not take."""
        x, y = at
        if not any(_near(x, end) for end in self.ends()):
            return []
        value = self.value(x)
        if value is not None and _near(value, y):
            return []
        limits = [lim for side in (-1, 1) if (lim := self.limit(x, side)) is not None]
        if any(_near(lim, y) for lim in limits):
            told = f"{self.name}({_short(x)}) = {_short(value)}" if value is not None else \
                f"{self.name} is not defined at x={_short(x)}"
            return [f"point {name}: {told}, so the dot at the limit {_short(y)} is open (dot \"open\")"]
        return []


def _short(value: float) -> str:
    return str(round(value)) if _near(value, round(value)) else f"{value:.4g}"


def _operand(text: str):
    opened = latex_to_open(text.strip()) if text.strip() else None
    if opened is None:
        return None
    try:
        return parse_statement(opened).clauses[0].operands[0]
    except (MathSyntaxError, IndexError, TypeError, ValueError):
        return None


def _bound(operand) -> float | None:
    try:
        value = complex(sp.sympify(operand).evalf())
    except (TypeError, ValueError, AttributeError):
        return None
    return value.real if abs(value.imag) < 1e-12 and math.isfinite(value.real) else None


def _interval(condition: str) -> tuple[float, bool, float, bool] | None:
    """A row's condition as (lo, lo_in, hi, hi_in): x < 1, x \\ge 1, -1 \\le x < 2, x = 0. None when it is not
    one of these (x \\ne 0, a condition in words)."""
    text = NOISE.sub(" ", condition)
    parts = OPS.split(text)
    ops = [OP_NAMES[op] for op in OPS.findall(text)]
    if not ops or "!=" in ops or len(parts) != len(ops) + 1:
        return None
    operands = [part.strip() for part in parts]
    if operands.count("x") != 1:
        return None
    lo, lo_in, hi, hi_in = -math.inf, False, math.inf, False
    for i, op in enumerate(ops):
        left, right = operands[i], operands[i + 1]
        if right == "x":
            other, op = left, FLIP[op]
        elif left == "x":
            other = right
        else:
            continue
        bound = _bound(_operand(other)) if _operand(other) is not None else None
        if bound is None:
            return None
        if op == "=":
            return bound, True, bound, True
        if op in ("<", "<="):
            hi, hi_in = bound, op == "<="
        else:
            lo, lo_in = bound, op == ">="
    if lo == -math.inf and hi == math.inf:
        return None
    return lo, lo_in, hi, hi_in


def _rows(body: str) -> list[tuple[str, str]]:
    rows = []
    for row in re.split(r"\\\\|\\cr", body):
        if not row.strip():
            continue
        expr, _, condition = row.partition("&")
        if not condition:
            match = re.search(r"\(\s*[^()]*x[^()]*\)\s*$", expr)  # a row without & ends in its condition
            if not match:
                return []
            expr, condition = expr[:match.start()], match.group(0)
        rows.append((expr.strip().rstrip(","), condition.strip()))
    return rows


def read_piecewise(text: str) -> list[Piecewise]:
    """Every f(x) = \\begin{cases} ... \\end{cases} (or \\left\\{ ... \\right.) in a text whose rows can all be read."""
    found: list[Piecewise] = []
    if not isinstance(text, str):
        return found
    for opening in CASES.finditer(text):
        name = opening.group(1) or opening.group(2)
        rest = text[opening.end():]
        close = END.search(rest)
        body = rest[:close.start()] if close else ""
        body = re.sub(r"\\begin\s*\{array\}\s*\{[^}]*\}|\\end\s*\{array\}", "", body)
        pieces = []
        for expr_text, condition in _rows(body):
            expr, interval = _operand(expr_text), _interval(condition)
            if expr is None or interval is None:
                pieces = []
                break
            pieces.append(Piece(sp.sympify(expr), *interval))
        if 2 <= len(pieces) <= MAX_PIECES and not any(p.name == name for p in found):
            found.append(Piecewise(name, pieces))
    return found


def stated_piecewise(texts: list[str]) -> list[Piecewise]:
    """The piecewise functions the texts state, one per name, in order of first statement."""
    found: list[Piecewise] = []
    for text in texts:
        for function in read_piecewise(text):
            if not any(f.name == function.name for f in found):
                found.append(function)
    return found
