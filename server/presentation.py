"""Render checked mathematical data without exposing internal JSON to teachers.

Two things live here: the answer and step formats (catalog JSON and open grammar as display LaTeX), and the
narration markup that turns checked $formula$ text into what the screen and the exports print. The rules for stored
LaTeX are server.display_rules and the check messages are server.reasons; their names stay importable from here.
"""
from __future__ import annotations

import json
import re
from typing import Literal, assert_never

import sympy
from open_math import MathSyntaxError, to_latex
from prose_checks import BARE_OPERATOR, normalize_prose, register_problems, shown_as_written, text_problems
from pydantic import TypeAdapter, ValidationError

from latex_input import latex_to_open
from server.display_rules import GEOMETRY_NAMES as GEOMETRY_NAMES  # noqa: PLC0414 - explicit re-export
from server.display_rules import counting_context as counting_context  # noqa: PLC0414 - explicit re-export
from server.display_rules import display_latex as display_latex  # noqa: PLC0414 - explicit re-export
from server.display_rules import display_text as display_text  # noqa: PLC0414 - explicit re-export
from server.display_rules import plain_formula
from server.display_rules import point_names as point_names  # noqa: PLC0414 - explicit re-export
from server.display_rules import triangles_named as triangles_named  # noqa: PLC0414 - explicit re-export
from server.models import APIError, Model
from server.reasons import CHECK_MESSAGES as CHECK_MESSAGES  # noqa: PLC0414 - explicit re-export
from server.reasons import CHECK_PREFIXES as CHECK_PREFIXES  # noqa: PLC0414 - explicit re-export
from server.reasons import ENGLISH_CAUSE as ENGLISH_CAUSE  # noqa: PLC0414 - explicit re-export
from server.reasons import ENGLISH_WORD, KOREAN, prose
from server.reasons import STATUS_FALLBACK as STATUS_FALLBACK  # noqa: PLC0414 - explicit re-export
from server.reasons import check_message as check_message  # noqa: PLC0414 - explicit re-export
from server.reasons import has_english as has_english  # noqa: PLC0414 - explicit re-export

type Scalar = str | int | float
type JSONValue = None | bool | int | float | str | list[JSONValue] | dict[str, JSONValue]
type AnswerKind = Literal["roots", "coordinates", "intervals", "scalar"]


class Interval(Model):
    lower: Scalar | None
    upper: Scalar | None
    lower_closed: bool
    upper_closed: bool


class Intervals(Model):
    intervals: list[Interval]


LE = r"\le"  # catalog answers are inline math like the open path's, so every export typesets them alike


def format_answer(answer: JSONValue, problem_type: str, variable: str = "x") -> str:
    kinds: dict[str, AnswerKind] = {
        "linear_equation": "roots", "quadratic_equation": "roots",
        "vertex": "coordinates", "midpoint": "coordinates",
        "quadratic_inequality": "intervals",
    }
    kind = kinds.get(problem_type, "scalar")
    match kind:
        case "roots":
            roots = TypeAdapter(list[Scalar]).validate_python(answer, strict=True)
            return f"${variable} = " + ", ".join(map(str, roots)) + "$" if roots else "실수인 해가 없습니다."
        case "coordinates":
            point = TypeAdapter(list[Scalar]).validate_python(answer, strict=True)
            if len(point) != 2:
                raise APIError(502, "invalid_answer", "좌표 형태의 정답을 확인하지 못했어요.")
            return f"$({point[0]}, {point[1]})$"
        case "intervals":
            ranges = Intervals.model_validate(answer)
            pieces = []
            for interval in ranges.intervals:
                lower, upper = interval.lower, interval.upper
                if lower is None and upper is None:
                    pieces.append("모든 실수")
                elif lower == upper:
                    pieces.append(f"${variable} = {lower}$")
                elif lower is None:
                    pieces.append(f"${variable} {LE if interval.upper_closed else '<'} {upper}$")
                elif upper is None:
                    pieces.append(f"${lower} {LE if interval.lower_closed else '<'} {variable}$")
                else:
                    pieces.append(f"${lower} {LE if interval.lower_closed else '<'} {variable} "
                                  f"{LE if interval.upper_closed else '<'} {upper}$")
            return " 또는 ".join(pieces) if pieces else "해가 없습니다."
        case "scalar":
            return format_value(answer)
        case unreachable:
            assert_never(unreachable)


