"""Where a drawing's functions may come from: every text of one problem that can state a function, in the grammar.

The illustrate stage draws only functions the problem or the solution states. They were read from the facts' values
and the steps' math alone, so a function the problem's own sentence states (`곡선 $y=x^{2}-5x$`) but a fact wrote in
another shape, or one a step's sentence states, was refused as invented, and the functions list sent to the model
held only the stated constants (2022 수능 run, 2026-12-13). `stated_texts` gives known_functions the rest.
"""

from __future__ import annotations

import re

from latex_input import latex_to_open

# A fact whose value is a bare right-hand side is a function when its key says so (extraction often keeps only that)
FUNCTION_KEYS = ("function", "curve", "line", "graph", "함수", "곡선", "직선", "그래프")
# Formulas in a sentence end at Korean words and at the marks that open or close inline math
BREAK = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]+|\$+|\\\(|\\\)|\\\[|\\\]|[;\n]|(?<![0-9])\.(?![0-9])|\\(?:quad|qquad|text)(?![A-Za-z])")
MAX_FORMULAS = 60


def _strings(value) -> list[str]:
    """The strings a fact's value holds: itself, or those inside its list or object."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return []


def formulas_in(text: str) -> list[str]:
    """The equations a sentence writes, each in the grammar: inline LaTeX ($y=x^{2}-5x$) and bare formulas between
    Korean words (곡선 y=x^2-2x와). What cannot be read as a formula is left out."""
    found: list[str] = []
    for piece in BREAK.split(text if isinstance(text, str) else ""):
        piece = piece.strip().strip(",").strip()
        if "=" not in piece or len(piece) > 200:
            continue
        opened = latex_to_open(piece)
        if opened is None and "," in piece:
            # a list of equations: each on its own (a=1, b=2)
            parts = [latex_to_open(part.strip()) for part in piece.split(",") if "=" in part]
            found.extend(part for part in parts if part)
        elif opened is not None:
            found.append(opened)
        if len(found) >= MAX_FORMULAS:
            break
    return found[:MAX_FORMULAS]


def stated_texts(facts, problem_text: str = "", sentences: list[str] | None = None) -> list[str]:
    """What else may state a function, beyond the facts' values and the steps' math as written: a fact's value held
    inside a list or an object, a bare right-hand side under a function's key (as y=...), the facts' quoted evidence,
    the problem's own text and the explanation's sentences."""
    texts: list[str] = []
    for fact in facts or []:
        value, key = getattr(fact, "value", None), str(getattr(fact, "key", ""))
        if not isinstance(value, str):
            texts.extend(_strings(value))
        elif value and "=" not in value and any(word in key for word in FUNCTION_KEYS):
            texts.append(f"y={value}")
        texts.extend(formulas_in(getattr(fact, "evidence", "") or ""))
    texts.extend(formulas_in(problem_text))
    for sentence in sentences or []:
        texts.extend(formulas_in(sentence))
    return list(dict.fromkeys(texts))


def piecewise_texts(facts, problem_text: str = "") -> list[str]:
    """Where a piecewise function is written whole: the facts' values and quoted evidence, and the problem's text."""
    texts: list[str] = []
    for fact in getattr(facts, "facts", facts) or []:
        texts += _strings(getattr(fact, "value", None)) + [getattr(fact, "evidence", "") or ""]
    return [*texts, problem_text]


def problem_piecewise(facts, path=None, problem_text: str = "") -> list:
    """The piecewise functions the problem states (scene_piecewise), with the letters the solution found filled in
    where it found them all."""
    from scene_piecewise import stated_piecewise
    try:
        found = stated_piecewise(piecewise_texts(facts, problem_text))
    except (TypeError, ValueError, AttributeError, ArithmeticError, RecursionError):
        return []
    if not found or all(function.drawable() for function in found):
        return found
    from graph_scene import found_letters
    steps = getattr(path, "steps", None) or []
    letters = found_letters([str(getattr(f, "value", "")) for f in getattr(facts, "facts", facts) or []]
                            + [step.math or "" for step in steps])
    return [function if function.drawable() else (function.filled(letters) or function) for function in found]


def problem_functions(facts, path, problem_text: str = "", sentences: list[str] | None = None) -> list:
    """Every function one problem and its solution state (known_functions), read from the facts' values and the
    steps' math first and then from the rest (stated_texts), with the solution's answer for a letter left open."""
    from scene_geometry import known_functions
    fact_list = getattr(facts, "facts", facts) or []
    steps = getattr(path, "steps", None) or []
    stated = [str(fact.value) for fact in fact_list] + [step.math for step in steps if step.math]
    try:
        more = stated_texts(fact_list, problem_text, sentences)
    except (TypeError, ValueError, AttributeError, RecursionError):
        more = []  # reading the sentences is an aid: the facts and the steps' math are still read
    try:
        found = known_functions(stated, more, answer=getattr(path, "final_answer", None))
    except (TypeError, ValueError, AttributeError, ArithmeticError, RecursionError, NotImplementedError):
        found = known_functions(stated)  # the wider reading is an aid and never stops the drawing
    # a piecewise function's rows are each a function the problem states (drawn one curve per row)
    pieces = [piece.expr for function in problem_piecewise(facts, path, problem_text) if function.drawable()
              for piece in function.pieces if not piece.point()]
    return [*found, *pieces]


def listed_functions(functions: list, limit: int) -> list[str]:
    """The functions as the illustrate call may pick them (@0, @1, ...): only formulas in x. A stated value (k=3,
    the line y=3 the checks accept) is not a function to offer; a list of ["x", "3"] or ["0"] told the model
    nothing about the problem's curve."""
    from graph_scene import function_text
    listed: list[str] = []
    for function in functions:
        if not getattr(function, "free_symbols", None):
            continue
        try:
            text = function_text(function)
        except (TypeError, ValueError, AttributeError):
            continue
        if text not in listed:
            listed.append(text)
    return listed[:limit]
