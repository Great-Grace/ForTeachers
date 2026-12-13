"""Display rules for stored LaTeX (deterministic, no model call).

The stored LaTeX is what the screen, the page and the render tool print, and what the model wrote is sometimes a
solver's arithmetic rather than a textbook's notation: a unit fraction kept as a product (3√7·1/8), a point named
with its coordinates read as a combination (₁₇C₁₇), a segment printed as a product of two point names (B C).
These rules rewrite only forms whose reading cannot be anything else; anything ambiguous stays as written.

The rules read only the text they are given: this module imports nothing of the server, so the exports'
shared layout and the narration markup both use it without importing each other.
"""
from __future__ import annotations

import re

from open_math import negated_terms, unit_negatives

GEOMETRY_NAMES = ("점", "선분", "삼각형", "사각형", "다각형", "사다리꼴", "평행사변형", "직사각형", "정사각형", "마름모",
                  "호", "원", "직선", "반직선", "중선", "꼭짓점", "외접원", "내접원", "둘레", "밑면", "변")
# A name the problem text gives its points: 점 A, 선분 AB, 삼각형 ABC, 호 BC, \overline{AB}, \angle ABC.
_NAMED_POINTS = re.compile(r"(?:" + "|".join(GEOMETRY_NAMES) + r")\s*\$?\s*(?:\\mathrm\{([A-Z]{1,4})\}|([A-Z](?:\s?[A-Z]){0,3}))"
                           r"|\\overline\{\s*\\mathrm\{([A-Z]{1,4})\}\s*\}"
                           r"|\\angle\s*\\mathrm\{([A-Z]{1,4})\}")
_TRIANGLE = re.compile(r"삼각형\s*\$?\s*(?:\\mathrm\{([A-Z]{3})\}|([A-Z](?:\s?[A-Z]){2}))")
_TRIANGLE_COMMAND = re.compile(r"\\triangle\s*\$?\s*(?:\{\s*\\mathrm\{([A-Z]{3})\}\s*\}|\{?([A-Z](?:\s?[A-Z]){2})\}?)")
# A text that counts names points the same way and still means C(n,k): there a named point is no evidence.
_COUNTING_CONTEXT = re.compile(r"경우의 수|가짓수|경우는|확률|조합|순열|방법의 수|나열")


def point_names(problem_text: str) -> frozenset[str]:
    """The capital letters the problem text names as points (점 A, 선분 AB, 삼각형 ABC, 호 BC).

    A text about figures also names points in a list (각각 $\\mathrm{A}$, $\\mathrm{B}$), so a letter alone in its
    own $...$ is a point there. A counting text names events the same way and keeps its own reading.
    """
    text = problem_text or ""
    letters: set[str] = set()
    for match in _NAMED_POINTS.finditer(text):
        letters.update(next(group for group in match.groups() if group).replace(" ", ""))
    if any(name in text for name in GEOMETRY_NAMES):
        for segment in re.findall(r"\$([^$]{1,40})\$", text):
            alone = re.fullmatch(r"\s*(?:\\mathrm\{([A-Z])\}|([A-Z]))\s*", segment)
            if alone:
                letters.add(next(group for group in alone.groups() if group))
    return frozenset(letters)


def counting_context(problem_text: str) -> bool:
    """Whether the problem counts (경우의 수·확률): there C(n,k) is a combination, never a point."""
    return bool(_COUNTING_CONTEXT.search(problem_text or ""))


def _protected(latex: str, pattern: str) -> tuple[str, dict[str, str]]:
    """Replace every match of `pattern` by a marker so a later substitution cannot rewrite its inside."""
    saved: dict[str, str] = {}

    def keep(match: re.Match) -> str:
        saved[f"\x00{len(saved)}\x00"] = match.group(0)
        return f"\x00{len(saved) - 1}\x00"

    return re.sub(pattern, keep, latex), saved


def _restored(latex: str, saved: dict[str, str]) -> str:
    for marker, original in saved.items():
        latex = latex.replace(marker, original)
    return latex


# A unit fraction kept as a product: 3\sqrt{7} \cdot \frac{1}{8} is one fraction \frac{3\sqrt{7}}{8}, and
# 17 \cdot \frac{1}{13} is \frac{17}{13}. Multiplying by 1/n is dividing by n, so the reading cannot change.
_FACTOR = (r"(?:-?\d+(?:\.\d+)?\s*)?"
           r"(?:\\sqrt\{[^{}]*\}|[A-Za-z]|\d+(?:\.\d+)?)(?:\s*\^\s*\{[^{}]*\})?")