def reference_answer(answer: JSONValue, problem_type: str, variable: str = "x") -> str | None:
    try:
        kinds: dict[str, AnswerKind] = {
            "linear_equation": "roots", "quadratic_equation": "roots",
            "vertex": "coordinates", "midpoint": "coordinates",
            "quadratic_inequality": "intervals",
        }
        kind = kinds.get(problem_type, "scalar")
        match kind:
            case "roots":
                roots = TypeAdapter(list[Scalar]).validate_python(answer, strict=True)
                return " or ".join(f"{variable} = {r}" for r in roots) if roots else None
            case "coordinates":
                point = TypeAdapter(list[Scalar]).validate_python(answer, strict=True)
                return f"({point[0]}, {point[1]})" if len(point) == 2 else None
            case "intervals":
                ranges = Intervals.model_validate(answer)
                pieces = []
                for interval in ranges.intervals:
                    lower, upper = interval.lower, interval.upper
                    if lower is None and upper is None:
                        return None
                    if lower == upper:
                        pieces.append(f"{variable} = {lower}")
                    elif lower is None:
                        op = "<=" if interval.upper_closed else "<"
                        pieces.append(f"{variable} {op} {upper}")
                    elif upper is None:
                        op = "<=" if interval.lower_closed else "<"
                        pieces.append(f"{lower} {op} {variable}")
                    else:
                        op1 = "<=" if interval.lower_closed else "<"
                        op2 = "<=" if interval.upper_closed else "<"
                        pieces.append(f"{lower} {op1} {variable} {op2} {upper}")
                return " or ".join(pieces) if pieces else None
            case "scalar":
                if isinstance(answer, str):
                    return answer
                if isinstance(answer, (int, float)) and not isinstance(answer, bool):
                    return str(answer)
                return None
            case _:
                return None
    except (ValidationError, TypeError):
        return None


def format_value(value: JSONValue) -> str:
    match value:
        case None:
            raise APIError(502, "invalid_answer", "최종 정답이 비어 있어요.")
        case bool():
            return "참" if value else "거짓"
        case str() | int() | float():
            return str(value)
        case list():
            return ", ".join(format_value(item) for item in value) if value else "∅"
        case dict():
            return "\n".join(f"{key}: {format_value(item)}" for key, item in value.items())
        case unreachable:
            assert_never(unreachable)


def format_math(value: str, variable: str = "x", problem_type: str = "") -> str | None:
    from verification import parse_expression
    if value in {"right_angle", "similar"}:
        return None
    if value.lstrip().startswith("["):
        numbers = TypeAdapter(list[Scalar]).validate_python(json.loads(value), strict=True)
        expressions = [sympy.latex(parse_expression(number)) for number in numbers]
        if problem_type in {"linear_equation", "quadratic_equation"}:
            # Several roots as the textbook writes them (x = 2 또는 x = 3): set membership is taught only in 고1-2,
            # and these problem types go down to 중1.
            return (r" \text{ 또는 }".join(f"{variable} = {expression}" for expression in expressions) if expressions
                    else variable + r" \in \varnothing")
        return r"\left(" + ", ".join(expressions) + r"\right)"
    if value.lstrip().startswith("{"):
        intervals = Intervals.model_validate_json(value).intervals
        pieces = []
        for interval in intervals:
            lower, upper = interval.lower, interval.upper
            if lower is None and upper is None:
                pieces.append(variable + r" \in \mathbb{R}")
            elif lower == upper:
                pieces.append(variable + " = " + sympy.latex(parse_expression(lower)))
            else:
                pieces.append(" ".join([
                    sympy.latex(parse_expression(lower)) + (r" \le" if interval.lower_closed else " <") if lower is not None else "",
                    variable,
                    (r"\le " if interval.upper_closed else "< ") + sympy.latex(parse_expression(upper)) if upper is not None else "",
                ]).strip())
        return r" \quad\text{또는}\quad ".join(pieces) if pieces else r"\varnothing"
    return open_latex(value)


