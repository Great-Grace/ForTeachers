"""Checks on the prose and notation of a written explanation: formulas in $...$, numbers, register, display notation.

These read text only. No stage of the pipeline is imported here, so every stage (narration, block revision, labels
shown by the server) can use them without depending on another stage.
"""
from __future__ import annotations

import re

from latex_input import latex_to_open
from open_math import OPEN_GRAMMAR, MathSyntaxError, parse_statement

MATH_SEGMENT = re.compile(r"\$([^$]{1,400})\$")
NARRATION_MATH = ("Write every formula inside $...$ in this grammar (it is verified and rendered): " + OPEN_GRAMMAR
                  + " Each $...$ holds one complete expression or relation, never a fragment such as $>0$ or $x=$;"
                  " say partial relations in words (0보다 크다)."
                  " A formula inside a sentence has its dollars too, however short ($a=3$이므로, $x>0$에서)."
                  " Only notation the grammar has no words for is written as plain LaTeX inside $...$: events"
                  r" ($P(A\cap B)$, $P(B\mid A)$), a figure named by its points ($ABCD$), a rate ($\frac{dy}{dx}$),"
                  r" a list with $\dots$, a percent ($95\%$), an interval ($[t, t+2]$), a sample mean ($\bar{X}$),"
                  r" a limit's approach ($x\to 0+$). Such notation is shown as written and not computed, so every"
                  " number in it must come from problem_text or the steps so far; a computation stays in the grammar."
                  r" One $...$ is all grammar or all LaTeX, never a mix; a point named C, P or H is"
                  r" $\mathrm{P}(1, 2)$."
                  " Numbers in plain prose must come from problem_text or the steps so far.")
# A relation operator at either end means the formula is a fragment of a relation.
FRAGMENT = re.compile(r"^\s*(?:<=|>=|!=|[<>=≤≥≠])|(?:<=|>=|!=|[<>=≤≥≠+\-*/^])\s*$")
# A relation symbol named on its own (부등호 $\le$ 를 쓴다) is a mention, not a fragment of a relation
BARE_OPERATOR = {"<=": r"\le", ">=": r"\ge", "!=": r"\ne", "≤": r"\le", "≥": r"\ge", "≠": r"\ne", "<": "<", ">": ">",
                 "=": "=", r"\le": r"\le", r"\ge": r"\ge", r"\ne": r"\ne", r"\lt": "<", r"\gt": ">", r"\leq": r"\le",
                 r"\geq": r"\ge", r"\neq": r"\ne"}
# Geometry and derivative notation the grammar has no words for; shown as written, not auto-checked (like verbal
# reasoning), so an explanation of a figure is not rejected for naming a right angle
DISPLAY_ONLY = re.compile(r"\\(?:perp|parallel|angle|triangle|overline|overrightarrow|vec|cong|sim|equiv|square|circ|"
                          r"degree)\b|[∠⊥△∥≡°□]|[A-Za-z]'")
# x \to 0+ names the side a limit is taken from: the sign at its end is no unfinished sum
_APPROACH = re.compile(r"(?:\\to(?![A-Za-z])|→)\s*[^\s$]{1,12}[+\-]\s*$")
# Spacing commands change nothing a check reads: $[t,\,t+2]$ is $[t, t+2]$
_SPACING = re.compile(r"(?<!\\)\\[,;:!]")
# A bare % inside dollars starts a LaTeX comment on screen; the percent sign is \%
_BARE_PERCENT = re.compile(r"(?<!\\)%")
SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_SUPERSCRIPT_TOKEN = re.compile(r"(\([^()$]*\)|[A-Za-z]\w*|\d+(?:\.\d+)?)([⁰¹²³⁴⁵⁶⁷⁸⁹]+)")
UNITS = ("mm", "cm", "km", "m")


