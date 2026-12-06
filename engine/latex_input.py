"""Convert LaTeX/plain math formulas (teacher edits, model narration) into open_math ASCII grammar."""
from __future__ import annotations

import re

from open_math import parse_statement

_GREEK = {
    "lambda": "lam", "theta": "theta", "alpha": "alpha", "beta": "beta",
    "gamma": "gamma", "phi": "phi", "omega": "omega", "mu": "mu",
    "sigma": "sigma", "rho": "rho", "tau": "tau",
}
_FUNCS = ("asin", "acos", "atan", "sin", "cos", "tan", "ln", "log", "exp")


def _match_bracket(s: str, start: int, open_ch: str = "{", close_ch: str = "}") -> int:
    if start >= len(s) or s[start] != open_ch:
        return -1
    depth = 0
    for i in range(start, len(s)):
        if s[i] == open_ch:
            depth += 1
        elif s[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _get_arg(s: str, start: int) -> tuple[str | None, int]:
    while start < len(s) and s[start].isspace():
        start += 1
    if start >= len(s):
        return None, start
    if s[start] == "{":
        end = _match_bracket(s, start, "{", "}")
        return (None, start) if end == -1 else (s[start + 1:end], end + 1)
    if s[start] == "\\":
        m = re.match(r"\\[A-Za-z]+", s[start:])
        if m:
            return m.group(0), start + m.end()
    return s[start], start + 1


def _get_func_arg(s: str, start: int) -> tuple[str | None, int]:
    while start < len(s) and s[start].isspace():
        start += 1
    if start >= len(s):
        return None, start
    if s[start] in ("{", "("):
        close_ch = "}" if s[start] == "{" else ")"
        end = _match_bracket(s, start, s[start], close_ch)
        return (None, start) if end == -1 else (s[start + 1:end], end + 1)
    if s[start] == "\\":
        m = re.match(r"\\[A-Za-z]+", s[start:])
        if m:
            return m.group(0), start + m.end()
    # \cos 2\pi is cos(2pi), not cos(2) times pi (a true $\cos 2\pi=1$ was refused as false, 2027 수능 round)
    m = re.match(r"\d+(?:\\(?:pi|theta|alpha|beta|phi)(?![A-Za-z])|[A-Za-z]+)|\d+(?:\.\d+)?|[A-Za-z]+", s[start:])
    return (m.group(0), start + m.end()) if m else (s[start], start + 1)


def _replace_catalog(s: str) -> str | None:
    m = re.search(r"([A-Za-z])\s*\\in\s*(?:\\left)?\\\{(.*?)(?:\\right)?\\\}", s)
    if not m:
        return s
    items, cur, depth = [], [], 0
    for ch in m.group(2):
        depth += 1 if ch in "({[" else -1 if ch in ")}]" else 0
        if ch == "," and depth == 0:
            items.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        items.append("".join(cur).strip())
    items = [it for it in items if it]
    if not items:
        return None
    return s[:m.start()] + " or ".join(f"{m.group(1)} = {it}" for it in items) + s[m.end():]


def _replace_abs(s: str) -> str:
    s = re.sub(r"\\(?:left\||lvert)\s*(.*?)\s*\\(?:right\||rvert)", r"abs(\1)", s)
    parts = s.split("|")
    if len(parts) % 2 == 1 and len(parts) > 1:
        res = [parts[0]]
        for i in range(1, len(parts), 2):
            res.extend([f"abs({parts[i]})", parts[i + 1]])
        s = "".join(res)
    return s


def _replace_fracs(s: str) -> str | None:
    patterns = (r"\frac", r"\dfrac", r"\tfrac")
    while True:
        pos, chosen = -1, ""
        for p in patterns:
            idx = s.find(p)
            if idx != -1 and (pos == -1 or idx < pos):
                pos, chosen = idx, p
        if pos == -1:
            return s
        num, i = _get_arg(s, pos + len(chosen))
        den, i = _get_arg(s, i) if num is not None else (None, 0)
        if num is None or den is None:
            return None
        s = s[:pos] + f"(({num})/({den}))" + s[i:]


def _times_before(s: str, at: int) -> str:
    """The product sign a function written right after a letter, digit or bracket needs: x\\sin 2x is x times
    sin(2x) and u\\sqrt{u} is u times sqrt(u), not functions named xsin and usqrt."""
    return "*" if at and (s[at - 1].isalpha() or s[at - 1] in ")}") else ""  # 3\\sqrt{2} reads as 3sqrt(2) already


def _replace_roots(s: str) -> str | None:
    while (pos := s.find(r"\sqrt")) != -1:
        i = pos + 5
        while i < len(s) and s[i].isspace():
            i += 1
        if i < len(s) and s[i] == "[":
            end_b = _match_bracket(s, i, "[", "]")
            if end_b == -1:
                return None
            n = s[i + 1:end_b]
            a, i = _get_arg(s, end_b + 1)
            if a is None:
                return None
            s = s[:pos] + _times_before(s, pos) + f"root({a},{n})" + s[i:]
        else:
            a, i = _get_arg(s, i)
            if a is None:
                return None
            s = s[:pos] + _times_before(s, pos) + f"sqrt({a})" + s[i:]
    return s


def _replace_log_base(s: str) -> str | None:
    pattern = re.compile(r"\\log\s*_")
    while m := pattern.search(s):
        b, i = _get_arg(s, m.end())
        x, i = _get_func_arg(s, i) if b is not None else (None, 0)
        if b is None or x is None:
            return None
        s = s[:m.start()] + f"log({x},{b})" + s[i:]
    return s


def _replace_func_powers(s: str) -> str | None:
    pattern = re.compile(r"\\(" + "|".join(_FUNCS) + r")\s*\^")
    while m := pattern.search(s):
        p, i = _get_arg(s, m.end())
        arg, i = _get_func_arg(s, i) if p is not None else (None, 0)
        if p is None or arg is None:
            return None
        s = s[:m.start()] + f"({m.group(1)}({arg}))^({p})" + s[i:]
    return s


def _replace_funcs(s: str) -> str | None:
    pattern = re.compile(r"\\(" + "|".join(_FUNCS) + r")(?![A-Za-z])")
    while m := pattern.search(s):
        arg, i = _get_func_arg(s, m.end())
        if arg is None:
            return None
        s = s[:m.start()] + _times_before(s, m.start()) + f"{m.group(1)}({arg})" + s[i:]
    return s


def _replace_integrals(s: str, subscripts: bool) -> str | None:
    """\\int_a^b f(x)\\,dx as integrate(f, x, a, b) and \\int f(x)\\,dx as integrate(f, x): narrations write the
    LaTeX (5 of 38 rejected narrations in the 2027 수능 round were only this), the grammar reads the function."""
    while (start := s.find(r"\int")) != -1:
        if s[start + 4:start + 5].isalpha():
            return None  # \\intop or another command
        i, limits = start + 4, {}
        for _ in range(2):
            while i < len(s) and s[i] == " ":
                i += 1
            if i < len(s) and s[i] in "_^" and s[i] not in limits:
                mark = s[i]
                arg, i = _get_arg(s, i + 1)
                if arg is None:
                    return None
                limits[mark] = arg
        if len(limits) == 1:
            return None
        depth, end, var = 0, -1, None
        for j in range(i, len(s)):
            depth += (s[j] in "({[") - (s[j] in ")}]")
            if depth < 0:
                return None
            if depth == 0 and s[j] == "d" and (j == i or not s[j - 1].isalpha()):
                m = re.match(r"d([a-z])(?![A-Za-z])", s[j:])
                if m and s[i:j].strip():
                    end, var = j, m.group(1)
                    break
        if var is None:
            return None
        body_text = re.sub(r"(\\[,;!]|\s)+$", "", s[i:end])
        body = latex_to_open(body_text, subscripts)
        if body is None:
            return None
        if limits:
            low, high = latex_to_open(limits["_"], subscripts), latex_to_open(limits["^"], subscripts)
            if low is None or high is None:
                return None
            call = f"integrate({body},{var},{low},{high})"
        else:
            call = f"integrate({body},{var})"
        s = s[:start] + "{" + call + "}" + s[end + 2:]
    return s


def _replace_vectors_and_combinations(s: str) -> str | None:
    """Notation the display emits straight from the textbook: vec(a)/vec(AB) and {}_{n}C_{k}."""
    s = re.sub(r"\\(?:overrightarrow|vec)\s*\{([^{}]*)\}", r"vec(\1)", s)
    s = re.sub(r"\\(?:overrightarrow|vec)\s*([A-Za-z])(?![A-Za-z])", r"vec(\1)", s)  # \vec a
    s = re.sub(r"\{\}_\{([^{}]+)\}\s*\\mathrm\{([CPH])\}_\{([^{}]+)\}", r"\2(\1,\3)", s)
    s = re.sub(r"\\binom\s*\{([^{}]+)\}\s*\{([^{}]+)\}", r"C(\1,\2)", s)
    return s


def _replace_powers(s: str) -> str | None:
    while (pos := s.find("^{")) != -1:
        end = _match_bracket(s, pos + 1, "{", "}")
        if end == -1:
            return None
        s = s[:pos] + f"^({s[pos + 2:end]})" + s[end + 1:]
    return s


def _replace_greek_and_constants(s: str) -> str:
    s = re.sub(r"\\pi(?![A-Za-z])", "pi", re.sub(r"\\infty(?![A-Za-z])", "oo", s))
    for name, target in _GREEK.items():
        # A name of its own: a\theta is a theta and d\phi is d phi, never the one unknown name "atheta"
        s = re.sub(r"\\" + name + r"(?![A-Za-z])", f" {target} ", s)
    return s


def _fix_implicit_mult(s: str) -> str:
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        return m.group(0) if name in ("and", "or") else f"{name} * {m.group(2)}"

    s = re.sub(r"\b([A-Za-z]+)\s+(\d+(?:\.\d+)?)\b", repl, s)
    s = re.sub(r"\)\s*(\d+(?:\.\d+)?)", r") * \1", s)
    return s


def latex_to_open(text: str, subscripts: bool = False) -> str | None:
    """Convert teacher-edited LaTeX/plain math formula into open_math ASCII grammar.

    Subscripts (a_n, x_1, a_{n+1}) are read only when asked for: the narration checks ask, while the export
    converters built on this reading have no subscript form and keep showing such a formula as written."""
    try:
        if not isinstance(text, str) or len(text) > 1000:
            return None
        s = text.strip()
        if not s:
            return None

        # Strip outer math wrappers
        if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
            s = s[2:-2].strip()
        elif s.startswith("$") and s.endswith("$") and len(s) >= 2:
            s = s[1:-1].strip()
        elif len(s) >= 4 and (s[:2], s[-2:]) in ((r"\(", r"\)"), (r"\[", r"\]")):
            s = s[2:-2].strip()

        # a = \pm b states both signs: read as the two statements joined by "or" (\mp takes the opposite sign)
        if re.search(r"\\(?:pm|mp)(?![A-Za-z])|[±∓]", s):
            def signed(plus: str, minus: str) -> str | None:
                return latex_to_open(re.sub(r"\\mp(?![A-Za-z])|∓", minus, re.sub(r"\\pm(?![A-Za-z])|±", plus, s)),
                                     subscripts)
            upper, lower = signed("+", "-"), signed("-", "+")
            if upper is None or lower is None:
                return None
            s = f"{upper} or {lower}"
            parse_statement(s)
            return s

        if r"\int" in s:
            s = _replace_integrals(s, subscripts)
            if s is None:
                return None

        # Reject unsupported constructs or sets
        if any(k in s for k in (r"\mathbb{R}", r"\varnothing", "∅", r"\int", r"\lim", r"\sum", r"\frac{d}{d")):
            return None

        # Catalog and delimiter conversions
        s_cat = _replace_catalog(s)
        if s_cat is None:
            return None
        s = _replace_abs(s_cat)
        s = re.sub(r"\\(?:left|right)\.?", "", s)
        s = re.sub(r"\\displaystyle(?![A-Za-z])", " ", s)
        s = re.sub(r"\\\{\s*(.*?)\s*\\\}", r"\1", s)

        # Spacing and text connectors
        s = s.replace(r"\,", " ").replace(r"\;", " ").replace(r"\quad", " ").replace(r"\qquad", " ").replace(r"\!", "")
        s = re.sub(r"\\\s+", " ", s)
        s = re.sub(r"\\text\{\s*또는\s*\}", " or ", s)
        s = re.sub(r"\\text\{\s*그리고\s*\}", " and ", s)
        s = re.sub(r"\s*또는\s*", " or ", s)
        s = re.sub(r"\s*그리고\s*", " and ", s)
        s = re.sub(r"\\text\{\s*(.*?)\s*\}", r"\1", s)

        # Relations and operators. A command ends at the first non-letter (\ge0 is \ge then 0), so no \b.
        s = re.sub(r"\\(?:leqslant|leq|le)(?![A-Za-z])", "<=", s)
        s = re.sub(r"\\(?:geqslant|geq|ge)(?![A-Za-z])", ">=", s)
        s = re.sub(r"\\(?:neq|ne)(?![A-Za-z])", "!=", s)
        s = re.sub(r"\\approx(?![A-Za-z])", "~=", s)
        s = re.sub(r"\\cdot(?![A-Za-z])", "·", s)  # a written dot product keeps its dot; \times is a product
        s = re.sub(r"\\times(?![A-Za-z])", "*", s)
        s = re.sub(r"\\div(?![A-Za-z])", "/", s)

        # Fractions, roots, and functions
        s = _replace_vectors_and_combinations(s)
        if s is None:
            return None
        for transform in (_replace_fracs, _replace_roots, _replace_log_base, _replace_func_powers, _replace_funcs):
            s = transform(s)
            if s is None:
                return None

        # Subscripts the grammar reads (a_n, x_1, a_{n+1}) keep their braces; x_1y is the product x_1 * y
        held: list[str] = []

        def hold(match: re.Match[str]) -> str:
            held.append(match.group(0))
            return f"\x00{len(held) - 1}\x00"
        if subscripts:
            s = re.sub(r"[A-Za-z]_(?:\{[A-Za-z0-9+\-]{1,8}\}|\d(?![0-9])|[A-Za-z](?![A-Za-z]))", hold, s)
        s = re.sub(r"(\x00\d+\x00)(?=[A-Za-z(\x00\\])", r"\1*", s)

        # Greek, constants, and exponents
        s = _replace_powers(_replace_greek_and_constants(s))
        if s is None:
            return None

        # Remaining braces: verify balance then convert to parentheses
        brace_count = 0
        for ch in s:
            if ch == "{":
                brace_count += 1
            elif ch == "}":
                brace_count -= 1
                if brace_count < 0:
                    return None
        if brace_count != 0:
            return None
        s = s.replace("{", "(").replace("}", ")")

        # Implicit multiplication adjustments & reject unhandled subscript
        s = _fix_implicit_mult(s)
        if "_" in s:
            return None
        s = re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], s)

        # Parse with open_math to validate
        s = s.strip()
        parse_statement(s)
        return s
    except Exception:  # noqa: BLE001 - contract: never raise to callers
        return None