def open_latex(value: str) -> str | None:
    """Written form of a formula (never simplified, so a computation is not shown as '5 = 5')."""
    try:
        return to_latex(value) if value.strip() else None
    except MathSyntaxError:
        return None


def open_answer(value: JSONValue) -> str:
    if isinstance(value, list):
        return ", ".join(open_answer(item) for item in value)
    value = value if isinstance(value, str) else json.dumps(value)
    if value.strip().lower() == "proof":
        return "증명 끝"  # the review guidance lives in the proof checklist, not in the printed answer
    return answer_math(value)


# A multiple-choice answer leads with its choice mark (② 2*sqrt(13)); the mark is text, the value after it math.
CHOICE_MARK = re.compile(r"\s*([①②③④⑤])\s*")


def answer_math(value: str) -> str:
    """An answer as printed: its formula in $...$, a choice mark kept in front as text. An answer already in $...$
    or not in the grammar (ㄱ, ㄷ) stays as written. A choice mark once kept the whole answer out of the grammar, so
    answers printed as 2*√13 and e^4/2-3/8 (2022 CSAT review, 2026-12-13)."""
    if "$" in value:
        return value
    mark = CHOICE_MARK.match(value)
    rest = value[mark.end():] if mark else value
    latex = open_latex(rest)
    if not latex:
        return value
    return f"{mark.group(1)} ${latex}$" if mark else f"${latex}$"


# Grammar-only tokens that KaTeX would print raw: a formula mixing them with LaTeX (\log(720^15,2)) is checked in its
# grammar reading, so it is shown in that reading too. Plain LaTeX such as \frac{1}{2}x stays as written.
GRAMMAR_ONLY = re.compile(r"\*|~=|<=|>=|!=|\\?\b(?:log|ln|sqrt|root|abs|diff|integrate|limit|sum)\(|\^\d{2,}")


def _unmatched_braces(text: str) -> tuple[set[int], set[int]]:
    """Positions of the closing and of the opening braces that have no partner."""
    closing, opening = set(), []
    for at, char in enumerate(text):
        if char == "{":
            opening.append(at)
        elif char == "}":
            if opening:
                opening.pop()
            else:
                closing.add(at)
    return closing, set(opening)


# A grammar function typed without its backslash, also right after a number (3sqrt(7)): KaTeX prints its letters
RAW_FUNCTION = re.compile(r"(?<![A-Za-z\\])(?:sqrt|root|abs|diff|integrate|limit)\(")


# Typed in ASCII where LaTeX has a command, or a character KaTeX refuses in a formula
RAW_TOKEN = re.compile(r"->|=>|<-|==|[~`#%&\"]")
# Names of the grammar: without a backslash KaTeX prints them as a product of their letters
RAW_WORDS = frozenset(["sqrt", "root", "abs", "log", "ln", "sin", "cos", "tan", "sec", "csc", "cot", "exp", "lim", "sum",
                       "vec", "dot", "oo", "pi", "or", "and", "not", "diff", "phi", "rho", "tau", "mu"])


def _latex_shaped(segment: str) -> bool:
    """Whether a formula is written as LaTeX throughout: braces paired, every name a command, nothing of the grammar
    left in it. KaTeX may still not know a command; it then shows the source, as it does for a teacher's own typing."""
    closing, opening = _unmatched_braces(segment)
    if closing or opening or GRAMMAR_ONLY.search(segment) or RAW_FUNCTION.search(segment) or RAW_TOKEN.search(segment):
        return False
    rest = re.sub(r"\\[A-Za-z]+", " ", re.sub(r"\\(?:text|mathrm|operatorname)\{[^{}]*\}", " ", segment))
    if re.search(r"\\(?![,;:! {}|])", rest):
        return False
    return not any(not word.isupper() and (len(word) > 3 or word.lower() in RAW_WORDS)
                   for word in re.findall(r"[A-Za-z]{2,}", rest))


