"""The sheet one scene is drawn on: where a scene coordinate lands in millimetres, which elements a frame shows, and
how each is stroked and coloured.

The drawing (server/scene_drawing.py) walks the scene's elements kind by kind; everything they share is here, so the
choice of stroke (ink, auxiliary dashes, the amber of a stage's additions) is made in one place.
"""

from __future__ import annotations

import math
from itertools import pairwise

from server.label_placing import PAD_MM, Stroke, _Placer

INK, AUX, SHADE = "#222222", "#1F6F5C", "#E4E8E3"
NEW = "#B45309"        # an element the current stage adds (amber, distinct from the green auxiliary lines)
SHADE_NEW = "#CDDCC9"  # a shaded face the current stage adds, a little stronger than the earlier shading

SOLID = f"0.8pt + rgb(\"{INK}\")"
DASHED = f"(paint: rgb(\"{AUX}\"), thickness: 0.7pt, dash: \"dashed\")"
FRESH_SOLID = f"0.9pt + rgb(\"{NEW}\")"
FRESH_DASHED = f"(paint: rgb(\"{NEW}\"), thickness: 0.8pt, dash: \"dashed\")"
CURVE_INK = f"0.9pt + rgb(\"{INK}\")"

Spot = tuple[float, float]


def mm(v: float) -> str:
    return f"{v:.2f}mm"


def line(a: Spot, b: Spot, stroke: str) -> str:
    """A straight stroke between two drawing positions (mm)."""
    return f"place(line(start: ({mm(a[0])}, {mm(a[1])}), end: ({mm(b[0])}, {mm(b[1])}), stroke: {stroke}))"


def polyline(spots: list[Spot], stroke: str) -> str:
    """An open stroke through drawing positions (mm)."""
    moves = ", ".join(f"curve.{'move' if i == 0 else 'line'}(({mm(x)}, {mm(y)}))" for i, (x, y) in enumerate(spots))
    return f"place(curve(stroke: {stroke}, {moves}))"


class Canvas:
    """One frame of a scene being drawn: the Typst lines so far, the strokes they left (mm) and the label placer."""

    def __init__(self, view: tuple[float, float, float, float], scale: tuple[float, float], centre: Spot,
                 frame: int | None, staged: bool,
                 fixed: dict[tuple[str, str, str], tuple[tuple[float, float, float, float], str | None]] | None):
        self.x0, self.x1, self.y0, self.y1 = view
        self.sx, self.sy = scale
        self.width = (self.x1 - self.x0) * self.sx + 2 * PAD_MM
        self.height = (self.y1 - self.y0) * self.sy + 2 * PAD_MM
        self.centre = centre  # in scene coordinates: the middle of the points, or of the view without any
        self.frame, self.staged = frame, staged
        self.out: list[str] = []
        self.strokes: list[Stroke] = []  # drawn line positions in mm, so labels can keep off them
        self.placer = _Placer(self.width, self.height, self.strokes, centre=self.at(centre), fixed=fixed)

    def px(self, x: float) -> float:
        return PAD_MM + (x - self.x0) * self.sx

    def py(self, y: float) -> float:
        return PAD_MM + (self.y1 - y) * self.sy

    def at(self, point: Spot) -> Spot:
        return self.px(point[0]), self.py(point[1])

    def shown(self, item) -> bool:
        return not self.staged or self.frame is None or item.stage <= self.frame

    def fresh(self, item) -> bool:
        """Whether this frame's stage is the one that adds the element."""
        return self.staged and self.frame is not None and self.frame > 0 and item.stage == self.frame

    def stroke(self, item, plain: str = SOLID, aux: bool | None = None) -> str:
        """How an element is stroked: this stage's additions in the new colour, auxiliary lines dashed. `aux` says
        so for an element that carries no such flag (a polygon's outline never is, a conic's guide lines always)."""
        dashed = item.aux if aux is None else aux
        if self.fresh(item):
            return FRESH_DASHED if dashed else FRESH_SOLID
        return DASHED if dashed else plain

    def colour(self, item, aux: bool = False) -> str:
        """The colour of an element's dot, mark or name."""
        return NEW if self.fresh(item) else AUX if aux else INK

    def shade(self, item) -> str:
        return SHADE_NEW if self.fresh(item) else SHADE

    def trace(self, owner: str, a: Spot, b: Spot) -> None:
        """Record a drawn stroke between two drawing positions (mm), one sample per half millimetre."""
        steps = max(1, int(math.dist(a, b) / 0.5))
        self.strokes.append(Stroke(owner, [(a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps)
                                           for k in range(steps + 1)]))

    def path(self, coords: list[Spot], stroke: str, owner: str, fill: str | None = None,
             closed: bool = False) -> str:
        """A stroke through scene coordinates, recorded unless it is only a fill."""
        px, py = self.px, self.py
        if stroke != "none":
            drawn = [(px(x), py(y)) for x, y in coords] + ([(px(coords[0][0]), py(coords[0][1]))] if closed else [])
            for a, b in pairwise(drawn):
                self.trace(owner, a, b)
        moves = [f"curve.move(({mm(px(coords[0][0]))}, {mm(py(coords[0][1]))}))"]
        moves += [f"curve.line(({mm(px(x))}, {mm(py(y))}))" for x, y in coords[1:]]
        if closed:
            moves.append("curve.close()")
        fill_part = f"fill: rgb(\"{fill}\"), " if fill else ""
        return f"place(curve({fill_part}stroke: {stroke}, {', '.join(moves)}))"