# Formula characters a model leaves in a sentence without dollars (k=3이 되어, m>0이므로, QR+RS=QS에 대입). A run of
# them holding a formula symbol is the formula the sentence states, so it is put in dollars and checked like any other.
_RUN = "A-Za-z0-9=<>≤≥≠^*/+\\-().,'_|√θφϕαβγωπ∠·×÷"
_OPERATOR = "=<>≤≥≠+\\-*/·×÷"
_BARE_FUNCTION = "".join(rf"|(?<=(?<![A-Za-z]){name}) (?=[A-Za-zθφϕαβγω(])" for name in ("ln", "log", "sin", "cos", "tan"))
_BARE_RUN = re.compile(rf"(?:\$[^$]{{1,400}}\$|[{_RUN}])(?:\$[^$]{{1,400}}\$|[{_RUN}]"
                       rf"|(?<=[{_RUN}$]) (?=[{_OPERATOR}] [{_RUN}$])|(?<=[{_RUN}$] [{_OPERATOR}]) (?=[{_RUN}$])"
                       rf"{_BARE_FUNCTION})*")
_SYMBOLS = re.compile(r"[=<>≤≥^*]|(?<!cm)(?<!km)(?<!mm)(?<!m)[²³]|"
                      r"\b(?:sqrt|root|log|ln|exp|sin|cos|tan|diff|integrate|limit|sum)\(")
_RAW_OPERATOR = re.compile(r"(?<=[0-9A-Za-z)])\s*([+/])\s*(?=[0-9A-Za-z(])")
_UNIT_RUN = re.compile(r"\d*(?:\.\d+)?(?:mm|cm|km|m|kg|g|L|mL)(?:\^[23])?(?:/[A-Za-z]+)?")
_TEX_GREEK = {"theta": r"\theta", "alpha": r"\alpha", "beta": r"\beta", "gamma": r"\gamma", "phi": r"\phi",
              "omega": r"\omega", "lam": r"\lambda", "mu": r"\mu", "sigma": r"\sigma", "rho": r"\rho", "tau": r"\tau",
              "θ": r"\theta", "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "φ": r"\phi", "ϕ": r"\phi", "ω": r"\omega",
              "λ": r"\lambda", "μ": r"\mu", "σ": r"\sigma", "ρ": r"\rho", "τ": r"\tau"}
_TEX_FUNCTIONS = ("sin", "cos", "tan", "sec", "csc", "cot", "ln", "log", "lim")
# Signs typed as characters where the display has a command, in a formula neither reader can read
_TEX_SIGNS = {"π": r"\pi", "→": r"\to", "∈": r"\in", "∞": r"\infty", "≤": r"\le", "≥": r"\ge", "≠": r"\ne"}
_SIMPLE_ROOT = re.compile(r"(?<![A-Za-z\\])sqrt\(([^(),$]+)\)")
_VARIABLE = r"(?:[A-Za-z]|\\?(?:" + "|".join(name for name in _TEX_GREEK if name.isascii()) + r")|[θφϕαβγω])"
# dy/dx read as a product printed as (dy/d)x; the quotient of differentials is written as the fraction it is
_LEIBNIZ = re.compile(rf"(?<![A-Za-z\\])d({_VARIABLE})\s*/\s*d({_VARIABLE})(?![A-Za-z])")
_NAME_WORD = re.compile(r"(?<![A-Za-z\\])(" + "|".join(sorted((n for n in _TEX_GREEK if n.isascii()), key=len, reverse=True))
                        + "|" + "|".join(_TEX_FUNCTIONS) + r")(?![A-Za-z])|([θφϕαβγωλμσρτ])")


def _prose_symbols(prose: str) -> set[str]:
    return set(_SYMBOLS.findall(prose)) | set(_RAW_OPERATOR.findall(prose))


def _run_pieces(run: str) -> list[tuple[int, int]]:
    """Spans of a run between its top-level commas and sentence periods (a decimal point stays)."""
    spans, depth, start, at = [], 0, 0, 0
    while at < len(run):
        char = run[at]
        if char == "$":
            at = run.index("$", at + 1)
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif (char == "," and depth == 0) or (char == "." and not (
                0 < at < len(run) - 1 and run[at - 1].isdigit() and run[at + 1].isdigit())):
            spans.append((start, at))
            start = at + 1
        at += 1
    spans.append((start, len(run)))
    return spans