def _as_written(segment: str) -> bool:
    """Whether a formula the grammar printer cannot read is LaTeX the screen and the exports print as it is written:
    what the narration checks let through unconverted (a named relation symbol, notation shown as written, figure
    notation such as a triangle or a segment), or any other formula that is LaTeX throughout."""
    return segment.strip() in BARE_OPERATOR.values() or shown_as_written(segment) or _latex_shaped(segment)


def _segment_latex(segment: str) -> str | None:
    """Display LaTeX for one $...$ of checked text, or None when no display can print it as a formula.

    The grammar printer's reading comes first. A formula it cannot read is kept as written only when that is display
    LaTeX; otherwise it is shown in the reading the checks gave it (the LaTeX reader's conversion, printed by the
    grammar printer: \\sin(A)=3sqrt(7)/8 was stored raw, 2026-11-15). A closing brace without a partner binds nothing,
    so it is dropped before giving up."""
    latex = open_latex(segment)
    if latex is None and GRAMMAR_ONLY.search(segment):
        converted = latex_to_open(segment)
        latex = open_latex(converted) if converted else None
    if latex is not None:
        return latex
    if _as_written(segment):
        return segment
    converted = latex_to_open(segment)
    latex = open_latex(converted) if converted else None
    if latex is not None:
        return latex
    closing, _opening = _unmatched_braces(segment)
    if closing:
        return _segment_latex("".join(char for at, char in enumerate(segment) if at not in closing))
    return _overlined(segment) or _primed_points(segment)


# A segment in LaTeX beside grammar in one formula ($\\overline{BO_2}=2*sqrt(2)*k$) had no reading, so the page printed
# overlineBO_2=2*√2*k (2022 CSAT review, 2026-12-13). Each segment is read as a capital the formula does not use and
# written back as it was given. An angle or triangle named by its points ($\\angle QBA=2*theta$) is read the same way:
# printed as angle QBA=2*theta in the same review.
_OVERLINE = re.compile(r"\\overline\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}|\\(?:angle|triangle)\s*[A-Z]{1,3}(?![A-Za-z])")


def _overlined(segment: str) -> str | None:
    segments = list(dict.fromkeys(match.group(0) for match in _OVERLINE.finditer(segment)))
    free = [letter for letter in "QRSTUVWXYZJKLMN" if letter not in _OVERLINE.sub("", segment)]
    if not segments or len(free) < len(segments):
        return None
    stand_in = dict(zip(segments, free, strict=False))
    plain = _OVERLINE.sub(lambda match: stand_in[match.group(0)], segment)
    latex = open_latex(plain)
    if latex is None and (converted := latex_to_open(plain)):
        latex = open_latex(converted)
    if latex is None:
        return None
    for written, letter in stand_in.items():
        latex = re.sub(rf"(?<![\\A-Za-z]){letter}(?![A-Za-z])", lambda _m, written=written: written, latex)
    return latex


# A point named with a prime (F', A'B') is no symbol of the grammar, so a formula naming one was printed as plain text
# with its grammar showing: 선분 FF'의 길이는 FF'=2c=6*sqrt(3) (QA 2027-09 v6, an ellipse's two foci). Each primed
# point is read as a capital the formula does not use and written back with its prime; capitals written together
# (FF', A'B') stay one name. A lowercase f' is a derivative the grammar already reads.
_PRIMED_POINT = re.compile(r"(?<![a-z\\])([A-Z])'")