# A ratio written with a slash in a formula (3/2) is the fraction it is; not an exponent's digit (s^2/4 is s² over 4,
# printed s^{2/4} in the second 2022 수능 review, 2026-12-13).
_SIMPLE_RATIO = re.compile(r"(?<![\w\\{.^_])(\d+)\s*/\s*(\d+)(?![\w/])")
_UNIT_PRODUCT = re.compile(rf"({_FACTOR})\s*\\cdot\s*\\frac\{{1\}}\{{([^{{}}]+)\}}")
# A factor of 1 is never dropped: 6 \cdot 1^{2} + 2a \cdot 1 is a substitution of x = 1 the step shows, and dropping
# `\cdot 1` printed it as 6^{2} + 2a (parent check of the paid A/B render, 2026-11-19).
# \frac{6}{\frac{3\sqrt{7}}{8}} is six divided by 3√7/8: one fraction \frac{6 \cdot 8}{3\sqrt{7}}, 6·8 over 3√7.
_GROUP = r"((?:[^{}]|\{[^{}]*\})*)"  # one level of braces inside a part (3 \sqrt{7})
_OVER_FRACTION = re.compile(r"\\frac\{" + _GROUP + r"\}\{\\frac\{" + _GROUP + r"\}\{" + _GROUP + r"\}\}")
_FRACTION_OVER = re.compile(r"\\frac\{\\frac\{" + _GROUP + r"\}\{" + _GROUP + r"\}\}\{" + _GROUP + r"\}")
_INTEGER = re.compile(r"(-?\d+)")
# A reduced coefficient left as a product of two whole numbers in a denominator (13 \cdot 2) is their product.
_INTEGER_PRODUCT = re.compile(r"(\\frac\{[^{}]*\}\{)(\d{1,3})\s*\\cdot\s*(\d{1,3})(\})")


def _unit_product(match: re.Match) -> str:
    """`a · 1/n` as `a/n`, except a whole number n divides (2 · 1/2 stays: the step computes it, \\frac{2}{2} hides that).

    The factor must open a term: after a command or a letter it is the tail of something else (\\pi read as \\p·i
    printed `\\p\\frac{i}{2}`, and \\sin x · 1/2 read as \\sin(x/2)), so the product stays as written."""
    before = match.string[:match.start()].rstrip()
    if before and not _TERM_OPENS.search(before):
        return match.group(0)
    factor, denominator = match.group(1).strip(), match.group(2).strip()
    if _INTEGER.fullmatch(factor) and _INTEGER.fullmatch(denominator) and int(denominator) \
            and int(factor) % int(denominator) == 0:
        return match.group(0)
    return rf"\frac{{{match.group(1)}}}{{{match.group(2)}}}"


# What a multiplicative term can follow: the start of a group, a relation, a sign, a comma or another product.
_TERM_OPENS = re.compile(r"(?:[{(\[=+\-,<>:]|\\cdot|\\times|\\left\(|\\left\[|\\le|\\ge|\\leq|\\geq|\\ne|\\neq)$")


def _is_term(part: str) -> bool:
    """Whether a part of a fraction is one term (no + or binary - outside its own groups, no fraction inside):
    folding `a·b` over `c` without parentheses is only the same number when every part is one term."""
    text = part.strip()
    if not text or "\\frac" in text:
        return False
    text = text[1:].lstrip() if text[0] in "+-" else text
    depth = 0
    for index, char in enumerate(text):
        if char in "{([":
            depth += 1
        elif char in "})]":
            depth -= 1
        elif depth == 0 and (char in "+-" or text.startswith("\\pm", index)):
            return False
    return True


def _fold(match: re.Match, top: str, times: str, bottom: str) -> str:
    folded = _folded(top, times, bottom)
    return match.group(0) if folded is None else folded


