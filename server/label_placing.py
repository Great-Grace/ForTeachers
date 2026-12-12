"""Where a scene's labels go: beside the stroke or point they name, off every other stroke, label and dot.

The drawing (server/scene_drawing.py) records the strokes it draws in millimetres and asks the placer for each label;
the placer knows nothing of the scene model, only boxes, strokes and gaps.
"""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass
from itertools import pairwise

from server.drawing_base import label as _label
from server.typst_text import string as _string

WIDTH_MM, MAX_HEIGHT_MM, PAD_MM = 64.0, 56.0, 8.0  # the pad leaves a ring where labels can sit outside the figure

LABEL_GAP_MM = 0.5    # between two label boxes
INK_GAP_MM = 0.5      # from a length or curve label to any stroke but its own
OWN_GAP_MM = 0.4      # from a label to the stroke it names (it sits beside, never on it)
DOT_GAP_MM = 0.6      # from a label to a point dot
SEGMENT_MARGIN_MM = 0.05  # another segment must be this much nearer to take the label's own stroke from it
CURVE_POINT_GAP_MM = 4.0  # a curve label keeps this far from a named point
LEADER_GAP_MM = 1.6   # a leader label sits this far outside the figure
NAME_SIGHT_STOP_MM = 0.8  # a name's sight line to its dot stops this short of it (its own curves pass there)


def _estimate(text: str) -> tuple[float, float]:
    """A label's size in mm (8 pt) as it is printed, not as it is typed: `*` is not printed, sqrt(10) is a radical
    over 10, a fraction is as wide as its wider part and two lines tall, and = + - stand between spaces. Counting typed characters made
    4*sqrt(10)/5 twice its printed width, and it found no spot (live run J, 2026-12-06)."""
    shown = re.sub(r"sqrt\(([^()]*)\)", r"√\1", text).replace("*", "").replace(" ", "")
    if "/" in shown:
        top, bottom = shown.split("/", 1)
        return max(2.0, 1.75 * max(len(top.strip("()")), len(bottom.strip("()"))) + 0.6), 5.5
    spaced = sum(shown.count(op) for op in "=<>+") + shown[1:].count("-")  # binary operators get spaces
    return max(2.0, 1.75 * len(shown) + 1.2 * spaced), 3.6 if "√" in shown else 3.2


@dataclass(frozen=True)
class PlacedLabel:
    """One label in the drawing: what it is, its box in mm, and whether a leader line ties it to its segment."""
    kind: str  # "point", "length", "curve", "angle" or "axis"
    owner: str  # the point name, the segment name (AB), curve:<i>, or a mark's vertex
    content: str
    box: tuple[float, float, float, float]
    leader: bool = False
    # Identifies the label across frames of one staged scene (kind, owner, printed text), so a later frame puts it in
    # the same box; the leader line, when it has one, is redrawn at the same place.
    key: tuple[str, str, str] = ()
    leader_line: str | None = None


@dataclass(frozen=True)
class SceneLayout:
    """A drawn scene with what a geometric check needs: label boxes and the drawn segments in mm."""
    content: str
    labels: tuple[PlacedLabel, ...]
    dropped: tuple[tuple[str, str], ...]  # (label, why it is not drawn)
    notes: tuple[tuple[str, str], ...]    # (label, why it is crowded; it is drawn anyway)
    segments: tuple[tuple[str, tuple[float, float], tuple[float, float]], ...]
    points: tuple[tuple[str, tuple[float, float]], ...]
    circles: tuple[tuple[float, float, float], ...]
    shaded: tuple[tuple[tuple[float, float], ...], ...]
    width: float  # the right edge, grown past the canvas when a name stands there
    height: float
    strokes: tuple[tuple[str, tuple[tuple[float, float], ...]], ...] = ()  # every drawn line (owner, samples in mm)
    left: float = 0.0  # the drawing's left edge is at -left (a name standing past the canvas's left edge)


class Stroke:
    """A drawn line as sampled positions (mm), with the drawable it belongs to."""
    __slots__ = ("bbox", "owner", "points")

    def __init__(self, owner: str, points: list[tuple[float, float]]):
        self.owner = owner
        self.points = points
        self.bbox = (min(x for x, _ in points), min(y for _, y in points),
                     max(x for x, _ in points), max(y for _, y in points))


def _box_gap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Separation between two boxes in mm; 0 when they touch or overlap."""
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return math.hypot(dx, dy)


def _point_box_gap(x: float, y: float, box: tuple[float, float, float, float]) -> float:
    return math.hypot(max(box[0] - x, 0.0, x - box[2]), max(box[1] - y, 0.0, y - box[3]))


def _inside(box: tuple[float, float, float, float], width: float, height: float, margin: float = 0.0) -> bool:
    return box[0] >= margin and box[1] >= margin and box[2] <= width - margin and box[3] <= height - margin


def _segment_hits_box(a: tuple[float, float], b: tuple[float, float],
                      box: tuple[float, float, float, float]) -> bool:
    """Whether the segment a-b passes through the box (Liang-Barsky clipping)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    start, end = 0.0, 1.0
    for p, q in ((-dx, a[0] - box[0]), (dx, box[2] - a[0]), (-dy, a[1] - box[1]), (dy, box[3] - a[1])):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > end:
                return False
            start = max(start, t)
        else:
            if t < start:
                return False
            end = min(end, t)
    return start <= end


