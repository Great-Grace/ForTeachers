"""Typographic pass for plain text that carries mathematics without $...$ (problem text, step titles, answers).

Conservative on purpose: only patterns that are unambiguous in Korean school mathematics are touched.
- a hyphen used as minus (binary between operands, or unary before a number or a single letter) becomes U+2212;
- a standalone lowercase letter (x, a, n; also 2x, x², f(x)) becomes a math variable;
- 2^x and sqrt(13) become math.
Words (cm, AB, well-known), units after a number (5 m), ratios (3:5) and capital point names stay text.
"""

from __future__ import annotations

import re

type Segment = tuple[str, str]  # ("text", text) or ("math", Typst math body)

MINUS = "−"
SUPERSCRIPTS = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹ˣʸⁿ", "0123456789xyn", strict=True))
SUP = "[" + "".join(SUPERSCRIPTS) + "]"
OPERAND_END = rf"[a-z0-9){SUP[1:-1]}]"
OPERAND_START = r"(?:\d|[a-z](?![A-Za-z])|\()"
_MINUS_RULES = (
    # binary with spaces: x² - 4x, 12 - 5
    re.compile(rf"(?<={OPERAND_END}) - (?={OPERAND_START})"),
    # binary without spaces: x-1, 2-x (the left operand is not the end of a word)
    re.compile(rf"(?<![A-Za-z][a-z])(?<={OPERAND_END})-(?={OPERAND_START})"),
    # unary: -2, (-x, = -3
    re.compile(rf"(?<![A-Za-z0-9){SUP[1:-1]}])-(?={OPERAND_START})"),
)
_MATH = re.compile(
    r"sqrt\((?P<root>\d+|[a-z])\)"
    rf"|(?<![A-Za-z0-9])(?P<sbase>\d+|[a-z])(?P<sexp>{SUP}+)(?![A-Za-z0-9])"
    r"|(?<![A-Za-z0-9])(?P<base>\d+|[a-z])\^(?P<exp>\d+|[a-z])(?![A-Za-z0-9])"
    r"|(?<![A-Za-z_])(?P<func>[a-z])\((?P<arg>[a-z])\)"
    r"|(?<![A-Za-z_])(?<![A-Za-z]\.)(?P<var>[a-z])(?![A-Za-z0-9]|\.[A-Za-z])"
)
UNIT_BEFORE = re.compile(r"\d\s$")


def minus_signs(text: str) -> str:
    for rule in _MINUS_RULES:
        text = rule.sub(lambda m: m.group(0).replace("-", MINUS), text)
    return text


def segments(text: str) -> list[Segment]:
    text = minus_signs(text)
    out: list[Segment] = []
    last = 0
    for match in _MATH.finditer(text):
        if match["var"] and UNIT_BEFORE.search(text[:match.start()]):
            continue  # 5 m, 3 g: a unit after a number
        if match["root"]:
            body = f"sqrt({match['root']})"
        elif match["sbase"]:
            body = f"{match['sbase']}^({''.join(SUPERSCRIPTS[c] for c in match['sexp'])})"
        elif match["base"]:
            body = f"{match['base']}^{match['exp']}"
        elif match["func"]:
            body = f"{match['func']}({match['arg']})"
        else:
            body = match["var"]
        if match.start() > last:
            out.append(("text", text[last:match.start()]))
        out.append(("math", body))
        last = match.end()
    if last < len(text):
        out.append(("text", text[last:]))
    return out