def _primed_points(segment: str) -> str | None:
    names = sorted(set(_PRIMED_POINT.findall(segment)))
    free = [letter for letter in "QRSTUVWXYZJKLMN" if letter not in segment]
    if not names or len(free) < len(names):
        return None
    stand_in = dict(zip(names, free, strict=False))
    plain = _PRIMED_POINT.sub(lambda match: stand_in[match.group(1)], segment)
    latex = open_latex(plain)
    if latex is None:
        return None
    back = {letter: f"{name}'" for name, letter in stand_in.items()}
    for run in set(re.findall(r"(?<![A-Za-z])[A-Z]{2,}(?![A-Za-z])", plain)):
        if any(letter in back for letter in run):
            spaced = r"\s*".join(map(re.escape, run))
            named = "".join(back.get(letter) or letter for letter in run)
            latex = re.sub(rf"(?<![\\A-Za-z]){spaced}(?![A-Za-z])", lambda _m, named=named: named, latex)
    for letter, name in back.items():
        latex = re.sub(rf"(?<![\\A-Za-z']){letter}(?![A-Za-z'])", lambda _m, name=name: name, latex)
    return latex


def _formula_or_text(segment: str) -> str:
    """The segment in dollars as display LaTeX, or, when nothing can print it as a formula, as plain readable text
    without dollars: KaTeX would print raw grammar as a run of italic letters and refuse a broken command (the screen
    then shows the source in a code box), while the PDF and Word exports already fall back to this plain text."""
    latex = _segment_latex(segment)
    if latex is not None:
        return f"${latex}$"
    return plain_formula(segment)


# 점 C(3, 1): after the word 점 a capital with two coordinates names a point, while the grammar reads C(3, 1) as the
# combination 3C1 (a dist-H explanation showed ₃C₁ for the point C, 2026-10-22). The same reading is needed when the
# coordinates are not counts at all: a coordinate setup in a geometry explanation showed the point C at (8, 0) as ₈C₀
# (2026-10-30).
# The parentheses may be written as \left( … \right): a coordinate setup is often typed that way.
POINT = re.compile(r"\s*([A-Z])\s*(?:\\left)?\s*\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*(?:\\right)?\s*\)\s*")
POINT_LETTERS = frozenset("CPH")  # the letters that are also C(n,k), P(n,k), H(n,k)
# A text that names a point in this notation under another letter (D(…), A(0, 0)) reads C(17, 17) as a point too: a
# coordinate setup listed the point D and then C(17, 17), and the page printed the combination ₁₇C₁₇ (QA 2027-09 v5, 기하 30).
# N and B name distributions with two arguments (N(50, 10^2), B(100, 1/2)), so they are no evidence of points.
_NOT_POINT_EVIDENCE = POINT_LETTERS | frozenset("NB")
# A text that counts names its start and end points the same way (A(0, 0) to B(4, 3)) and still means C(7, 3) as a
# combination, so there a named point is no evidence and the reading stays what it was.
_COUNTING = re.compile(r"경우의 수|가짓수|방법|경로|조합|순열|확률")
# A $formula$ of a narration, or a $$formula$$ the model wrote as a block: either is read as one formula (the two
# dollars of a block pair with each other, as in export_document.MATH_SPAN) and written back as inline $…$.
MATH_SPAN = re.compile(r"(\$\$?)([^$]{1,400})\1")
_LEAD_MATH_SPAN = re.compile(r"(점\s*)?(\$\$?)([^$]{1,400})\2")


def _count(text: str) -> bool:
    """A combination argument: a positive whole number. Other coordinates (0, -3, 4√3, 1/2) are point notation."""
    return bool(re.fullmatch(r"\d+", text.strip())) and int(text) > 0


def _formula_markup(match: re.Match, points_named: bool = False) -> str:
    lead, segment = match.group(1) or "", match.group(3)
    point = POINT.fullmatch(segment) if lead or points_named else None
    if point is None:
        candidate = POINT.fullmatch(segment)
        if candidate and candidate.group(1) in POINT_LETTERS and not all(
                _count(part) for part in candidate.group(2, 3)):
            point = candidate
    if point:
        x, y = (open_latex(part) or part for part in point.group(2, 3))
        return f"{lead}${point.group(1)}\\left({x}, {y}\\right)$"
    return f"{lead}{_formula_or_text(segment)}"