def _trimmed(piece: str) -> tuple[int, int] | None:
    """The span of a piece without the sentence's own parentheses around it; None when its parentheses do not pair."""
    start, end = 0, len(piece)
    while start < end and piece[start] == " ":
        start += 1
    while end > start and piece[end - 1] == " ":
        end -= 1
    for _ in range(8):
        if start >= end:
            return None
        bare = MATH_SEGMENT.sub("", piece[start:end])
        excess = bare.count("(") - bare.count(")")
        if excess == 0:
            depth = 0
            for char in bare:
                depth += (char == "(") - (char == ")")
                if depth < 0:
                    return None
            return start, end
        if excess < 0 and piece[end - 1] == ")":
            end -= 1
        elif excess > 0 and piece[start] == "(":
            start += 1
        elif excess > 0 and piece[end - 1] == "(":
            end -= 1
        else:
            return None
    return None


def wrap_bare_formulas(text: str, repaired: list[str] | None = None) -> str:
    """A formula written in a sentence without dollars is put in dollars, joined with a $...$ it touches (s=$2$ is
    $s=2$). Nothing is added or dropped, so the sentence reads the same; the formula is then checked as written."""
    out, last = [], 0
    for match in _BARE_RUN.finditer(text):
        run = match.group(0)
        for low, high in _run_pieces(run):
            span = _trimmed(run[low:high])
            if span is None:
                continue
            piece = run[low + span[0]:low + span[1]]
            bare = MATH_SEGMENT.sub(" ", piece)
            merged = MATH_SEGMENT.sub(r"\1", piece).strip()
            if not _prose_symbols(bare) or _UNIT_RUN.fullmatch(merged) or not 0 < len(merged) <= 400:
                continue
            begin = match.start() + low + span[0]
            out.append(text[last:begin] + f"${merged}$")
            last = begin + len(piece)
            if repaired is not None:
                repaired.append(merged)
    return "".join(out) + text[last:]


def _in_grammar(segment: str) -> bool:
    try:
        parse_statement(segment, evaluate=False)
        return True
    except MathSyntaxError:
        return False


def _as_latex(inner: str) -> str:
    r"""A $...$ made displayable as written: dy/dx becomes \frac{dy}{dx}, and in a formula the grammar and the LaTeX
    reader both cannot read, the grammar's own names become their LaTeX commands (tan^2(theta) -> \tan^2(\theta))."""

    def variable(name: str) -> str:
        return _TEX_GREEK.get(name.lstrip("\\"), name)
    inner = _LEIBNIZ.sub(lambda m: rf"\frac{{d{variable(m.group(1))}}}{{d{variable(m.group(2))}}}", inner)
    if _in_grammar(inner) or latex_to_open(inner, subscripts=True) is not None:
        return inner
    written = _NAME_WORD.sub(lambda m: _TEX_GREEK.get(m.group(1) or m.group(2), "\\" + (m.group(1) or "")), inner)
    written = _SIMPLE_ROOT.sub(r"\\sqrt{\1}", written)
    for char, command in _TEX_SIGNS.items():
        written = re.sub(re.escape(char) + r"(?=[A-Za-z])", command.replace("\\", "\\\\") + " ", written).replace(char, command)
    # Kept only when it now prints as written: a formula still unreadable is reported as the writer wrote it, not
    # with a \theta the writer never typed (2022 수능 dogfood, 2026-12-13)
    return written if shown_as_written(written) or DISPLAY_ONLY.search(written) else inner


def normalize_prose(text: str, repaired: list[str] | None = None, plain: bool = True) -> str:
    r"""Model habits made regular before checking: x² in prose becomes $x^2$ (a unit such as cm² stays as text), a
    bare operator in dollars becomes its LaTeX name ($<=$ -> $\le$), a formula left in the sentence gets its dollars
    (k=3이 되어 -> $k=3$이 되어; each one is appended to `repaired`), and notation the grammar cannot read is written
    as the LaTeX it is shown in. `plain` rewrites a polite -니다 ending as -다 (the default register)."""
    if not isinstance(text, str):
        return text
    parts = re.split(r"(\$[^$]{1,400}\$)", text)
    for index, part in enumerate(parts):
        if index % 2:  # a $...$ segment
            inner = part[1:-1].strip()
            if inner in BARE_OPERATOR:
                parts[index] = f"${BARE_OPERATOR[inner]}$"
            else:
                parts[index] = "$" + _BARE_PERCENT.sub(r"\\%", _SPACING.sub(" ", part[1:-1])) + "$"
            continue
        parts[index] = _SUPERSCRIPT_TOKEN.sub(
            lambda m: m.group(0) if m.group(1) in UNITS else f"${m.group(1)}^{m.group(2).translate(SUPERSCRIPTS)}$", part)
    parts = re.split(r"(\$[^$]{1,400}\$)", wrap_bare_formulas("".join(parts), repaired))
    for index in range(1, len(parts), 2):
        inner = parts[index][1:-1]
        if inner.strip() not in BARE_OPERATOR.values():
            parts[index] = f"${_as_latex(inner)}$"
    return plain_register("".join(parts)) if plain else "".join(parts)


