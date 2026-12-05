"""Where a scene's labels go: beside the stroke or point they name, off every other stroke, label and dot.

The drawing (server/scene_drawing.py) records the strokes it draws in millimetres and asks the placer for each label;
the placer knows nothing of the scene model, only boxes, strokes and gaps.
"""

from __future__ import annotations

import math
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
    """A label's rough size in mm (8 pt): fractions stand taller."""
    tall = "/" in text or "sqrt" in text
    return max(2.0, 1.75 * len(text.replace("sqrt", "√"))), 5.5 if tall else 3.2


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
    width: float
    height: float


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


class _Placer:
    """Places labels so each length stays beside its own segment and no label lands on another."""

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

    def reserve(self, kind: str, owner: str, centre: tuple[float, float], size: tuple[float, float]) -> None:
        """Record a label drawn at a fixed spot so nothing else is placed over it."""
        self.labels.append(PlacedLabel(kind, owner, "", _box(centre, size)))

    def _ink_near(self, box: tuple[float, float, float, float], gap: float, *, skip: set[str] | None = None,
                  only: str | None = None) -> bool:
        skipped = skip or set()
        for stroke in self.strokes:
            if stroke.owner in skipped or (only is not None and stroke.owner != only):
                continue
            if _box_gap(box, stroke.bbox) >= gap:
                continue
            if any(_point_box_gap(x, y, box) < gap for x, y in stroke.points):
                return True
        return False

    def _crowded(self, box: tuple[float, float, float, float], skip: set[str], own: str | None = None) -> bool:
        """Whether this box covers another label, a point dot, or a stroke (its own stroke only when `own` is on it)."""
        if any(_box_gap(box, label.box) < LABEL_GAP_MM for label in self.labels):
            return True
        if any(_box_gap(box, dot) < DOT_GAP_MM for dot in self.dots.values()):
            return True
        if self._ink_near(box, INK_GAP_MM, skip=skip):
            return True
        return own is not None and self._ink_near(box, OWN_GAP_MM, only=own)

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
        """The side of a-b (along its normal) a length label tries first: away from the figure's centre, or
        opposite the label of a length that shares the line, so each reads as its own length."""
        nx, ny = normal
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        lean = (mx - self.centre[0]) * nx + (my - self.centre[1]) * ny
        outward = (1 if lean >= 0 else -1) if abs(lean) > 1e-9 else (1 if ny < 0 else -1)
        for other in self.labels:
            if other.kind != "length" or other.leader or other.owner not in self.segments:
                continue
            if not _same_line(self.segments[other.owner], (a, b)):
                continue
            cx, cy = (other.box[0] + other.box[2]) / 2, (other.box[1] + other.box[3]) / 2
            return -1 if (cx - a[0]) * nx + (cy - a[1]) * ny > 0 else 1
        return outward

    def _beside_free(self, box: tuple[float, float, float, float], name: str, family: set[str]) -> bool:
        """Whether a length label can sit in this box beside its segment."""
        if not _inside(box, self.width, self.height):
            return False
        if self._crowded(box, family, own=f"segment:{name}") or self._inside_shaded(box, name):
            return False
        return not self._inside_foreign_circle(box, name) and self._nearest_own(box, name)

    def length(self, name: str, a: tuple[float, float], b: tuple[float, float], text: str):
        """A length beside its own segment. On a line another length shares it stays at the middle; with no free
        spot beside the segment it goes outside on a leader, and with no room there it is left out with a reason."""
        size = _estimate(text)
        content = _label(text)
        key = ("length", name, text)
        if self.fixed is not None:
            return self._fixed(key, text, "length", content)
        # A shorter length drawn over this line leaves the same stroke: it is not an obstacle, it is this line.
        family = {f"segment:{other}" for other, segment in self.segments.items()
                  if other == name or _same_line(segment, (a, b))}
        # On a line another length shares, the label only says the longer length from its middle.
        shared = any(other != name and _collinear_inside((c, d), (a, b)) for other, (c, d) in self.segments.items())
        normal = _unit((-(b[1] - a[1]), b[0] - a[0]))
        for centre in _beside_spots(a, b, normal, self._outward(a, b, normal), shared):
            box = _box(centre, size)
            if self._beside_free(box, name, family):
                return self._add("length", name, content, box, key=key)
        return self._leader(name, a, b, text, size, content, family, key)

    def _outside(self, anchor: tuple[float, float], size: tuple[float, float],
                 side: str) -> tuple[float, float, tuple[float, float, float, float]]:
        x0, y0, x1, y1 = PAD_MM, PAD_MM, self.width - PAD_MM, self.height - PAD_MM
        half_w, half_h = size[0] / 2, size[1] / 2
        if side in ("top", "bottom"):
            cx = min(max(anchor[0], x0 + half_w + 1), x1 - half_w - 1)
            cy = y0 - LEADER_GAP_MM - half_h if side == "top" else y1 + LEADER_GAP_MM + half_h
        else:
            cy = min(max(anchor[1], y0 + half_h + 1), y1 - half_h - 1)
            cx = x0 - LEADER_GAP_MM - half_w if side == "left" else x1 + LEADER_GAP_MM + half_w
        return cx, cy, _box((cx, cy), size)

    def _leader_box_free(self, box: tuple[float, float, float, float]) -> bool:
        if not _inside(box, self.width, self.height, 0.2):
            return False
        if any(_box_gap(box, other.box) < LABEL_GAP_MM for other in self.labels):
            return False
        return not any(_box_gap(box, dot) < DOT_GAP_MM for dot in self.dots.values())

    def _leader_line_free(self, line: list[tuple[float, float]], family: set[str]) -> bool:
        if any(_point_box_gap(x, y, other.box) < 0.4 for x, y in line for other in self.labels):
            return False  # the leader would run through another label
        # a leader across the figure reads as another line
        return not any(_point_box_gap(x, y, stroke.bbox) < 0.3 for x, y in line for stroke in self.strokes
                       if stroke.owner not in family)

    def _leader(self, name: str, a: tuple[float, float], b: tuple[float, float], text: str,
                size: tuple[float, float], content: str, family: set[str],
                key: tuple[str, str, str] = ()):
        """A label outside the figure, tied to its segment by a leader line; dropped with a reason if there is none."""
        anchor = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        along = _unit((b[0] - a[0], b[1] - a[1]))
        best = None
        for side in ("top", "bottom", "right", "left"):
            cx, cy, box = self._outside(anchor, size, side)
            away = _unit((cx - anchor[0], cy - anchor[1]))
            if abs(away[0] * along[0] + away[1] * along[1]) > 0.94:
                continue  # a leader along the line reads as the line itself, not as a label for it
            if not self._leader_box_free(box):
                continue
            line = _leader_samples(anchor, box)
            if not self._leader_line_free(line, family):
                continue
            cost = math.dist((cx, cy), anchor) + (0.0 if side in ("top", "bottom") else 6.0)
            if best is None or cost < best[0]:
                best = cost, box, line
        if best is None:
            self.dropped.append((text, f"length {name}: no room beside the segment or around the figure"))
            return None
        _, box, line = best
        leader_line = (f"place(line(start: ({line[0][0]:.2f}mm, {line[0][1]:.2f}mm), "
                       f"end: ({line[-1][0]:.2f}mm, {line[-1][1]:.2f}mm), "
                       f"stroke: 0.4pt + rgb(\"#777777\")))")
        self.leaders.append(leader_line)
        self.strokes.append(Stroke(f"leader:{name}", line))
        return self._add("length", name, content, box, leader=True, key=key, leader_line=leader_line)

    def _curve_free(self, box: tuple[float, float, float, float], index: int) -> bool:
        """Whether a curve label can sit in this box beside its curve."""
        if not _inside(box, self.width, self.height):
            return False
        if any(_box_gap(box, dot) < CURVE_POINT_GAP_MM for dot in self.dots.values()):
            return False  # a curve label never lands on a named point
        if any(_box_gap(box, other.box) < LABEL_GAP_MM for other in self.labels):
            return False
        if self._ink_near(box, INK_GAP_MM, skip={f"curve:{index}"}):
            return False
        if self._ink_near(box, OWN_GAP_MM, only=f"curve:{index}"):
            return False  # beside the curve, never across it
        return self._nearest_is_own(box, f"curve:{index}")

    def _nearest_is_own(self, box: tuple[float, float, float, float], own: str) -> bool:
        """Whether the label's own stroke is nearer to it than every other stroke. Far from its curve a label read
        as another line's: y=e^x was printed under the x-axis and y=1 between the line y=1 and the curve
        (2026-12-05)."""
        def gap(stroke) -> float:
            return min((_point_box_gap(x, y, box) for x, y in stroke.points), default=math.inf)
        mine = min((gap(stroke) for stroke in self.strokes if stroke.owner == own), default=math.inf)
        # the axes are left out of the distances: no one reads y=2x-2 as the x-axis's name, and on a graph whose
        # y-axis is squeezed every curve runs beside the x-axis, so the tangent line's name found no spot at all
        if not all(gap(stroke) > mine for stroke in self.strokes
                   if stroke.owner != own and not stroke.owner.startswith("axis:")):
            return False
        # but nothing, an axis included, may lie between the name and its curve: y=e^x sat under the x-axis,
        # nearest to the curve's tail on the other side of it (2026-12-05)
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        nearest = min((point for stroke in self.strokes if stroke.owner == own for point in stroke.points),
                      key=lambda point: math.dist(point, centre), default=None)
        if nearest is None:
            return True
        return not any(_crosses(centre, nearest, a, b) for stroke in self.strokes if stroke.owner != own
                       for a, b in pairwise(stroke.points))

    def curve(self, index: int, visible: list[tuple[float, float]], text: str):
        """A curve label along the curve, away from named points and other labels (never at its last sample)."""
        size = _estimate(text)
        content = _label(text)
        key = ("curve", f"curve:{index}", text)
        if self.fixed is not None:
            return self._fixed(key, text, "curve", content)
        for fraction in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.12, 0.88):
            k = min(len(visible) - 1, max(0, round(fraction * (len(visible) - 1))))
            x, y = visible[k]
            before, after = visible[max(0, k - 2)], visible[min(len(visible) - 1, k + 2)]
            nx, ny = _unit((-(after[1] - before[1]), after[0] - before[0]))
            for gap in (2.2, 3.4, 5.0, 7.2, 10.0):
                for side in (1, -1):
                    box = _box((x + nx * side * gap, y + ny * side * gap), size)
                    if self._curve_free(box, index):
                        return self._add("curve", f"curve:{index}", content, box, key=key)
        self.dropped.append((text, f"curve {index}: no free spot along the curve"))
        return None

    def angle(self, vertex: str, at: tuple[float, float], mid: float, value: str, owner: str):
        size = _estimate(value + "°")
        content = _label(f"{value}°")
        key = ("angle", vertex, value)
        if self.fixed is not None:
            return self._fixed(key, value + "°", "angle", content)
        for radius in (6.0, 7.5, 9.0):
            box = _box((at[0] + radius * math.cos(mid), at[1] + radius * math.sin(mid)), size)
            if _inside(box, self.width, self.height) and not self._crowded(box, {owner}):
                return self._add("angle", vertex, content, box, key=key)
        self.dropped.append((value + "°", f"angle at {vertex}: no free spot inside the angle"))
        return None

    def _name_free(self, box: tuple[float, float, float, float], name: str) -> bool:
        """Whether a point name can sit in this box: on the sheet, off every label and every other point's dot."""
        if not _inside(box, self.width, self.height):
            return False
        if any(_box_gap(box, label.box) < LABEL_GAP_MM for label in self.labels):
            return False
        if any(_box_gap(box, dot) < DOT_GAP_MM for owner, dot in self.dots.items() if owner != name):
            return False
        # nearer its own dot than any other: B(7, 0) and D(8, 0) had their names between them, each beside the
        # other's dot, and read swapped (2026-12-05)
        own = self.dots.get(name)
        if own is None:
            return True
        if not all(_box_gap(box, dot) > _box_gap(box, own) for owner, dot in self.dots.items() if owner != name):
            return False
        # and no line between the name and its dot: A(-2, -6) sat above the x-axis, its dot below (2026-12-05).
        # The sight line stops short of the dot, where the point's own curves pass.
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        dot = ((own[0] + own[2]) / 2, (own[1] + own[3]) / 2)
        length = math.dist(centre, dot)
        if length <= NAME_SIGHT_STOP_MM:
            return True
        t = 1 - NAME_SIGHT_STOP_MM / length
        near = (centre[0] + (dot[0] - centre[0]) * t, centre[1] + (dot[1] - centre[1]) * t)
        return not any(_crosses(centre, near, a, b) for stroke in self.strokes for a, b in pairwise(stroke.points))

    def _crowding(self, box: tuple[float, float, float, float], name: str) -> float:
        """How badly a name's box sits where every spot is taken: off the sheet worst, then the area it covers of
        other labels and dots, then the ink under it. Before, a crowded name went to the first spot and covered the
        chord length 10 (live run H, 2026-12-06)."""
        def overlap(a, b) -> float:
            return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))

        outside = 0.0 if _inside(box, self.width, self.height) else 1e6
        covered = sum(overlap(box, label.box) for label in self.labels)
        covered += sum(overlap(box, dot) for owner, dot in self.dots.items() if owner != name)
        ink = sum(1 for stroke in self.strokes for x, y in stroke.points if _point_box_gap(x, y, box) < 0.3)
        return outside + covered * 100 + ink

    def point(self, name: str, at: tuple[float, float], text: str, colour: str,
              direction: tuple[float, float], size: tuple[float, float]) -> None:
        """A point name around its dot, kept off every other label (the dot stays the point's anchor)."""
        content = f"text(fill: rgb(\"{colour}\"), {_string(text)})"
        key = ("point", name, text)
        if self.fixed is not None:
            self._fixed(key, text, "point", content)
            return
        spots = _name_spots(at, direction, size)
        best = None
        for _, _, centre in spots:
            box = _box(centre, size)
            if not self._name_free(box, name):
                continue
            ink = sum(1 for stroke in self.strokes for x, y in stroke.points if _point_box_gap(x, y, box) < 0.3)
            if best is None or ink < best[0]:
                best = ink, box
            if ink == 0:
                break
        if best is None:  # every spot touches another label: keep the name where it covers the least, record why
            box = min((_box(centre, size) for _, _, centre in spots), default=_box(at, size),
                      key=lambda candidate: self._crowding(candidate, name))
            self.notes.append((text, f"point {name}: no spot clear of the other labels"))
            self._add("point", name, content, box, key=key)
            return
        self._add("point", name, content, best[1], key=key)
        return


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
                yield px + normal[0] * side * gap, py + normal[1] * side * gap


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