def _fractions(latex: str) -> str:
    for _ in range(3):  # innermost first
        latex = _UNIT_PRODUCT.sub(_unit_product, latex)
        latex = _OVER_FRACTION.sub(lambda m: _fold(m, m.group(1), m.group(3), m.group(2)), latex)
        latex = _FRACTION_OVER.sub(lambda m: _fold(m, m.group(1), "1", f"{m.group(2)} \\cdot {m.group(3)}"), latex)
        latex = _SIMPLE_RATIO.sub(lambda m: rf"\frac{{{m.group(1)}}}{{{m.group(2)}}}", latex)
        latex = _INTEGER_PRODUCT.sub(lambda m: f"{m.group(1)}{int(m.group(2)) * int(m.group(3))}{m.group(4)}", latex)
    return latex


def _folded(top: str, times: str, bottom: str) -> str | None:
    """`top · times` over `bottom` as one fraction; None when the fold would change or hide the number (a part that
    is a sum needs parentheses the fold does not write, and a whole quotient would print as \\frac{64}{1} in place
    of the computation). Whole coefficients are not divided out: 6 over 3√7·1/8 prints as 6·8 over 3√7, since the
    step goes on to 16/√7 itself and the divided form printed `2R = 16/√7 = 16/√7` (QA 2027-09 v6, 공통 12)."""
    parts = (top, times, *bottom.split(" \\cdot ")) if "\\cdot" in bottom else (top, times, bottom)
    if not all(_is_term(part) for part in parts):
        return None
    product = top if times.strip() == "1" else f"{top} \\cdot {times}"
    return None if bottom.strip() == "1" else rf"\frac{{{product}}}{{{bottom}}}"


# A segment named by two points prints as a product of the names (B C = 6 read as B times C): \overline{BC}.
_POINT_PAIR = re.compile(r"(?<![A-Za-z\\\x00])([A-Z])(?:\s|\\,|\\ )+(?:(?:\\cdot)\s*)?([A-Z])(?![A-Za-z])")
_POINT_RUN = re.compile(r"(?<![A-Za-z\\\x00])[A-Z](?:(?:\s|\\,|\\ )+[A-Z]){2,}(?![A-Za-z])")
# Names already written in display notation, and a trailing count the model appended to a case ((…)=…, 1).
# Also left alone: the letters an angle or a triangle sign names (\angle ABC), the inside of a vector, arc or other
# accent (\overrightarrow{AB} is a vector, never a length), and every sub- or superscript (S_{ABC}, x_A).
_PROTECT = (r"\\mathrm\{[^{}]*\}|\\overline\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|\\triangle\s*\{?[A-Z]{3}\}?|\\text\{[^{}]*\}"
            r"|\\angle\s*\{?[A-Z]{1,3}\}?"
            r"|\\(?:overrightarrow|overleftarrow|vec|widehat|wideparen|overarc|hat|tilde|underline|overset|stackrel)"
            r"\s*\{[^{}]*\}"
            r"|[_^]\s*(?:\{[^{}]*\}|[A-Za-z0-9])")
# \angle A B C and \triangle A B C name one angle and one triangle: their letters are written together first.
_SIGN_RUN = re.compile(r"\\(angle|triangle)\s*((?:[A-Z](?:\s|\\,|\\ )*){1,3})(?![A-Za-z])")
_TRAILING_COUNT = re.compile(r",\s*(\d+)\s*$")


def _signed_runs(latex: str) -> str:
    return _SIGN_RUN.sub(lambda m: rf"\{m.group(1)} " + re.sub(r"[^A-Z]", "", m.group(2))
                         + (" " if m.group(2).rstrip() != m.group(2) else ""), latex)


# A chain that now states one value twice (… = 16/√7 = 16/√7 after the fraction rules) states it once.
def _one_side(latex: str) -> str:
    sides = latex.split(" = ")
    kept = [sides[0]]
    for side in sides[1:]:
        if side != kept[-1]:
            kept.append(side)
    return " = ".join(kept)


def _trailing_count(latex: str) -> str:
    r"""A bare count after a case identification (\left( a, b, c, d\right) = \left( 1, 1, 1, 11\right), 1) is no
    formula: the sentence says the count, the display drops it. A list (x = 1, 2) ends in a value, not a ')'."""
    match = _TRAILING_COUNT.search(latex)
    if match and "=" in latex[:match.start()] and latex[:match.start()].rstrip().endswith(")"):
        return latex[:match.start()]
    return latex