def _crosses(p: tuple[float, float], q: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> bool:
    """Whether segment p-q crosses segment a-b, counting an end of a-b that lies on p-q: strokes are sampled on a
    grid, and a label centred on a grid line passed straight through a sample of the x-axis (2026-12-05)."""
    def side(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
    return side(p, q, a) * side(p, q, b) <= 0 and side(a, b, p) * side(a, b, q) < 0


def _point_segment_gap(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _segment_gap(box: tuple[float, float, float, float], a: tuple[float, float],
                 b: tuple[float, float]) -> float:
    """Distance from a label box to a segment in mm; 0 when the segment runs through the box."""
    if _segment_hits_box(a, b, box):
        return 0.0
    gap = min(_point_box_gap(a[0], a[1], box), _point_box_gap(b[0], b[1], box))
    for corner in ((box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3])):
        gap = min(gap, _point_segment_gap(corner, a, b))
    return gap


def _collinear_inside(inner: tuple[tuple[float, float], tuple[float, float]],
                      outer: tuple[tuple[float, float], tuple[float, float]]) -> bool:
    """Whether segment inner lies on segment outer's line, within it (a length sharing another's stroke)."""
    (a, b), (c, d) = inner, outer
    dx, dy = d[0] - c[0], d[1] - c[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return False
    for p in (a, b):
        cross = abs((p[0] - c[0]) * dy - (p[1] - c[1]) * dx) / length
        along = ((p[0] - c[0]) * dx + (p[1] - c[1]) * dy) / (length * length)
        if cross > 0.3 or not -0.02 <= along <= 1.02:
            return False
    return True


def _in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    inside = False
    for (x0, y0), (x1, y1) in pairwise([*polygon, polygon[0]]):
        if (y0 > point[1]) != (y1 > point[1]) and point[0] < x0 + (x1 - x0) * (point[1] - y0) / (y1 - y0):
            inside = not inside
    return inside


INF = math.inf
# One cost scale for every candidate spot. A label that would read as another part of the figure is never placed
# there (INF): over a dot, nearer another segment or dot than its own, across its own line, off the sheet, on another
# label. Everything else is a price, so a crowded figure gets its least bad spot instead of losing the label.
W_DISTANCE = 0.5      # per millimetre farther than the nearest spot
W_DIRECTION = 2.0     # up to twice this when the spot points away from the label's preferred side
W_INK = 1.0           # per stroke sample within INK_GAP_MM of the box (the stroke grazes the label)
W_INK_INSIDE = 30.0   # per stroke sample through a point name (other labels are never placed across a stroke)
INK_THROUGH_MM = 0.2  # a stroke this near a box runs through it, as server/label_metrics.py counts it
W_DOT = 40.0          # a dot just outside the box, within DOT_GAP_MM
W_SIGHT = 40.0        # a line between a point's name and its dot
W_FACE = 60.0         # a length inside a shaded face it bounds, or inside a circle it is not part of
W_LEADER = 20.0       # a length outside the figure on a leader
W_LEADER_CROSS = 15.0  # per stroke sample a leader runs through
REPAIR_PASSES = 6
DROP = 1000.0         # a label left out, against which every spot's price is weighed
GRID_MM = 1.0
LEADER_ANCHORS = (0.5, 0.35, 0.65, 0.25, 0.75)  # where on its segment a leader may start, the middle first
LEADER_BESIDE_MM, LEADER_BESIDE_SAMPLES = 4.0, 24  # crossing a stroke straight passes 4 mm of it in about 16 samples
LEADER_SHIFTS = (0.0, -10.0, 10.0)  # a slanted leader, when a straight one runs beside an axis (live run K)
ON_STROKE_MM = 0.3  # a segment whose ends and middle are this close to another stroke lies on it
# A point name may stand past the canvas's left or right edge by this much, the drawing growing to hold it: a long
# coordinate name (A(2√5/5, 2√5/5)) found no spot beside its dot inside 64 mm and sat across the y-axis far from it
# (live run L, 2026-12-06). Each millimetre outside costs, so the canvas grows only when no spot inside is as good.
GROW_MM = 12.0
W_GROW = 1.5
W_LEADER_OFF_MIDDLE = 20  # a leader from off the middle, against one from the middle (0.25 off costs 5)
LEADER_ALONG_SAMPLES = 4  # leader samples (0.5 mm apart) beside one stroke: more runs along it, fewer cross it


class _Grid:
    """Stroke samples bucketed by millimetre cell, so a box asks only the samples near it."""

    def __init__(self, strokes: list[Stroke]):
        self.cells: dict[tuple[int, int], list[tuple[str, float, float]]] = {}
        for stroke in strokes:
            for x, y in stroke.points:
                self.cells.setdefault((int(x // GRID_MM), int(y // GRID_MM)), []).append((stroke.owner, x, y))

    def near(self, box: tuple[float, float, float, float], gap: float):
        for i in range(int((box[0] - gap) // GRID_MM), int((box[2] + gap) // GRID_MM) + 1):
            for j in range(int((box[1] - gap) // GRID_MM), int((box[3] + gap) // GRID_MM) + 1):
                for owner, x, y in self.cells.get((i, j), ()):
                    distance = _point_box_gap(x, y, box)
                    if distance < gap:
                        yield owner, x, y, distance


@dataclass
class _Candidate:
    box: tuple[float, float, float, float]
    cost: float
    leader: tuple[tuple[float, float], ...] = ()


@dataclass
class _Request:
    kind: str
    owner: str
    text: str
    content: str
    key: tuple[str, str, str]
    candidates: list[_Candidate]
    order: int
    failure: str                       # why it is left out when no spot is possible
    line: tuple[tuple[float, float], tuple[float, float]] | None = None  # a length's segment
    crowd: bool = False                # a point name is drawn crowded rather than left out


class _Placer:
    """Collects every label's candidate spots with their costs, then chooses one spot per label for the whole figure:
    the most constrained label first, then passes that move a label to a cheaper free spot or move one blocking label
    aside. Deterministic: candidates keep their order and ties go to the earlier one."""

    def __init__(self, width: float, height: float, strokes: list[Stroke], centre: tuple[float, float],
                 fixed: dict[tuple[str, str, str], tuple[tuple[float, float, float, float], str | None]]
                 | None = None):
        self.width, self.height = width, height
        self.strokes = strokes
        self.centre = centre
        # A later frame of a staged scene puts each label back in the box the full figure gave it.
        self.fixed = fixed
        self.segments: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {}
        self.circles: list[tuple[float, float, float]] = []  # centre (mm) and radius (mm)
        self.shaded: list[list[tuple[float, float]]] = []
        self.dots: dict[str, tuple[float, float, float, float]] = {}
        self.labels: list[PlacedLabel] = []
        self.leaders: list[str] = []
        self.dropped: list[tuple[str, str]] = []
        self.notes: list[tuple[str, str]] = []
        self.requests: list[_Request] = []
        self.grow: tuple[float, float] = (0.0, 0.0)  # mm the drawing extends past its left and right edges
        self._grid: _Grid | None = None

    # ---- what the drawing asks for

    def reserve(self, kind: str, owner: str, centre: tuple[float, float], size: tuple[float, float]) -> None:
        """Record a label drawn at a fixed spot so nothing else is placed over it."""
        self.labels.append(PlacedLabel(kind, owner, "", _box(centre, size)))

    def blocked(self, box: tuple[float, float, float, float], ignore: tuple[str, ...] = ("axis:", "guide")) -> bool:
        """Whether a label drawn at a fixed spot would touch a stroke (other than those named in `ignore`), a dot or
        a label already there. The strokes are read as they are now, since more are traced as the figure is drawn."""
        if any(not owner.startswith(ignore) for owner, _, _, _ in _Grid(self.strokes).near(box, 0.35)):
            return True
        if any(_box_gap(box, dot) < 0.3 for dot in self.dots.values()):
            return True
        return any(_box_gap(box, label.box) < 0.2 for label in self.labels)

    def put(self, kind: str, owner: str, text: str, content: str, box: tuple[float, float, float, float]) -> None:
        """A label at a spot the drawing chose itself (the origin's O at its corner); a later frame keeps the full
        figure's spot."""
        key = (kind, owner, text)
        if self.fixed is not None:
            self._fixed(key, text, kind, content)
            return
        self._add(kind, owner, content, box, key=key)

    def length(self, name: str, a: tuple[float, float], b: tuple[float, float], text: str):
        """A length beside its own segment; on a line another length shares, only from its middle. With no spot
        beside it, outside the figure on a leader."""
        size, content, key = _estimate(text), _label(text), ("length", name, text)
        if self.fixed is not None:
            return self._fixed(key, text, "length", content)
        # A shorter length drawn over this line leaves the same stroke: it is not an obstacle, it is this line.
        family = {f"segment:{other}" for other, segment in self.segments.items()
                  if other == name or _same_line(segment, (a, b))}
        family |= self._strokes_along(a, b)
        shared = any(other != name and _collinear_inside((c, d), (a, b)) for other, (c, d) in self.segments.items())
        normal = _unit((-(b[1] - a[1]), b[0] - a[0]))
        outward = self._outward(a, b, normal)
        candidates = []
        for centre, gap, along, side in _beside_spots(a, b, normal, outward, shared):
            box = _box(centre, size)
            cost = self._length_cost(box, name, family)
            if cost < INF:
                cost += W_DISTANCE * ((gap - 1.8) + abs(along - 0.5) * math.dist(a, b) * 0.3) + (side != outward)
            candidates.append(_Candidate(box, cost))
        candidates += self._leader_candidates(name, a, b, size, family)
        self._ask("length", name, text, content, key, candidates,
                  f"length {name}: no room beside the segment or around the figure", line=(a, b))
        return None

    def angle(self, vertex: str, at: tuple[float, float], mid: float, value: str, owner: str, sweep: float = 0.6):
        """An angle's value inside the angle, along its bisector or a little to either side."""
        size, content, key = _estimate(value + "°"), _label(f"{value}°"), ("angle", vertex, value)
        if self.fixed is not None:
            return self._fixed(key, value + "°", "angle", content)
        candidates = []
        for radius in (5.0, 6.0, 7.0, 8.2, 9.6, 11.2, 13.0):
            for turn in (0.0, 0.3, -0.3, 0.6, -0.6, 0.85, -0.85):
                direction = mid + turn * abs(sweep) / 2
                box = _box((at[0] + radius * math.cos(direction), at[1] + radius * math.sin(direction)), size)
                cost = self._angle_cost(box, owner, at)
                if cost < INF:
                    cost += W_DISTANCE * (radius - 5.0) + abs(turn) * 2
                candidates.append(_Candidate(box, cost))
        self._ask("angle", vertex, value + "°", content, key, candidates,
                  f"angle at {vertex}: no free spot inside the angle")
        return None

    def point(self, name: str, at: tuple[float, float], text: str, colour: str,
              direction: tuple[float, float], size: tuple[float, float], math: str = "") -> None:
        """A point name around its dot, on the side its lines leave open; `math` is its coordinates typeset (the
        name stays text, the coordinates are math so a fraction is stacked and a minus is a minus)."""
        if math:
            content = f"text(fill: rgb(\"{colour}\"), {{ {_string(text.split('(')[0])}; {math} }})"
        else:
            content = f"text(fill: rgb(\"{colour}\"), {_string(text)})"
        key = ("point", name, text)
        if self.fixed is not None:
            self._fixed(key, text, "point", content)
            return
        self._name("point", name, text, content, key, at, direction, size)

    def origin(self, at: tuple[float, float]) -> None:
        """The origin's O, placed like a point name: on the side the axes and curves through it leave open. A fixed
        spot put it on the line y=x through the origin (live run I, 2026-12-06)."""
        key = ("axis", "origin", "O")
        if self.fixed is not None:
            if key in self.fixed:
                self._fixed(key, "O", "axis", 'text("O")')
            return
        self._name("axis", "origin", "O", 'text("O")', key, at, (-0.7, 0.7), (2.0, 3.2), dot=None)

    def curve(self, index: int, visible: list[tuple[float, float]], text: str):
        """A curve label along the curve, beside it and away from named points."""
        size, content, key = _estimate(text), _label(text), ("curve", f"curve:{index}", text)
        if self.fixed is not None:
            return self._fixed(key, text, "curve", content)
        own = f"curve:{index}"
        candidates = []
        for rank, fraction in enumerate((0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.12, 0.88)):
            k = min(len(visible) - 1, max(0, round(fraction * (len(visible) - 1))))
            x, y = visible[k]
            before, after = visible[max(0, k - 2)], visible[min(len(visible) - 1, k + 2)]
            nx, ny = _unit((-(after[1] - before[1]), after[0] - before[0]))
            for gap in (2.2, 3.4, 5.0, 7.2, 10.0):
                for side in (1, -1):
                    box = _box((x + nx * side * gap, y + ny * side * gap), size)
                    cost = self._curve_cost(box, own)
                    if cost < INF:
                        cost += W_DISTANCE * (gap - 2.2) + 0.4 * rank
                    candidates.append(_Candidate(box, cost))
        self._ask("curve", own, text, content, key, candidates, f"curve {index}: no free spot along the curve")
        return None

    def solve(self) -> None:
        """Choose every collected label's spot together and write them out."""
        requests, self.requests = self.requests, []
        if requests:
            obstacles = list(self.labels)
            self._write(requests, _choose(requests, obstacles), obstacles)
        # a later frame of a staged scene puts its names back in the full figure's boxes, past the edge as there
        boxes = [label.box for label in self.labels]
        # how far the drawing grows to the left and right to hold the names placed past its edges
        self.grow = (max([0.0, *(-box[0] for box in boxes)]), max([0.0, *(box[2] - self.width for box in boxes)]))

    def _write(self, requests: list[_Request], chosen: dict[int, int | None], obstacles: list[PlacedLabel]) -> None:
        for request in requests:
            index = chosen.get(id(request))
            if index is None and request.crowd:
                index = self._crowded_spot(request, requests, chosen, obstacles)
                chosen[id(request)] = index
                self.notes.append((request.text, f"point {request.owner}: no spot clear of the other labels"))
            if index is None:
                self.dropped.append((request.text, request.failure))
                continue
            candidate = request.candidates[index]
            line = None
            if candidate.leader:
                start, end = candidate.leader[0], candidate.leader[-1]
                line = (f"place(line(start: ({start[0]:.2f}mm, {start[1]:.2f}mm), "
                        f"end: ({end[0]:.2f}mm, {end[1]:.2f}mm), stroke: 0.4pt + rgb(\"#777777\")))")
                self.leaders.append(line)
                self.strokes.append(Stroke(f"leader:{request.owner}", list(candidate.leader)))
            self._add(request.kind, request.owner, request.content, candidate.box, bool(candidate.leader),
                      request.key, line)

    # ---- costs of one spot, before the other labels are known

    def _grid_now(self) -> _Grid:
        if self._grid is None:
            self._grid = _Grid(self.strokes)
        return self._grid

    def _ink(self, box: tuple[float, float, float, float], skip: set[str], through: float = INF) -> float:
        """The price of the strokes near a box. A stroke through a length, angle or curve label reads as crossing it
        out (INF); a point name is never left out, so for it a stroke through costs `through` per sample and the
        name goes where it is crossed least."""
        cost = 0.0
        for owner, _, _, distance in self._grid_now().near(box, INK_GAP_MM):
            if owner in skip:
                continue
            if distance < INK_THROUGH_MM:  # printed glyphs reach a little past the estimated box
                if through == INF:
                    return INF
                cost += through
            else:
                cost += W_INK
        return cost

    def _touches(self, box: tuple[float, float, float, float], owner: str, gap: float) -> bool:
        return any(found == owner for found, _, _, _ in self._grid_now().near(box, gap))

    def _dots_cost(self, box: tuple[float, float, float, float], skip: str | None = None) -> float:
        cost = 0.0
        for owner, dot in self.dots.items():
            if owner == skip:
                continue
            gap = _box_gap(box, dot)
            if gap == 0.0:
                return INF  # a label over a dot reads as that point's
            if gap < DOT_GAP_MM:
                cost += W_DOT
        return cost

    def _length_cost(self, box: tuple[float, float, float, float], name: str, family: set[str]) -> float:
        if not _inside(box, self.width, self.height) or not self._nearest_own(box, name):
            return INF
        if self._touches(box, f"segment:{name}", OWN_GAP_MM):
            return INF  # beside its segment, never on it
        cost = self._dots_cost(box)
        if cost < INF:
            cost += self._ink(box, family)
            cost += W_FACE * (self._inside_shaded(box, name) + self._inside_foreign_circle(box, name))
        return cost

    def _angle_cost(self, box: tuple[float, float, float, float], owner: str, vertex: tuple[float, float]) -> float:
        if not _inside(box, self.width, self.height) or self._touches(box, owner, OWN_GAP_MM):
            return INF
        if self._crossed_to(_box_centre(box), vertex, owner):
            return INF  # past a side of the figure the value reads as another vertex's angle (60° by C, run H)
        cost = self._dots_cost(box)
        return cost + self._ink(box, {owner}) if cost < INF else INF

    def _crossed_to(self, centre: tuple[float, float], target: tuple[float, float], own: str) -> bool:
        """Whether a stroke other than `own` crosses the line from a label to what it names. The line stops short of
        its target, where strokes through that point pass: a circumcircle through an angle's vertex dropped 120°."""
        length = math.dist(centre, target)
        if length <= NAME_SIGHT_STOP_MM:
            return False
        t = 1 - NAME_SIGHT_STOP_MM / length
        target = (centre[0] + (target[0] - centre[0]) * t, centre[1] + (target[1] - centre[1]) * t)
        span = (min(centre[0], target[0]), min(centre[1], target[1]),
                max(centre[0], target[0]), max(centre[1], target[1]))
        return any(_crosses(centre, target, a, b) for stroke in self.strokes
                   if stroke.owner != own and _box_gap(stroke.bbox, span) == 0.0
                   for a, b in pairwise(stroke.points))

    def _curve_cost(self, box: tuple[float, float, float, float], own: str) -> float:
        if not _inside(box, self.width, self.height) or self._touches(box, own, OWN_GAP_MM):
            return INF
        if any(_box_gap(box, dot) < CURVE_POINT_GAP_MM for dot in self.dots.values()):
            return INF  # a curve label never lands by a named point
        if not self._nearest_is_own(box, own):
            return INF
        return self._ink(box, {own})

    def _name_cost(self, box: tuple[float, float, float, float], name: str,
                   dot: tuple[float, float, float, float] | None) -> float:
        if box[1] < 0 or box[3] > self.height or box[0] < -GROW_MM or box[2] > self.width + GROW_MM:
            return INF
        cost = self._dots_cost(box, skip=name) + W_GROW * (max(0.0, -box[0]) + max(0.0, box[2] - self.width))
        if cost == INF:
            return INF
        if dot is not None:
            # nearer its own dot than any other: B(7, 0) and D(8, 0) had their names between them, each beside the
            # other's dot, and read swapped (2026-12-05)
            if not all(_box_gap(box, other) > _box_gap(box, dot) for owner, other in self.dots.items()
                       if owner != name):
                return INF
            # no line between the name and its dot: A(-2, -6) sat above the x-axis, its dot below (2026-12-05)
            if self._sight_blocked(_box_centre(box), _box_centre(dot)):
                cost += W_SIGHT
        return cost + self._ink(box, set(), through=W_INK_INSIDE)

    def _sight_blocked(self, centre: tuple[float, float], dot: tuple[float, float]) -> bool:
        """Whether a stroke crosses the line from a name to its dot; it stops short of the dot, where the point's own
        lines pass."""
        length = math.dist(centre, dot)
        if length <= NAME_SIGHT_STOP_MM:
            return False
        t = 1 - NAME_SIGHT_STOP_MM / length
        near = (centre[0] + (dot[0] - centre[0]) * t, centre[1] + (dot[1] - centre[1]) * t)
        box = (min(centre[0], near[0]), min(centre[1], near[1]), max(centre[0], near[0]), max(centre[1], near[1]))
        return any(_point_segment_gap((x, y), centre, near) < 0.3 for _, x, y, _ in self._grid_now().near(box, 0.3))

    def _name(self, kind: str, name: str, text: str, content: str, key: tuple[str, str, str],
              at: tuple[float, float], direction: tuple[float, float], size: tuple[float, float],
              dot: tuple[float, float, float, float] | None | str = "own") -> None:
        own_dot = self.dots.get(name) if dot == "own" else None
        preferred = self._open_direction(at, direction)
        candidates = []
        for _, gap, centre in _name_spots(at, preferred, size):
            box = _box(centre, size)
            cost = self._name_cost(box, name, own_dot)
            if cost < INF:
                away = _unit((centre[0] - at[0], centre[1] - at[1]))
                cost += W_DISTANCE * 2 * (gap - 2.8) + W_DIRECTION * (1 - away[0] * preferred[0] - away[1] * preferred[1])
            candidates.append(_Candidate(box, cost))
        self._ask(kind, name, text, content, key, candidates, f"point {name}: no spot", crowd=True)

    def _open_direction(self, at: tuple[float, float], fallback: tuple[float, float]) -> tuple[float, float]:
        """The middle of the widest angle the strokes near a point leave empty (its lines' opposite side); the
        fallback (away from the figure's centre) when nothing passes near."""
        ring = (at[0] - 4.0, at[1] - 4.0, at[0] + 4.0, at[1] + 4.0)
        angles = sorted(math.atan2(y - at[1], x - at[0]) for _, x, y, _ in self._grid_now().near(ring, 0.0)
                        if 1.0 <= math.dist((x, y), at) <= 4.0)
        if len(angles) < 2:
            return fallback
        gaps = [(angles[(k + 1) % len(angles)] - angle) % (2 * math.pi) or 2 * math.pi
                for k, angle in enumerate(angles)]
        widest = max(range(len(gaps)), key=lambda k: (round(gaps[k], 3), -k))
        if gaps[widest] < math.pi / 3:
            return fallback
        middle = angles[widest] + gaps[widest] / 2
        open_side = (math.cos(middle), math.sin(middle))
        # between two equally open sides, the one away from the figure's centre
        return _unit((open_side[0] * 2 + fallback[0] * 0.3, open_side[1] * 2 + fallback[1] * 0.3))

    def _leader_candidates(self, name: str, a: tuple[float, float], b: tuple[float, float],
                           size: tuple[float, float], family: set[str]) -> list[_Candidate]:
        """Spots outside the figure on each side, tied to the segment by a leader: from its middle first, else from a
        point further along it. A chord through the origin has both axes through its middle, so every leader from
        there ran along an axis and the length 4√10/5 was left out (live run K, 2026-12-06)."""
        along = _unit((b[0] - a[0], b[1] - a[1]))
        found = []
        for t, side, shift in itertools.product(LEADER_ANCHORS, ("top", "bottom", "right", "left"), LEADER_SHIFTS):
            anchor = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            cx, cy, box = self._outside(anchor, size, side, shift)
            away = _unit((cx - anchor[0], cy - anchor[1]))
            if abs(away[0] * along[0] + away[1] * along[1]) > 0.94 or not _inside(box, self.width, self.height, 0.2):
                continue  # a leader along the line reads as the line itself
            line = _leader_samples(anchor, box)
            cost = self._dots_cost(box)
            if cost == INF:
                continue
            near: dict[str, int] = {}
            for x, y in line:
                for owner in {found_owner for found_owner, _, _, _ in self._grid_now().near((x, y, x, y), 0.3)}:
                    near[owner] = near.get(owner, 0) + 1
            if any(count > LEADER_ALONG_SAMPLES for count in near.values()):
                continue  # a leader running along a stroke reads as that stroke drawn on (live run H, 2026-12-06)
            beside: dict[str, int] = {}
            for x, y in line:
                for owner in {found_owner for found_owner, _, _, _ in self._grid_now().near((x, y, x, y), LEADER_BESIDE_MM)}:
                    if owner not in family:
                        beside[owner] = beside.get(owner, 0) + 1
            if any(count > LEADER_BESIDE_SAMPLES for count in beside.values()):
                continue  # a leader close beside a stroke reads as a second line drawn by it (live run K, 2026-12-06)
            crossed = sum(count for owner, count in near.items() if owner not in family)
            cost += (W_LEADER + W_DISTANCE * 0.5 * math.dist((cx, cy), anchor) + (0 if side in ("top", "bottom") else 6)
                     + W_LEADER_OFF_MIDDLE * abs(t - 0.5)
                     + W_LEADER_CROSS * crossed + self._ink(box, family))
            found.append(_Candidate(box, cost, tuple(line)))
        return found

    def _ask(self, kind: str, owner: str, text: str, content: str, key: tuple[str, str, str],
             candidates: list[_Candidate], failure: str, *, line=None, crowd: bool = False) -> None:
        self.requests.append(_Request(kind, owner, text, content, key, candidates, len(self.requests), failure,
                                      line, crowd))

    def _crowded_spot(self, request: _Request, requests: list[_Request], chosen: dict[int, int | None],
                      obstacles: list[PlacedLabel]) -> int:
        """A name with no clear spot goes where it covers the least: off the sheet worst, then the area it shares
        with other labels and dots, then its own cost. Before, a crowded name went to the first spot and covered
        the chord length 10 (live run H, 2026-12-06)."""
        boxes = [label.box for label in obstacles] + [
            other.candidates[chosen[id(other)]].box for other in requests
            if other is not request and chosen.get(id(other)) is not None]
        boxes += [dot for owner, dot in self.dots.items() if owner != request.owner]

        def badness(index: int) -> float:
            box = request.candidates[index].box
            outside = 0.0 if _inside(box, self.width, self.height) else 1e6
            covered = sum(_overlap(box, other) for other in boxes)
            own = request.candidates[index].cost
            return outside + covered * 100 + (own if own < INF else 500)

        return min(range(len(request.candidates)), key=badness)

    # ---- unchanged geometry of the figure

    def _strokes_along(self, a: tuple[float, float], b: tuple[float, float]) -> set[str]:
        """The other strokes this segment lies on: a chord AB on the drawn line y = x is that line's stroke, so the
        line is no more an obstacle to AB's length than the segment itself (live run K, 2026-12-06)."""
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        pieces: dict[str, list] = {}
        for stroke in self.strokes:  # a curve is stored as many short strokes of one owner
            if not stroke.owner.startswith("segment:"):
                pieces.setdefault(stroke.owner, []).extend(pairwise(stroke.points))
        return {owner for owner, parts in pieces.items()
                if all(min(_point_segment_gap(p, c, d) for c, d in parts) < ON_STROKE_MM for p in (a, middle, b))}

    def _nearest_own(self, box: tuple[float, float, float, float], name: str) -> bool:
        a, b = self.segments[name]
        own = _segment_gap(box, a, b)
        for other, (c, d) in self.segments.items():
            if other == name or _same_line((c, d), (a, b)):
                continue
            if _segment_gap(box, c, d) < own - SEGMENT_MARGIN_MM:
                return False
        return True

    def _inside_shaded(self, box: tuple[float, float, float, float], name: str) -> bool:
        """A label never sits inside a shaded face its own segment bounds (there it would read as an area)."""
        a, b = self.segments[name]
        corners = [(box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3]),
                   ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)]
        for polygon in self.shaded:
            if not any(_in_polygon(corner, polygon) for corner in corners):
                continue
            on_edge = any(_point_segment_gap(a, p, q) < 0.6 and _point_segment_gap(b, p, q) < 0.6
                          for p, q in pairwise([*polygon, polygon[0]]))
            if on_edge:
                return True
        return False

    def _inside_foreign_circle(self, box: tuple[float, float, float, float], name: str) -> bool:
        """A length label never sits inside a circle its own segment is not part of (it would read as an area)."""
        a, b = self.segments[name]
        corners = [(box[0], box[1]), (box[0], box[3]), (box[2], box[1]), (box[2], box[3])]
        for cx, cy, radius in self.circles:
            if all(math.dist(point, (cx, cy)) <= radius + 0.5 for point in (a, b)):
                continue  # the segment itself lies in the circle: a chord or radius label belongs there
            if all(math.dist(corner, (cx, cy)) < radius - 0.5 for corner in corners):
                return True
        return False

    def _nearest_is_own(self, box: tuple[float, float, float, float], own: str) -> bool:
        """Whether the label's own stroke is nearer to it than every other stroke but the axes, with nothing (an axis
        included) between the label and its curve: y=e^x was printed under the x-axis and y=1 between the line y=1
        and the curve (2026-12-05)."""
        mine = min((_point_box_gap(x, y, box) for stroke in self.strokes if stroke.owner == own
                    for x, y in stroke.points), default=math.inf)
        if mine == math.inf:
            return True
        if any(owner != own and not owner.startswith("axis:") and distance <= mine
               for owner, _, _, distance in self._grid_now().near(box, mine + 1e-9)):
            return False
        centre = _box_centre(box)
        nearest = min((point for stroke in self.strokes if stroke.owner == own for point in stroke.points),
                      key=lambda point: math.dist(point, centre))
        return not self._crossed_to(centre, nearest, own)

    def _fixed(self, key: tuple[str, str, str], text: str, kind: str, content: str) -> PlacedLabel | None:
        """The label at the box the full figure chose for it, or None when it had no place there."""
        if self.fixed is None:
            return None
        entry = self.fixed.get(key)
        if entry is None:
            self.dropped.append((text, f"{kind} label had no place in the full figure"))
            return None
        box, line = entry
        if line:
            self.leaders.append(line)
        return self._add(kind, key[1], content, box, line is not None, key, line)

    def _add(self, kind: str, owner: str, content: str, box: tuple[float, float, float, float],
             leader: bool = False, key: tuple[str, str, str] = (), leader_line: str | None = None) -> PlacedLabel:
        label = PlacedLabel(kind, owner, content, box, leader, key, leader_line)
        self.labels.append(label)
        return label

    def _outward(self, a: tuple[float, float], b: tuple[float, float], normal: tuple[float, float]) -> int:
        """The side of a-b (along its normal) a length label prefers: away from the figure's centre."""
        nx, ny = normal
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        lean = (mx - self.centre[0]) * nx + (my - self.centre[1]) * ny
        return (1 if lean >= 0 else -1) if abs(lean) > 1e-9 else (1 if ny < 0 else -1)

    def _outside(self, anchor: tuple[float, float], size: tuple[float, float],
                 side: str, shift: float = 0.0) -> tuple[float, float, tuple[float, float, float, float]]:
        """A spot past the figure on one side, across from the anchor or `shift` mm along that side from there."""
        x0, y0, x1, y1 = PAD_MM, PAD_MM, self.width - PAD_MM, self.height - PAD_MM
        half_w, half_h = size[0] / 2, size[1] / 2
        if side in ("top", "bottom"):
            cx = min(max(anchor[0] + shift, x0 + half_w + 1), x1 - half_w - 1)
            cy = y0 - LEADER_GAP_MM - half_h if side == "top" else y1 + LEADER_GAP_MM + half_h
        else:
            cy = min(max(anchor[1] + shift, y0 + half_h + 1), y1 - half_h - 1)
            cx = x0 - LEADER_GAP_MM - half_w if side == "left" else x1 + LEADER_GAP_MM + half_w
        return cx, cy, _box((cx, cy), size)


def _overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _side(line, point) -> float:
    (a, b) = line
    return (point[0] - a[0]) * (b[1] - a[1]) - (point[1] - a[1]) * (b[0] - a[0])


def _clash(first: _Request, one: _Candidate, second: _Request, other: _Candidate) -> bool:
    """Whether two chosen spots read wrongly together: the boxes touch, a leader runs through the other label, or
    two lengths on one line sit on the same side of it (each must read as its own length)."""
    if _box_gap(one.box, other.box) < LABEL_GAP_MM:
        return True
    for leader, box in ((one.leader, other.box), (other.leader, one.box)):
        if leader and any(_point_box_gap(x, y, box) < 0.4 for x, y in leader):
            return True
    if (first.kind == second.kind == "length" and first.line and second.line and not one.leader
            and not other.leader and _same_line(first.line, second.line)):
        return _side(first.line, _box_centre(one.box)) * _side(first.line, _box_centre(other.box)) >= 0
    return False


def _choose(requests: list[_Request], obstacles: list[PlacedLabel]) -> dict[int, int | None]:
    """One candidate per request, or None. The most constrained label is placed first at its cheapest free spot; then
    each pass moves a label to a cheaper spot, pushing aside the one label in its way when the two together cost
    less. Every move lowers the total (a label left out costs DROP), so the passes end."""
    fixed = [_Candidate(label.box, 0.0) for label in obstacles]
    blank = _Request("axis", "", "", "", (), [], -1, "")
    open_ = {id(r): [i for i, c in enumerate(r.candidates) if c.cost < INF
                     and not any(_clash(r, c, blank, f) for f in fixed)] for r in requests}
    for r in requests:
        open_[id(r)].sort(key=lambda i, r=r: (r.candidates[i].cost, i))
    by_id = {id(r): r for r in requests}
    order = sorted(requests, key=lambda r: (len(open_[id(r)]), r.order))
    chosen: dict[int, int | None] = {}

    def price(r: _Request, i: int | None) -> float:
        return DROP if i is None else r.candidates[i].cost

    def blockers(r: _Request, i: int) -> list[int]:
        c = r.candidates[i]
        return [q for q, j in chosen.items() if j is not None and q != id(r)
                and _clash(r, c, by_id[q], by_id[q].candidates[j])]

    def best(r: _Request) -> int | None:
        return next((i for i in open_[id(r)] if not blockers(r, i)), None)

    for r in order:
        chosen[id(r)] = best(r)
    for _ in range(REPAIR_PASSES):
        changed = False
        for r in order:
            here = chosen[id(r)]
            for i in open_[id(r)]:
                if price(r, i) >= price(r, here) - 1e-9:
                    break
                found = blockers(r, i)
                if not found:
                    chosen[id(r)], changed = i, True
                    break
                if len(found) != 1:
                    continue
                q = by_id[found[0]]
                held = chosen[id(q)]
                chosen[id(r)], chosen[id(q)] = i, None
                moved = best(q)
                if price(r, i) + price(q, moved) < price(r, here) + price(q, held) - 1e-9:
                    chosen[id(q)], changed = moved, True
                    break
                chosen[id(r)], chosen[id(q)] = here, held
            if changed and chosen[id(r)] != here:
                continue
        if not changed:
            break
    return chosen


def _beside_spots(a: tuple[float, float], b: tuple[float, float], normal: tuple[float, float], outward: int,
                  shared: bool):
    """Where a length label is tried beside its segment a-b: nearest first, the middle first, the outward side
    first. On a line another length shares only the middle counts."""
    length = math.dist(a, b)
    for gap in (1.8, 2.4, 3.5, 4.8, 6.4, 8.2):
        for along in (0.5, 0.42, 0.58, 0.34, 0.66, 0.26, 0.74, 0.18, 0.82):
            if shared and abs(along - 0.5) * length > 1.0:
                continue
            px, py = a[0] + (b[0] - a[0]) * along, a[1] + (b[1] - a[1]) * along
            for side in (outward, -outward):
                yield (px + normal[0] * side * gap, py + normal[1] * side * gap), gap, along, side


def _leader_samples(anchor: tuple[float, float], box: tuple[float, float, float, float]) -> list[tuple[float, float]]:
    """The leader from a label box to the middle of its segment, one sample per half millimetre."""
    start = (min(max(anchor[0], box[0]), box[2]), min(max(anchor[1], box[1]), box[3]))
    steps = max(1, int(math.dist(start, anchor) / 0.5))
    return [(start[0] + (anchor[0] - start[0]) * k / steps, start[1] + (anchor[1] - start[1]) * k / steps)
            for k in range(steps + 1)]


def _name_spots(at: tuple[float, float], direction: tuple[float, float],
                size: tuple[float, float]) -> list[tuple[float, float, tuple[float, float]]]:
    """Where a point name is tried around its dot: eight directions at four distances, nearest first and at one
    distance the direction away from the figure's centre first. Direction first sent a long name such as A(-2, 0)
    to the far ring on the outward side, where it read as another point's (2026-12-05)."""
    spots = []
    for gap in (2.8, 4.2, 5.8, 7.4):
        for t in range(8):
            ux, uy = math.cos(t * math.pi / 4), math.sin(t * math.pi / 4)
            reach = gap + abs(ux) * size[0] / 2 + abs(uy) * size[1] / 2
            spots.append((-(ux * direction[0] + uy * direction[1]), gap, (at[0] + ux * reach, at[1] + uy * reach)))
    spots.sort(key=lambda spot: (spot[1], spot[0]))
    return spots


def _same_line(first: tuple[tuple[float, float], tuple[float, float]],
               second: tuple[tuple[float, float], tuple[float, float]]) -> bool:
    """Whether one segment lies within the other on one line: two lengths drawn over the same stroke."""
    return _collinear_inside(first, second) or _collinear_inside(second, first)


def _box_centre(box: tuple[float, float, float, float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _nearer_problems(label: PlacedLabel, drawn: dict) -> list[str]:
    a, b = drawn[label.owner]
    own = _segment_gap(label.box, a, b)
    return [f"length label on {label.owner} is nearer {other} than its own segment"
            for other, (c, d) in drawn.items()
            if other != label.owner and not _same_line((c, d), (a, b))
            and _segment_gap(label.box, c, d) < own - 0.05]


def _shaded_problems(label: PlacedLabel, drawn: dict, shaded) -> list[str]:
    a, b = drawn[label.owner]
    corners = [(label.box[0], label.box[1]), (label.box[0], label.box[3]),
               (label.box[2], label.box[1]), (label.box[2], label.box[3])]
    problems = []
    for polygon in shaded:
        if not any(_in_polygon(corner, list(polygon)) for corner in corners):
            continue
        if any(_point_segment_gap(a, p, q) < 0.6 and _point_segment_gap(b, p, q) < 0.6
               for p, q in pairwise([*polygon, polygon[0]])):
            problems.append(f"length label on {label.owner} sits inside the shaded face it bounds")
    return problems


def _side_problems(label: PlacedLabel, lengths: list[PlacedLabel], drawn: dict) -> list[str]:
    """Two lengths on one line read as their own lengths only when their labels lie on opposite sides."""
    a, b = drawn[label.owner]
    centre = _box_centre(label.box)
    problems = []
    for other in lengths:
        if other is label or other.owner not in drawn:
            continue
        if other.owner == label.owner or not _same_line(drawn[other.owner], (a, b)):
            continue
        there = _box_centre(other.box)
        here_side = (centre[0] - a[0]) * (b[1] - a[1]) - (centre[1] - a[1]) * (b[0] - a[0])
        there_side = (there[0] - a[0]) * (b[1] - a[1]) - (there[1] - a[1]) * (b[0] - a[0])
        if here_side * there_side >= 0:
            problems.append(f"length labels on {label.owner} and {other.owner} sit on the same side of the line")
    return problems


def label_problems(layout: SceneLayout) -> list[str]:
    """Every way a placed label reads as another part of the figure: a length nearer another segment or on a
    shared line without a leader, or a label over a point name. Leaders are tied to their own segment by the line."""
    problems = []
    drawn = {name: (a, b) for name, a, b in layout.segments}
    lengths = [label for label in layout.labels if label.kind == "length" and not label.leader]
    for label in lengths:
        problems += _nearer_problems(label, drawn)
        problems += _shaded_problems(label, drawn, layout.shaded)
        problems += _side_problems(label, lengths, drawn)
    points = [label for label in layout.labels if label.kind == "point"]
    for label in layout.labels:
        for point in points:
            if label is not point and _box_gap(label.box, point.box) < 0.05:
                problems.append(f"{label.kind} label overlaps the point label {point.owner}")
    return problems


def _box(centre: tuple[float, float], size: tuple[float, float]) -> tuple[float, float, float, float]:
    return (centre[0] - size[0] / 2, centre[1] - size[1] / 2, centre[0] + size[0] / 2, centre[1] + size[1] / 2)


def _unit(v: tuple[float, float]) -> tuple[float, float]:
    norm = math.hypot(*v) or 1.0
    return v[0] / norm, v[1] / norm
