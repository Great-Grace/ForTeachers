"""What a checked drawing may print, judged against what the problem and the explanation say.

A teacher's review of the 2022 CSAT worksheet found drawings that lettered every corner with names the explanation
never used (L, A, B, C, D, G, E, F, R), printed lengths the steps did not use (the steps called a length k, the figure
printed 2 and 4√2), and redrew the problem's own figure without adding anything. These are settled here without
another figure call: an unnamed point loses its letter, an unused length its label, and a drawing that only repeats
the problem's figure is left out.
"""

from __future__ import annotations

import re

from scene_geometry import _close, _number
from scene_steps import _math_values, _mentions

# A number written as a value: not an exponent or a subscript (x^2, a_1), not part of a name or a coefficient (2k),
# not inside braces (\frac{1}{2}, \sqrt{2}: those are matched in their canonical form below)
STANDALONE = re.compile(r"(?<![A-Za-z0-9_.^{])(\d+(?:\.\d+)?)(?![A-Za-z0-9_.^])")


def _canonical(text: str) -> str:
    """A formula with \\frac, \\sqrt, √, *, spaces and braces written one way: 4\\sqrt{2}, 4√2 and 4*sqrt(2) all
    read 4sqrt2, \\frac{3}{2} and 3/2 read 3/2."""
    text = str(text or "").replace("√", "sqrt").replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    for _ in range(3):
        text = re.sub(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"(\1)/(\2)", text)
        text = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"sqrt(\1)", text)
    return re.sub(r"[\\\s$*{}()]|left|right|cdot", "", text)


def _values(texts: list[str]) -> list[float]:
    """The values the texts write: standalone numbers, and what their formulas compute."""
    from scene_stated import formulas_in
    values: list[float] = []
    for text in texts:
        if not isinstance(text, str):
            continue
        values += [float(token) for token in STANDALONE.findall(text)]
        for formula in [text, *formulas_in(text)]:
            values += _math_values(formula)
    return values


def length_told(length: str, texts: list[str], values: list[float] | None = None) -> bool:
    """Whether the problem or the explanation writes this printed length, as the same formula or the same value."""
    wanted = _canonical(length)
    if not wanted:
        return False
    if any(re.search(r"(?<![0-9.])" + re.escape(wanted) + r"(?![0-9.])", _canonical(text)) for text in texts
           if isinstance(text, str)) and not wanted.isdigit():
        return True
    try:
        value = _number(length)
    except ValueError:
        return False
    return any(_close(value, seen) for seen in (_values(texts) if values is None else values))


def untold_lengths(output: dict, texts: list[str]) -> tuple[dict, list[str]]:
    """The scene without the length labels the problem and the explanation never write."""
    values = _values(texts)
    dropped, segments = [], []
    for segment in output.get("segments") or []:
        length = str(segment.get("length") or "").strip() if isinstance(segment, dict) else ""
        if length and not length_told(length, texts, values):
            dropped.append(f"{segment.get('from')}{segment.get('to')}={length}")
            segment = {**segment, "length": ""}
        segments.append(segment)
    if not dropped:
        return output, []
    return ({**output, "segments": segments},
            [f"left out the lengths no step or the problem writes: {', '.join(dropped)}"])


def unnamed_untold(output: dict, texts: list[str]) -> tuple[dict, list[str]]:
    """The scene with the letters taken off the points no step or the problem names: they stay as dots (and as ends
    of the segments that join them), with their coordinates on the axes of a graph. The origin keeps its O. Run on
    a scene that holds: a decorative point the steps' names prune is sent back or dropped before this."""
    untold, points = [], []
    for p in output.get("points") or []:
        name = p.get("name", "") if isinstance(p, dict) else ""
        at_origin = name == "O" and str(p.get("x")).strip() == "0" and str(p.get("y")).strip() == "0"
        if name and p.get("named", True) and not p.get("open") and not at_origin and not _mentions(name, texts):
            untold.append(name)
            p = {**p, "named": False}
        points.append(p)
    if not untold:
        return output, []
    return {**output, "points": points}, [f"left unnamed the points no step or the problem names: {', '.join(untold)}"]


def adds_to_figure(scene: dict, given: str) -> bool:
    """Whether a drawing beside the problem's own figure shows something the figure does not: a stage, an auxiliary
    line, point or construction, a shaded region or face, a marked angle's value, or a length the problem does not
    write. Without one it only repeats the figure (2022 CSAT review)."""
    if len(scene.get("stages") or []) > 1 or scene.get("aux") or scene.get("regions"):
        return True
    for kind in ("points", "segments", "circles", "curves"):
        if any(isinstance(item, dict) and item.get("aux") for item in scene.get(kind) or []):
            return True
    if any(isinstance(p, dict) and p.get("shade") for p in scene.get("polygons") or []):
        return True
    if any(isinstance(m, dict) and str(m.get("value") or "").strip() for m in scene.get("marks") or []):
        return True
    return any(isinstance(s, dict) and str(s.get("length") or "").strip()
               and not length_told(str(s["length"]), [given]) for s in scene.get("segments") or [])