def _segments(latex: str, points: frozenset[str]) -> str:
    protected, saved = _protected(latex, _PROTECT)

    def run(match: re.Match) -> str:
        # Three or more point names in a row name one figure (삼각형 B C D, 평면 A B C, 각 A P G): written together,
        # never a segment and a letter (\overline{BC} D). Letters that are not all points stay as written.
        letters = re.sub(r"[^A-Z]", "", match.group(0))
        if all(letter in points for letter in letters):
            return letters
        marker = f"\x00{len(saved)}\x00"
        saved[marker] = match.group(0)
        return marker

    def segment(match: re.Match) -> str:
        first, second = match.group(1), match.group(2)
        return rf"\overline{{{first}{second}}}" if first in points and second in points else match.group(0)

    protected = _POINT_RUN.sub(run, protected)
    return _restored(_POINT_PAIR.sub(segment, protected), saved)


def _triangles(latex: str, points: frozenset[str], triangles: frozenset[str]) -> str:
    """three point names in a row are the triangle the problem text names with those letters (C D B = … area)."""
    if not triangles:
        return latex
    protected, saved = _protected(latex, _PROTECT)
    run = re.compile(r"(?<![A-Za-z\\{\x00])([A-Z])(?:\s|\\,|\\ )+([A-Z])(?:\s|\\,|\\ )+([A-Z])(?![A-Za-z])")

    def triangle(match: re.Match) -> str:
        letters = "".join(match.groups())
        if letters in triangles and all(letter in points for letter in letters):
            return rf"\triangle {letters}"
        return match.group(0)

    return _restored(run.sub(triangle, protected), saved)


_TRIG_FOLD = (
    # \sin{\left(BCD \right)} names the angle BCD: \sin \angle BCD (a product of three lengths before).
    (re.compile(r"\\(sin|cos|tan)\s*\{\s*\\left\(\s*([A-Z]{3})\s*\\right\)\s*\}"),
     lambda m, points: rf"\{m.group(1)} \angle {m.group(2)}" if all(c in points for c in m.group(2)) else m.group(0)),
    (re.compile(r"\\(sin|cos|tan)\s*\{?\s*\\left\(\s*([A-Z])\s*\\right\)\s*\}?"),
     lambda m, points: rf"\{m.group(1)} {m.group(2)}" if m.group(2) in points else m.group(0)),
    # sin(A) and \sin {A} of one point name: \sin A, as a textbook writes it.
    (re.compile(r"\\(sin|cos|tan)\s*\(\s*([A-Z])\s*\)"),
     lambda m, points: rf"\{m.group(1)} {m.group(2)}" if m.group(2) in points else m.group(0)),
    (re.compile(r"\\(sin|cos|tan)\s*\{\s*([A-Z])\s*\}"),
     lambda m, points: rf"\{m.group(1)} {m.group(2)}" if m.group(2) in points else m.group(0)),
    # sin(BCD) typed in LaTeX by the model names the angle too.
    (re.compile(r"\\(sin|cos|tan)\s*\(\s*([A-Z]{3})\s*\)"),
     lambda m, points: rf"\{m.group(1)} \angle {m.group(2)}" if all(c in points for c in m.group(2)) else m.group(0)),
)
# A combination printed where the problem text names that letter as a point: ₁₇C₁₇ is the point C(17, 17).
_COMBINATION = re.compile(r"\{\}_\{(\d+)\}\s*\\mathrm\{([CPH])\}_\{(\d+)\}")


def display_latex(latex: str, points: frozenset[str] = frozenset(), triangles: frozenset[str] = frozenset(),
                  counting: bool = False) -> str:
    """Stored LaTeX as a textbook prints it. Only forms with one reading are rewritten; the rest stays as written."""
    if not latex:
        return latex
    out = _one_side(negated_terms(unit_negatives(_trailing_count(_fractions(latex)))))
    if points and not counting:
        out = _signed_runs(out)
        out = _triangles(out, points, triangles)
        out = _segments(out, points)
        for pattern, rewrite in _TRIG_FOLD:
            out = pattern.sub(lambda m, rewrite=rewrite: rewrite(m, points), out)
        out = _COMBINATION.sub(lambda m: rf"\mathrm{{{m.group(2)}}}\left({m.group(1)}, {m.group(3)}\right)"
                               if m.group(2) in points else m.group(0), out)
    return out