# The polite -니다 ending at the end of a sentence, rewritten in the plain -다 register the explanation uses: it was
# 4 of 38 narration rejections in the 2027 수능 round, each costing a whole narration call to fix one word.
_POLITE_END = re.compile(r"([가-힣]+)니다(?=\s*(?:[.!?\n\r]|$))")
_STATIVE = frozenset("있없같작많높낮넓좁옳적좋싫짧깊얕크길멀")  # 있습니다 -> 있다, not 있는다
_IRREGULAR_POLITE = {"아닙": "아니다", "큽": "크다", "깁": "길다", "멉": "멀다", "입": "이다"}


def _jong(syllable: str) -> int:
    return (ord(syllable) - 0xAC00) % 28 if "가" <= syllable <= "힣" else -1


def _plain(stem: str) -> str | None:
    """The plain -다 form of a word whose polite form is stem + 니다 (구합 -> 구한다, 있습 -> 있다, 값입 -> 값이다)."""
    last = stem[-1]
    if stem.endswith("습") and len(stem) > 1:
        before = stem[-2]
        if before in _STATIVE or before in "았었였했겠렀웠":
            return stem[:-1] + "다"
        return stem[:-1] + "는다"  # 얻습니다 -> 얻는다
    for tail, plain in _IRREGULAR_POLITE.items():
        if stem.endswith(tail):  # 입 is the copula after a noun or a formula: $x=1$입니다 -> $x=1$이다
            return stem[:-len(tail)] + plain
    if _jong(last) == 17:  # ㅂ: 합 -> 한, 됩 -> 된
        return stem[:-1] + chr(ord(last) - 17 + 4) + "다"
    return None


def plain_register(text: str) -> str:
    if not isinstance(text, str) or "니다" not in text:
        return text
    parts = re.split(r"(\$[^$]{1,400}\$)", text)
    for index in range(0, len(parts), 2):
        parts[index] = _POLITE_END.sub(lambda m: _plain(m.group(1)) or m.group(0), parts[index])
    return "".join(parts)


def checkable(segment: str) -> str:
    """The formula to check: as written when it is in the grammar, else its LaTeX conversion if one exists.

    Models often write $x\\ge 0$ or $\\sqrt{x^2}=|x|$ inside dollars. Display keeps the LaTeX as written; the check
    reads the same formula in the grammar, so it is exactly as strict as a formula written in the grammar.
    """
    try:
        parse_statement(segment, evaluate=False)
        return segment
    except MathSyntaxError:
        # An upright name is the name: a paper prints \mathrm{P}(A) and the explanation copies it (QA 2026-11-15)
        plain = _UPRIGHT.sub(r"\1", segment)
        converted = latex_to_open(plain, subscripts=True)
        return converted if converted else segment


_UPRIGHT = re.compile(r"\\(?:mathrm|operatorname)\{([A-Za-z]{1,4})\}")


# LaTeX that KaTeX on screen and Pandoc in the PDF and Word exports both print: notation for what the grammar has no
# reading for (events, figures named by their points, differentials, a list with an ellipsis, a bare function name)
_SHOWN_COMMANDS = frozenset(
    ["mathrm", "sum", "lim", "to", "int", "infty", "overline", "vec", "cap", "cup", "mid", "dots", "cdots", "ldots", "sin", "cos", "tan", "sec", "csc", "cot", "ln", "log", "theta", "alpha", "beta", "gamma", "phi", "omega", "lambda", "mu", "sigma", "rho", "tau", "pi", "pm", "mp", "sqrt", "frac", "dfrac", "tfrac", "le", "leq", "ge", "geq", "ne", "neq", "cdot", "times", "div", "left", "right", "in", "bar"])
