"""Numbers, coordinates and plane geometry read from a scene: a formula as a number or a function of x, the points'
coordinates, the circles' values, and the tests the checks share (same point, on a segment, perpendicular)."""

from __future__ import annotations

import math
import re

from open_math import MathSyntaxError, parse_statement
from scene_schema import TOLERANCE, plain_names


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


HEAVY = re.compile(r"\b(?:integrate|integral|limit|limit_left|limit_right|sum|diff)\s*\(")


def equation_texts(text) -> list[str]:
    """The equations one text lists, split at the commas, semicolons and "and" that stand between them. A comma
    inside parentheses belongs to its formula: y=log(x+1, 2) was cut in two and never read. An integral, a limit
    or a sum is not a function to draw and is not evaluated here."""
    parts, depth, start = [], 0, 0
    text = text if isinstance(text, str) else ""
    for i, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char in ",;" and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    found = [piece.strip() for part in parts for piece in part.split(" and ")]
    return [piece for piece in found if "=" in piece and not HEAVY.search(piece)]


def _equation_parts(text: str):
    """The equations one text states, as (left, right, first): every clause of every comma part, a chain
    f(x)=a=b as (f(x), a) and (f(x), b). `first` marks what the first clause of a part states."""
    for part in equation_texts(text):
        try:
            clauses = parse_statement(part).clauses
        except (MathSyntaxError, IndexError, TypeError, ValueError, AttributeError):
            continue
        for index, clause in enumerate(clauses):
            if not clause.ops or any(op != "=" for op in clause.ops):
                continue
            if len(clause.operands) == 2:
                left, right = solved_for_y(*clause.operands)
                yield left, right, index == 0
            else:
                for right in clause.operands[1:]:
                    yield clause.operands[0], right, False


def _solved_letter(left, right):
    """(letter, value) when the equation is first-degree in its one letter (3*k=17 gives k=17/3); None otherwise.
    x and y are the plane's own letters and never a parameter."""
    import sympy as sp
    try:
        expr = sp.sympify(left - right)
        letters = expr.free_symbols
        if len(letters) != 1:
            return None
        letter = next(iter(letters))
        if letter.name in ("x", "y") or not expr.is_polynomial(letter) or sp.degree(expr, letter) != 1:
            return None
        found = sp.solve(expr, letter)
    except (TypeError, ValueError, AttributeError, NotImplementedError, sp.SympifyError, sp.PolynomialError):
        return None
    return (letter, found[0]) if len(found) == 1 and found[0].is_number else None


def _in_x(expr) -> bool:
    """A formula in x alone that can be drawn: y=f(x) names a function, it does not state one."""
    from sympy.core.function import AppliedUndef
    return (bool(expr.free_symbols) and {s.name for s in expr.free_symbols} <= {"x"}
            and not expr.atoms(AppliedUndef))