def triangles_named(problem_text: str) -> frozenset[str]:
    """The triangles the problem text names by their points (삼각형 ABC)."""
    found = set()
    for match in _TRIANGLE.finditer(problem_text or ""):
        found.add(next(group for group in match.groups() if group).replace(" ", ""))
    for match in _TRIANGLE_COMMAND.finditer(problem_text or ""):
        found.add(next(group for group in match.groups() if group).replace(" ", ""))
    return frozenset(found)


def _unmatched_closing(prose: str, depth: int = 0) -> tuple[str, int]:
    """A closing parenthesis the sentence never opened (a body ended in '.}') held nothing: dropped.

    `depth` carries the open parentheses of the prose before this piece across a $...$ between them, so
    (삼각형 $ABC$의 넓이) keeps its pair when the formula splits the sentence."""
    out = []
    for char in prose:
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                continue
            depth -= 1
        out.append(char)
    return "".join(out), depth


def display_text(text: str, points: frozenset[str] = frozenset(), triangles: frozenset[str] = frozenset(),
                 counting: bool = False) -> str:
    """A stored sentence as the page prints it: its formulas by `display_latex`, its prose without a stray ')'.

    Only the inside of $...$ is formula LaTeX here (the stored narration is already LaTeX), and prose is left
    word for word apart from a closing parenthesis that pairs with nothing.
    """
    if not isinstance(text, str):
        return text
    parts = re.split(r"(\$[^$]{1,400}\$)", text)
    depth = 0
    for index, part in enumerate(parts):
        if index % 2:
            inner = part[1:-1]
            pair = _NAMED_FIGURE.fullmatch(inner.strip())
            letters = re.sub(r"[^A-Z]", "", inner)
            if pair and _FIGURE_WORD.search(parts[index - 1]) and all(c in points for c in letters):
                # 선분 PQ, 직선 QP, 삼각형 BCD, 각 BCD: the word names the figure, so the letters print together with
                # no bar or sign (각 $BCD$ printed as 각 △BCD when a sentence also named the triangle BCD).
                parts[index] = f"${letters}$"
                continue
            parts[index] = f"${display_latex(inner, points, triangles, counting)}$"
        else:
            parts[index], depth = _unmatched_closing(part, depth)
    return "".join(parts)


_NAMED_FIGURE = re.compile(r"[A-Z](?:(?:\s|\\,|\\ )*[A-Z]){1,3}")
_FIGURE_WORD = re.compile(r"(?:삼각형|사각형|(?<![가-힣])(?:선분|직선|반직선|각|평면|호))\s*$")


FALLBACK_SYMBOLS = {
    r"\mathbb{R}": "ℝ", r"\mathbb{N}": "ℕ", r"\mathbb{Z}": "ℤ", r"\mathbb{Q}": "ℚ", r"\mathbb{C}": "ℂ",
    r"\notin": "∉", r"\in": "∈", r"\varnothing": "∅", r"\emptyset": "∅", r"\cup": "∪", r"\cap": "∩",
    r"\leq": "≤", r"\le": "≤", r"\geq": "≥", r"\ge": "≥", r"\neq": "≠", r"\ne": "≠", r"\infty": "∞",
    r"\pi": "π", r"\cdot": "·", r"\times": "×", r"\pm": "±", r"\quad": " ", r"\left": "", r"\right": "",
}


def unboxed(latex: str) -> str:
    """The formula without its \\boxed frames, the content kept: a converter with no frame of its own (한글's equation
    editor, the plain-text fallback) prints the blank of a recognised problem as (가), not as the command's name."""
    out, at = [], 0
    while (start := latex.find("\\boxed{", at)) >= 0:
        depth, end = 0, start + len("\\boxed")
        for end in range(start + len("\\boxed"), len(latex)):
            depth += (latex[end] == "{") - (latex[end] == "}")
            if depth == 0:
                break
        if depth != 0:  # no closing brace: left as written
            break
        out.append(latex[at:start] + latex[start + len("\\boxed"):end + 1])
        at = end + 1
    return "".join(out) + latex[at:]


def plain_formula(latex: str) -> str:
    """Readable Unicode for a formula no equation converter accepted (for example x \\in \\mathbb{R})."""
    text = re.sub(r"\\text\{([^}]*)\}", r"\1", unboxed(latex))
    text = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", text)
    for command, symbol in sorted(FALLBACK_SYMBOLS.items(), key=lambda pair: -len(pair[0])):
        text = text.replace(command, symbol)
    text = re.sub(r"\\([A-Za-z]+)", r"\1", text).replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", text).strip()