# Printed raw by KaTeX: grammar-only operators, arrows typed in ASCII, a two-digit script without braces
_SHOWN_RAW = re.compile(r"[*~`#%&\"]|\\(?![A-Za-z])|<=|>=|!=|==|->|=>|<-|[\^_]\d{2,}|[^\x00-\x7f]")
_WORDS = frozenset(["sin", "cos", "tan", "sec", "csc", "cot", "log", "ln", "exp", "lim", "sum", "abs", "vec", "dot", "gcd", "lcm", "max", "min", "mod", "and", "or", "not", "the", "phi", "rho", "tau", "mu", "pi", "oo", "lam", "for", "if"])
_RELATION = re.compile(r"\\(?:leq?|geq?|neq?)(?![A-Za-z])|[=<>]")
_RELATION_NAMES = {r"\le": "<=", r"\leq": "<=", r"\ge": ">=", r"\geq": ">=", r"\ne": "!=", r"\neq": "!="}


def shown_as_written(segment: str) -> bool:
    """Whether a formula outside the grammar is LaTeX every display prints the way it is written."""
    segment = segment.replace(r"\%", " ")  # a percent sign prints as one
    if _SHOWN_RAW.search(segment) or not segment.strip():
        return False
    if any(command not in _SHOWN_COMMANDS for command in re.findall(r"\\([A-Za-z]+)", segment)):
        return False
    rest = re.sub(r"\\[A-Za-z]+", " ", segment)
    if re.search(r"[^A-Za-z0-9\s+\-/=<>^_(){}\[\]|,.:'!]", rest):
        return False
    for word in re.findall(r"[A-Za-z]{2,}", rest):
        if not word.isupper() and (len(word) > 3 or word.lower() in _WORDS):
            return False  # a word typed without its backslash prints as a product of its letters
    for pair in ("()", "{}", "[]"):
        depth = 0
        for char in rest:
            depth += (char == pair[0]) - (char == pair[1])
            if depth < 0:
                return False
        if depth:
            return False
    return True


def _sides(segment: str) -> list[list[tuple[str, str]]]:
    """A formula cut at its top-level commas, each part as (side, relation that follows it)."""
    groups, sides, depth, start, at = [], [], 0, 0, 0
    while at < len(segment):
        char = segment[at]
        relation = _RELATION.match(segment, at) if depth == 0 else None
        if char in "({[":
            depth += 1
        elif char in ")}]":
            depth -= 1
        elif relation:
            sides.append((segment[start:at], _RELATION_NAMES.get(relation.group(0), relation.group(0))))
            at = start = relation.end()
            continue
        elif char == "," and depth == 0:
            groups.append([*sides, (segment[start:at], "")])
            sides, start = [], at + 1
        at += 1
    groups.append([*sides, (segment[start:], "")])
    return groups


def _readable(side: str) -> str | None:
    """The side in the grammar when it is plain arithmetic the checks can read."""
    formula = checkable(side.strip()) if side.strip() else ""
    try:
        statement = parse_statement(formula, evaluate=False)
    except (MathSyntaxError, ValueError, TypeError):
        return None
    return formula if len(statement.clauses) == 1 and not statement.clauses[0].ops else None


def notation_jobs(segment: str) -> list[str]:
    r"""The relations inside display notation that are plain arithmetic: in $P(A\cap B)=\frac{1}{2}\times\frac{1}{3}
    =\frac{1}{6}$ the event is shown as written and the product is checked."""
    statements = []
    for group in _sides(segment):
        chain: list[str] = []
        for side, relation in group:
            formula = _readable(side)
            if formula is None:
                if len(chain) > 2:
                    statements.append(" ".join(chain[:-1]))
                chain = []
                continue
            chain += [f"({formula})", relation]
        if len(chain) > 2:
            statements.append(" ".join(chain[:-1]))
    return statements


def _rounded_values(texts: list[str]) -> set[str]:
    """Every value without letters that a formula in the texts computes, written at one to three decimals."""
    segments: list[str] = []
    for text in texts:
        found = MATH_SEGMENT.findall(text or "")
        segments.extend(found if found else [part for part in re.split(r"[,;\s]+(?=[^,;\s]*=)", text or "")])
    out: set[str] = set()
    for segment in segments[:60]:
        try:
            statement = parse_statement(checkable(segment), evaluate=False)
        except (MathSyntaxError, ValueError, TypeError):
            continue
        for clause in statement.clauses:
            for operand in clause.operands:
                try:
                    if getattr(operand, "free_symbols", {1}):
                        continue
                    value = float(operand.evalf())
                except (TypeError, ValueError, AttributeError):
                    continue
                if abs(value) < 1e6:
                    out.update(f"{abs(value):.{d}f}" for d in (1, 2, 3))
    return out


