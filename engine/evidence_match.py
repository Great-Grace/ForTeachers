"""Finding a fact's evidence quote in the problem's source text.

A model reading LaTeX source often quotes it the way it reads: without the `$`, without `\\mathrm{}` around a point
name, `2/7` for `\\dfrac{2}{7}` (12 of 46 first extractions of a transcribed exam were rejected for this, 2026-11-15).
Both the quote and the source are reduced to the same canonical characters, each remembering where in the source it
came from, so a quote that says the same thing is found and replaced by the source's own characters. Only notation is
normalized: spacing, math delimiters, font and decoration wrappers, the spelling of a symbol, the way a fraction or
root is written. Words, numbers, letters, operators and their order are compared as written, so a paraphrase, a quote
stitched from separate places or a changed value is still not found.
"""

from __future__ import annotations

import re
import unicodedata

Pairs = list[tuple[str, int]]  # canonical character, index of the source character it came from

# Layout and sizing commands: nothing a reader would say aloud.
_DROPPED = frozenset({
    "left", "right", "displaystyle", "textstyle", "limits", "nolimits", "quad", "qquad", "big", "Big", "bigg", "Bigg",
    "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "middle", "space", "enspace", "thinspace", "hfill", "hline",
})
# Font and decoration wrappers: the argument is kept, the wrapper is not.
_WRAPPERS = frozenset({
    "mathrm", "text", "textrm", "textbf", "textit", "mathbf", "mathit", "mathsf", "mathtt", "mathbb", "mathcal",
    "operatorname", "boldsymbol", "bm", "rm", "overline", "bar", "mbox", "hbox",
})
_FRACTIONS = frozenset({"frac", "dfrac", "tfrac", "cfrac"})
_SYMBOLS = {
    "le": "≤", "leq": "≤", "leqq": "≤", "leqslant": "≤", "ge": "≥", "geq": "≥", "geqq": "≥", "geqslant": "≥",
    "ne": "≠", "neq": "≠", "lt": "<", "gt": ">", "times": "×", "div": "÷", "cdot": "·", "pm": "±", "mp": "∓",
    "angle": "∠", "triangle": "△", "infty": "∞", "cap": "∩", "cup": "∪", "in": "∈", "notin": "∉", "subset": "⊂",
    "supset": "⊃", "to": "→", "rightarrow": "→", "Rightarrow": "⇒", "Leftrightarrow": "⇔", "sum": "Σ", "prod": "∏",
    "int": "∫", "perp": "⊥", "parallel": "∥", "approx": "≈", "equiv": "≡", "prime": "'", "mid": "|", "vert": "|",
    "lvert": "|", "rvert": "|", "lbrace": "{", "rbrace": "}", "therefore": "∴", "because": "∵", "circ": "∘",
    "degree": "°", "cdots": "...", "ldots": "...", "dots": "...", "emptyset": "∅", "varnothing": "∅",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "theta": "θ",
    "lambda": "λ", "mu": "μ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ",
    "omega": "ω", "Delta": "Δ", "Sigma": "Σ", "Pi": "Π", "Omega": "Ω", "Theta": "Θ", "Phi": "Φ",
}
# Characters that are one sign written two ways; applied after compatibility normalization (NFKC).
_ALIASES = {
    "−": "-", "–": "-", "∶": ":", "≦": "≤", "≧": "≥", "∣": "|", "′": "'", "’": "'", "‘": "'", "“": '"', "”": '"',
    "⋅": "·", "∙": "·", "∆": "Δ", "∑": "Σ", "ϕ": "φ", "ϵ": "ε", "⩽": "≤", "⩾": "≥",
}
_ESCAPED = frozenset("{}%$#_&|")
_SIMPLE_SIGNS = frozenset(".√π∞'")
_MATH_DELIMITER = re.compile(r"(?<!\\)\${1,2}")


def _characters(text: str) -> Pairs:
    pairs: Pairs = []
    for at, raw in enumerate(text):
        # Circled choice numbers stay themselves; NFKC would turn them into plain digits.
        folded = raw if "①" <= raw <= "⑳" else unicodedata.normalize("NFKC", raw)
        pairs.extend((_ALIASES.get(char, char), at) for char in folded)
    return pairs


def _simple(pairs: Pairs) -> bool:
    """One number or name, which needs no brackets to stay one operand."""
    chars = [char for char, _ in pairs]
    if chars[:1] == ["-"]:
        chars = chars[1:]
    return bool(chars) and all(char.isalnum() or char in _SIMPLE_SIGNS for char in chars)


def _wrapped(pairs: Pairs, at: int, opening: str = "(", closing: str = ")") -> Pairs:
    return pairs if _simple(pairs) else [(opening, at), *pairs, (closing, at)]