def _names_points(text: str) -> bool:
    """Whether a formula of the text writes a point under a letter that is never a counting function."""
    return any((point := POINT.fullmatch(match.group(2))) and point.group(1) not in _NOT_POINT_EVIDENCE
               for match in MATH_SPAN.finditer(text))


def _prose_without_stray_braces(text: str) -> str:
    """Sentences outside $...$ without braces that hold nothing: an empty pair or a brace with no partner is left
    over from a formula's markup (a body ending in '.}' was stored, 2026-11-15); a set written in braces stays."""
    def clean(part: str) -> str:
        part = re.sub(r"\{\s*\}", "", part)
        closing, opening = _unmatched_braces(part)
        return "".join(char for at, char in enumerate(part) if at not in closing and at not in opening)
    parts, last = [], 0
    for match in MATH_SPAN.finditer(text):
        parts += [clean(text[last:match.start()]), match.group(0)]
        last = match.end()
    return "".join(parts) + clean(text[last:])


def narration_markup(text: str, problem_text: str = "") -> str:
    """Turn $formula$ segments (open grammar) into $LaTeX$ for inline rendering. A segment no display can print as a
    formula is shown as plain text without its dollars, never as raw grammar inside them. The result passes the same
    display rules as the page (display_text), so the screen and the printed page read alike. Given the problem text,
    point names, triangles and the counting reading come from it, as on the page; without it, from the text itself."""
    text = _prose_without_stray_braces(text)
    if problem_text:
        counting = counting_context(problem_text)
        points, triangles = point_names(problem_text), triangles_named(problem_text)
        points_named = (bool(points) or _names_points(text)) and not counting
        shown = _LEAD_MATH_SPAN.sub(lambda match: _formula_markup(match, points_named), text)
        return display_text(shown, points, triangles, counting)
    counting = bool(_COUNTING.search(text))
    points_named = _names_points(text) and not counting
    shown = _LEAD_MATH_SPAN.sub(lambda match: _formula_markup(match, points_named), text)
    return display_text(shown, point_names(shown), triangles_named(shown), counting)


def korean_or(text: str, default: str) -> str:
    """Internal engine text as a fallback label only when it is Korean prose, never English like 'Expand log2 720'
    or grammar written outside $...$ like 't<=3이면 a*r^2/4=4'."""
    words = prose(text)
    return text if (KOREAN.search(words) and not ENGLISH_WORD.search(words)
                    and not re.search(r"[=<>*^/]", words)) else default


def checked_label(text: str, seen: str, source_text: str = "") -> str | None:
    """Engine text (a step's claim, a path's name) as a label a teacher or student may read, or None.

    The model wrote it for the verifier, so nothing checked its notation. It is shown only when it passes what a
    narrated sentence must pass: Korean prose in the -다 register, formulas inside $...$ that the grammar or the
    displays can read, no number outside the problem and the steps so far (`seen`), no internal id, and every
    formula in it true by the same calculation that checks narration. It comes back as display markup."""
    from open_checks import bounded
    if not text or korean_or(text, "") != text:
        return None
    repaired: list[str] = []
    try:
        regular = normalize_prose(text.strip(), repaired)
        problems, jobs, _owners = text_problems("label", regular, seen, source_text, repaired)
        problems += register_problems("label", regular)
        if problems or re.search(r"[{}\\]", prose(regular)):
            return None
        results = bounded(jobs) if jobs else []
    except (ArithmeticError, LookupError, TypeError, ValueError, AttributeError, RecursionError):
        return None  # a label the checks cannot read is not shown
    if results is None or any(not isinstance(result, (list, tuple)) or result[0] in ("fail", "syntax")
                              for result in results):
        return None
    return narration_markup(regular)