DEGREES = re.compile(r"(\d+(?:\.\d+)?)\s*(?:°|\^\\circ|\^\{\\circ\})")


def angle_closure(text: str) -> set[str]:
    """The angles a sentence may name without a formula, given the angles stated: what is left of a right angle, a
    straight angle or a triangle (∠A = 60° and a right angle at H make ∠C = 30°; live run K, 2026-12-06)."""
    angles = {float(a) for a in DEGREES.findall(text)}
    if "직각" in text or "perp" in text:
        angles.add(90.0)
    found = {90 - a for a in angles} | {180 - a for a in angles}
    found |= {180 - a - b for a in angles for b in angles}
    return {f"{v:g}" for v in found if v > 0}


def text_problems(label: str, text: str, seen: str, source_text: str = "",
                  repaired: tuple | list = ()) -> tuple[list[str], list, list]:
    """`repaired` are the formulas of this text that were written without dollars: their numbers stay under the prose
    rule, so putting them in dollars lets through no number the sentence could not have said."""
    problems, jobs, owners = [], [], []
    prose = MATH_SEGMENT.sub(" ", text)
    allowed = set(re.findall(r"\d+(?:\.\d+)?", f"{seen} {source_text}")) | angle_closure(f"{seen} {source_text}")

    approximations: set[str] | None = None

    def approximated(n: str) -> bool:
        """약 0.37 for (sqrt(3)-1)/2: a decimal that rounds a value the steps or this text's formulas compute (10 of
        43 recorded stray-number refusals were such readings of a value already shown)."""
        nonlocal approximations
        if "." not in n:
            return False
        if approximations is None:
            approximations = _rounded_values([seen, text])
        return n in approximations

    def unknown(numbers_in: str) -> set[str]:
        return {n for n in re.findall(r"\d+(?:\.\d+)?", numbers_in) if n not in allowed and not
                (n.isdigit() and int(n) <= 10) and not approximated(n)}
    new_numbers = unknown(prose + " " + " ".join(repaired))
    symbols = _prose_symbols(prose) | set(re.findall(r"\$|\\[a-z]+|\b(?:must_use|verified)\b", prose))
    internal = sorted(set(re.findall(r"(?<![A-Za-z0-9])[sp]\d{1,2}(?![A-Za-z0-9])", prose)))
    if internal:
        problems.append(f"{label}: internal ids {internal} are not shown to students; name the step by what it "
                        "does (e.g. 앞에서 구한 제곱합) instead")
    if new_numbers:
        problems.append(f"{label}: prose numbers {sorted(new_numbers)} are not in the problem or steps; "
                        "put computed values in a $...$ formula")
    if symbols:
        problems.append(f"{label}: formula symbols {sorted(symbols)} outside $...$")
    markup = sorted(set(re.findall(r"[【】〔〕`]|</?[A-Za-z]+>", text)))
    if markup:
        problems.append(f"{label}: markup {markup} is not part of an explanation; write plain sentences")
    problems.extend(_unfounded_substitutions(label, text, f"{seen} {source_text}"))
    for segment in MATH_SEGMENT.findall(text):
        if segment.strip() in BARE_OPERATOR.values() or DISPLAY_ONLY.search(segment):
            continue  # a named symbol, or notation shown as written and not auto-checked
        if FRAGMENT.search(segment) and not _APPROACH.search(segment):
            problems.append(f"{label}: ${segment}$ is a fragment; write the whole relation in one $...$ "
                            "(for example $2*x+1>0$) or say it in words")
            continue
        formula = checkable(segment)
        try:
            parse_statement(formula, evaluate=False)
        except MathSyntaxError as error:
            if not shown_as_written(segment):
                problems.append(f"{label}: ${segment}$ is outside the formula grammar ({error}); use numbers, single "
                                "letters, + - * / ^, parentheses and the listed functions, or plain LaTeX notation "
                                r"such as P(A\cap B), P(B\mid A), \dots")
            elif unknown(segment):
                # Shown as written and not computed, so it may say only what a sentence may: numbers already there
                problems.append(f"{label}: ${segment}$ is notation the checks cannot read and its numbers "
                                f"{sorted(unknown(segment))} are not in the problem or steps; write the computation "
                                "in the formula grammar")
            else:
                for statement in notation_jobs(segment):
                    jobs.append(["check", [statement, "closed"]])
                    owners.append((label, segment))
            continue
        jobs.append(["check", [formula, "closed"]])
        owners.append((label, segment))
    return problems, jobs, owners