def _argument(chars: Pairs, i: int) -> tuple[Pairs, int]:
    """A command's argument: a braced group, or the next single token."""
    while i < len(chars) and (chars[i][0].isspace() or chars[i][0] == "$"):
        i += 1
    if i < len(chars) and chars[i][0] == "{":
        inner, i = _sequence(chars, i + 1, "}")
        return inner, i
    out: Pairs = []
    while i < len(chars) and not out:
        i = _token(chars, i, out)
    return out, i


def _command(name: str, at: int, chars: Pairs, i: int, out: Pairs) -> int:
    if name in _DROPPED:
        return i
    if name in ("begin", "end"):  # the environment's name is layout too
        if i < len(chars) and chars[i][0] == "{":
            _, i = _sequence(chars, i + 1, "}")
        return i
    if name in _FRACTIONS:
        top, i = _argument(chars, i)
        bottom, i = _argument(chars, i)
        out.extend([*_wrapped(top, at), ("/", at), *_wrapped(bottom, at)])
        return i
    if name == "sqrt":
        index: Pairs = []
        if i < len(chars) and chars[i][0] == "[":
            index, i = _sequence(chars, i + 1, "]")
        inside, i = _argument(chars, i)
        out.append(("√", at))
        if index:
            out.extend([("[", at), *index, ("]", at)])
        out.extend(_wrapped(inside, at))
        return i
    if name in _WRAPPERS:
        inside, i = _argument(chars, i)
        out.extend(inside)
        return i
    out.extend((char, at) for char in _SYMBOLS.get(name, name))  # \sin, \log, ... read as their names
    return i


def _token(chars: Pairs, i: int, out: Pairs) -> int:
    char, at = chars[i]
    if char.isspace() or char in "$&":
        return i + 1
    if char == "\\":
        j = i + 1
        while j < len(chars) and chars[j][0].isascii() and chars[j][0].isalpha():
            j += 1
        if j > i + 1:
            return _command("".join(c for c, _ in chars[i + 1:j]), at, chars, j, out)
        if j < len(chars) and chars[j][0] in _ESCAPED:
            out.append(chars[j])
        return min(j + 1, len(chars))  # a spacing command (\, \; \! "\ ") or a line break (\\) is dropped
    if char == "{":
        inner, i = _sequence(chars, i + 1, "}")
        out.extend(_wrapped(inner, at, "{", "}"))
        return i
    if char in "<>" and i + 1 < len(chars) and chars[i + 1][0] == "=":  # the ASCII spelling of ≤ and ≥
        out.append(("≤" if char == "<" else "≥", at))
        return i + 2
    out.append((char, at))
    return i + 1


def _sequence(chars: Pairs, i: int, closer: str | None) -> tuple[Pairs, int]:
    out: Pairs = []
    while i < len(chars):
        if closer is not None and chars[i][0] == closer:
            return out, i + 1
        i = _token(chars, i, out)
    return out, i


def canonical(text: str) -> tuple[str, list[int]]:
    """The text's canonical characters and, for each, the index of the source character it came from."""
    pairs, _ = _sequence(_characters(text), 0, None)
    return "".join(char for char, _ in pairs), [at for _, at in pairs]


def same_content(quote: str, source: str) -> bool:
    """Whether the two strings say the same thing up to notation."""
    ours = canonical(quote)[0]
    return bool(ours) and ours == canonical(source)[0]


def _whole_formulas(text: str, start: int, end: int) -> tuple[int, int]:
    """Widened so that no `$...$` formula is cut: a quote that began inside a formula takes the formula whole."""
    marks = list(_MATH_DELIMITER.finditer(text))
    for opening, closing in zip(marks[::2], marks[1::2]):
        if opening.start() < end and closing.end() > start:
            start, end = min(start, opening.start()), max(end, closing.end())
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """Where the quote stands in the text, as a [start, end) span of the text's own characters, or None when the
    text does not say it. A verbatim quote is its own span. Otherwise the span is the first place whose canonical
    characters equal the quote's, widened to whole formulas; when that cut would break a command (LaTeX outside
    `$`), the span grows to the lines it stands on. The span always contains the quote's content, or is refused."""
    if not quote:
        return None
    exact = text.find(quote)
    if exact >= 0:
        return exact, exact + len(quote)
    wanted = canonical(quote)[0]
    if not wanted:
        return None
    found, origins = canonical(text)
    at = found.find(wanted)
    if at < 0:
        return None
    touched = origins[at:at + len(wanted)]
    start, end = _whole_formulas(text, min(touched), max(touched) + 1)
    if wanted in canonical(text[start:end])[0]:
        return start, end
    start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    end = len(text) if line_end < 0 else line_end
    start, end = _whole_formulas(text, start, end)
    return (start, end) if wanted in canonical(text[start:end])[0] else None