def known_functions(texts: list[str], more: list[str] | None = None, answer=None) -> list:
    """Functions the problem or the solution states: right-hand sides of y=..., f(x)=... in x, from facts and step
    math, so a drawn curve can be matched to one of them.

    Three more count as stated, each put together only from what those texts say (illustrations of correct
    solutions were refused for them, measured 2026-12-04): a function with the values the solution found for its
    letters (f(x)=x^3+a*x^2 and a=-3 give x^3-3*x^2), a function written with another stated one (g(x)=f(x)-2),
    and the horizontal line at a stated value (y=2, k=4: the line a count of solutions is read against). A letter
    given two values (a case split) is not filled in.

    `more` is what else states a function: the problem's own text, a fact's quoted evidence and the steps' sentences,
    already in the grammar (stated_texts). Its functions, those a later clause of one text states (`f(1/2)=0 so
    f(x)=...`), a letter an equation fixes without writing it alone (3*k=17), and a function whose one open letter
    is the answer the solution found (`answer`) come after the ones above, so the place of each earlier function in
    the list stays what it was (2022 수능 run, 2026-12-13: y=x^2-5x, y=2x+17/3 and a factored cubic were refused)."""
    from sympy.core.function import AppliedUndef
    found, later, rights, values, loose, definitions = [], [], [], {}, {}, {}

    def read(text, main: bool):
        for left, right, first in _equation_parts(text):
            first = first and main
            rights.append(right)
            if _in_x(right):
                (found if first else later).append(right)
            if getattr(left, "is_Symbol", False) and left.name != "x" and getattr(right, "is_number", False):
                (values if first else loose).setdefault(left, set()).add(right)
            elif isinstance(left, AppliedUndef) and [getattr(a, "name", None) for a in left.args] == ["x"]:
                definitions.setdefault(left.func, []).append(right)
            elif (solved := _solved_letter(left, right)) is not None:
                loose.setdefault(solved[0], set()).add(solved[1])

    for text in texts:
        read(text, True)
    for text in more or []:
        read(text, False)
    letters = {symbol: next(iter(found_values)) for symbol, found_values in values.items()
               if len(found_values) == 1 and symbol.name != "y"}
    # a letter only the later readings give a value: filled in when they agree on one
    wider = {**{symbol: next(iter(found_values)) for symbol, found_values in loose.items()
                if len(found_values) == 1 and symbol.name != "y" and symbol not in values}, **letters}
    single = {function: rights_[0] for function, rights_ in definitions.items() if len(rights_) == 1}
    try:
        answered = parse_statement(str(answer)).clauses[0].operands[-1] if answer not in (None, "") else None
        answered = answered if getattr(answered, "is_number", False) and answered.is_real else None
    except (MathSyntaxError, IndexError, TypeError, ValueError, AttributeError):
        answered = None
    filled_later = []
    for right in rights:
        filled = right
        for _ in range(3):  # g is written with f, f with its letters
            calls = [call for call in filled.atoms(AppliedUndef)
                     if call.func in single and [getattr(a, "name", None) for a in call.args] == ["x"]]
            if not calls:
                break
            filled = filled.subs({call: single[call.func] for call in calls})
        if filled.atoms(AppliedUndef):
            continue
        first = filled.subs(letters)
        if first != right and _in_x(first):
            found.append(first)
        second = filled.subs(wider)
        if second != first and _in_x(second):
            filled_later.append(second)
        open_letters = [s for s in second.free_symbols if s.name != "x"]
        if answered is not None and len(open_letters) == 1 and open_letters[0].name != "y" \
                and open_letters[0] not in values and open_letters[0] not in loose:
            filled_later.append(second.subs(open_letters[0], answered))
    found.extend(value for found_values in values.values() for value in found_values)
    found.extend(later)
    found.extend(filled_later)
    found.extend(value for symbol, found_values in loose.items() for value in found_values
                 if value not in values.get(symbol, ()))
    return found


# A length the figure states: \overline{AB} = 5, \overline{\mathrm{OB}} = 2\sqrt{2}, \overline{PF_1} = \frac{3}{2}.
# The value is everything up to where the formula ends, read whole: taking its leading digits read 2\sqrt{2} as 2
# and refused a correct drawing (2022 수능 run, 2026-12-13).
POINT = r"[A-Z]'?[0-9]?"
OVERLINE = re.compile(r"\\overline\s*\{\s*(" + POINT + r")\s*(" + POINT + r")\s*\}\s*=\s*([^$=<>,;:가-힣ㄱ-ㅎ]*)(.?)")
UNIT = re.compile(r"\s*(?:\\(?:mathrm|text|rm)\s*\{\s*(?:cm|mm|m|km)\s*\}|(?<![A-Za-z])(?:cm|mm|km))\s*$")


def _length_text(text: str) -> str:
    """A length as it is written, without what follows it on the line: spacing, a unit, a closing \\), words in
    \\text{...}, the next cell of a table."""
    text = re.sub(r"\\[,;!: ]|\\q?quad(?![A-Za-z])|~", " ", str(text)).strip()
    text = UNIT.sub("", text).strip()
    text = re.split(r"\\\)|\\\]|\\text|\\end|\\right\s*\.|\\\\|&", text)[0].strip()
    return UNIT.sub("", text).strip().rstrip(".").strip()


def _latex_length(text: str) -> float:
    """A length written in LaTeX or the grammar (5, 2\\sqrt{2}, \\frac{3}{2}, 2 \\times 3) as a number; ValueError
    when it is not a closed number (2a, \\overline{CD})."""
    from latex_input import latex_to_open
    text = _length_text(text)
    if not text:
        raise ValueError("no length")
    match = re.fullmatch(r"([0-9.]*)\\sqrt\{([0-9]+)\}", text)
    if match:
        return (float(match.group(1)) if match.group(1) else 1.0) * math.sqrt(float(match.group(2)))
    try:
        return float(text)
    except ValueError:
        pass
    opened = latex_to_open(text)
    if opened is None:
        raise ValueError(f"not a length: {text!r}")
    return _number(opened)


def confirmed_lengths(text: str) -> list[tuple[str, str, str, float]]:
    """The lengths a line of the problem states with an overline, as (A, B, the value as written, its number). A
    value that is not a closed number (another length, a letter, a ratio) is not a length to hold a drawing to."""
    found = []
    for a, b, value, stop in OVERLINE.findall(plain_names(text or "")):
        if stop in ("=", ":", "<", ">"):
            continue  # AB = CD = 3 or AB = 2 : 3 says more than one length
        try:
            found.append((a, b, _length_text(value), _latex_length(value)))
        except ValueError:
            continue
    return found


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