# "$b$를 대입하면" for a b that no formula gives a value: a sentence saying to do what the step's formula does not
# (2022 수능 dogfood, 2026-12-13: b was removed by differentiating, and the sentence said to substitute it)
_SUBSTITUTED = re.compile(r"\$\s*\\?([A-Za-z]+(?:_\{?[A-Za-z0-9]+\}?)?)\s*\$\s*(?:의\s*값)?\s*(?:을|를)\s*(?:[^.$]{0,12}?)대입")


def _unfounded_substitutions(label: str, text: str, seen: str) -> list[str]:
    problems = []
    for name in dict.fromkeys(_SUBSTITUTED.findall(text)):
        plain = name.replace("{", "").replace("}", "")
        if len(plain.split("_", 1)[0]) > 1 and plain not in _TEX_GREEK:
            continue  # a word, not a name
        pattern = re.escape(plain).replace("_", r"_\{?") + r"\}?"
        if not re.search(rf"(?<![A-Za-z_\\]){pattern}\s*=(?!=)", seen.replace("{", "").replace("}", "")):
            problems.append(f"{label}: says to substitute {plain}, but no formula of the steps gives {plain} a value; "
                            "say what the step's formula does (미분하면 상수항이 사라진다, 정리하면) or write the value first")
    return problems


REGISTER_ENDINGS = ("니다", "세요", "해요", "에요", "예요", "아요", "어요", "지요")


def register_problems(label: str, text: str) -> list[str]:
    problems = []
    prose = MATH_SEGMENT.sub(" ", text)
    sentences = [s.strip() for s in re.split(r"[.!?\n\r]+", prose) if s.strip()]
    for sentence in sentences:
        if "여러분" in sentence:
            problems.append(f"{label}: use the plain -다 register (found '여러분')")
            continue
        if re.search(r"\b너\b", sentence):
            problems.append(f"{label}: use the plain -다 register (found '너')")
            continue
        words = re.findall(r"[가-힣]+", sentence)
        if words:
            last_word = words[-1]
            for ending in REGISTER_ENDINGS:
                # 아니다 is plain: the polite 니다 follows a ㅂ (합니다, 입니다, 습니다)
                if last_word.endswith(ending) and not (ending == "니다" and _jong(last_word[-3:-2] or " ") != 17):
                    problems.append(f"{label}: use the plain -다 register (found '{ending}')")
                    break
    return problems


# The one detail of a rejection whose formulas could not be checked in time
TIMED_OUT = "formula check timed out"


def formula_results(jobs: list, bounded) -> list | None:
    """The CAS results for the jobs `text_problems` collected, in the same order; [] when there is nothing to check.

    None means the batch timed out or the checking process died. That is never a pass: a caller rejects the text
    (TIMED_OUT is the detail it gives) or leaves it out. `bounded` is the caller's own module global, handed over at
    each call: tests and the offline bench (live_eval/rerun_recorded.prepare) replace `bounded` module by module, and
    a copy held here would be one they miss."""
    return bounded(jobs) if jobs else []


def formula_problem(label: str, segment: str, result) -> str | None:
    """The problem line for one checked formula: false, or not readable by the CAS. A true formula, and one left
    'open' because it holds letters, is no problem here; a caller with a rule for open formulas applies it itself."""
    outcome, detail = result
    if outcome == "fail":
        return f"{label}: false formula ${segment}$ ({detail})"
    if outcome == "syntax":
        return f"{label}: formula ${segment}$ is outside the grammar ({detail})"
    return None


def formula_problems(owners: list, results: list) -> list[str]:
    """The problem lines for the (label, formula) owners `text_problems` returned beside its jobs, in their order."""
    return [problem for (label, segment), result in zip(owners, results)
            if (problem := formula_problem(label, segment, result))]
