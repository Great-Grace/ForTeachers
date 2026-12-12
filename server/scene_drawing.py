"""Explanation drawings (F8): a checked coordinate scene drawn as one Typst box, like the function graphs (F4).

The scene was checked against its own coordinates by the illustrate stage (engine/scene.py); here
it is only drawn. Names, numbers and formulas are rendered through the same safe label path as the graphs, never as
raw markup. Geometry keeps one scale for both axes so angles and lengths look as they are; a graph may stretch.
"""

from __future__ import annotations

import math
from itertools import pairwise
from typing import NamedTuple

from server import geometry_aux
from server.drawing_base import DiagramError, coordinates_math, value_label, value_math
from server.drawing_base import bounds as value_bounds
from server.drawing_base import coordinates as _coordinates
from server.drawing_base import number as _number
from server.label_placing import CURVE_POINT_GAP_MM as CURVE_POINT_GAP_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import DOT_GAP_MM as DOT_GAP_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import INK_GAP_MM as INK_GAP_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import LABEL_GAP_MM as LABEL_GAP_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import LEADER_GAP_MM as LEADER_GAP_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import MAX_HEIGHT_MM, PAD_MM, WIDTH_MM, SceneLayout, _unit
from server.label_placing import OWN_GAP_MM as OWN_GAP_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import SEGMENT_MARGIN_MM as SEGMENT_MARGIN_MM  # noqa: PLC0414 - explicit re-export
from server.label_placing import PlacedLabel as PlacedLabel  # noqa: PLC0414 - explicit re-export
from server.label_placing import label_problems as label_problems  # noqa: PLC0414 - explicit re-export
from server.scene_canvas import AUX as AUX  # noqa: PLC0414 - explicit re-export
from server.scene_canvas import CURVE_INK, Canvas, Spot, line, mm, polyline
from server.scene_canvas import INK as INK  # noqa: PLC0414 - explicit re-export
from server.scene_canvas import NEW as NEW  # noqa: PLC0414 - explicit re-export
from server.scene_canvas import SHADE as SHADE  # noqa: PLC0414 - explicit re-export
from server.scene_canvas import SHADE_NEW as SHADE_NEW  # noqa: PLC0414 - explicit re-export
from server.scene_curves import _clip_line, _function, _samples, conic_lines
from server.scene_curves import conic_runs as conic_runs  # noqa: PLC0414 - explicit re-export
from server.scene_spec import STAGE as STAGE  # noqa: PLC0414 - explicit re-export
from server.scene_spec import Formula as Formula  # noqa: PLC0414 - explicit re-export
from server.scene_spec import Name as Name  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneAux as SceneAux  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneCircle as SceneCircle  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneConic as SceneConic  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneCurve as SceneCurve  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneMark as SceneMark  # noqa: PLC0414 - explicit re-export
from server.scene_spec import ScenePoint as ScenePoint  # noqa: PLC0414 - explicit re-export
from server.scene_spec import ScenePolygon as ScenePolygon  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneRegion as SceneRegion  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneSegment as SceneSegment  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneSpec as SceneSpec  # noqa: PLC0414 - explicit re-export
from server.scene_spec import SceneStage as SceneStage  # noqa: PLC0414 - explicit re-export
from server.scene_spec import _conic_of as _conic_of  # noqa: PLC0414 - explicit re-export
from server.scene_spec import scene_from_stage as scene_from_stage  # noqa: PLC0414 - explicit re-export
from server.typst_text import string as _string


def _external_tangents(spec: SceneSpec, point: str, centre: str, prefix: str) -> SceneSpec:
    index = next((i for i, c in enumerate(spec.circles) if c.center == centre), None)
    if index is None:
        raise ValueError(f"no circle centred at {centre!r}")
    return geometry_aux.add_external_tangents(spec, p_name=point, circle_idx=index,
                                              t1_name=prefix + "1", t2_name=prefix + "2")


def _construct(spec: SceneSpec, entry: SceneAux) -> SceneSpec:
    """The scene with one auxiliary construction added; ValueError when the scene cannot carry it."""
    args, name = entry.args, entry.name
    match entry.recipe:
        case "altitude":
            return geometry_aux.add_altitude(spec, *args, h_name=name or "H")
        case "median":
            return geometry_aux.add_median(spec, *args, m_name=name or "M")
        case "incircle":
            return geometry_aux.add_incircle(spec, *args, i_name=name or "I")
        case "centroid":
            return geometry_aux.add_centroid(spec, *args, g_name=name or "G")
        case "external_tangents":
            return _external_tangents(spec, args[0], args[1], name or "T")
    return spec


def _apply_aux(spec: SceneSpec) -> SceneSpec:
    """The scene with every requested auxiliary construction added, in the model's order (server/geometry_aux.py)."""
    for entry in spec.aux:
        before = spec
        try:
            spec = _construct(spec, entry)
        except ValueError as error:
            raise DiagramError(f"Auxiliary construction {entry.recipe}: {error}") from error
        # What the construction adds appears with the stage that asked for it, like any other element.
        spec = spec.model_copy(update={
            kind: [*getattr(spec, kind)[:len(getattr(before, kind))],
                   *[item.model_copy(update={"stage": entry.stage})
                     for item in getattr(spec, kind)[len(getattr(before, kind)):]]]
            for kind in ("points", "segments", "marks", "circles")})
    return spec


def layout_scene(spec: SceneSpec) -> SceneLayout:
    """The scene drawn: Typst content plus every placed label's box (mm), so its positions can be checked. A staged
    scene is laid out once in full and then drawn frame by frame with those label boxes, so the frames share one
    extent and no label jumps between stages."""
    spec = _apply_aux(spec)
    if not spec.stages:
        return _draw_scene(spec, None)
    full = _draw_scene(spec, None)
    fixed = {label.key: (label.box, label.leader_line) for label in full.labels if label.key}
    return _draw_scene(spec, spec.frame, fixed)


class _Figure(NamedTuple):
    """A scene's elements as numbers, in scene coordinates."""
    points: dict[str, Spot]
    curves: list[tuple[list[list[Spot]], SceneCurve]]  # each curve's finite runs
    regions: list[list[Spot]]  # each shaded region's outline
    circles: list[tuple[Spot, float, SceneCircle]]
    conics: list[tuple[list[list[Spot]], SceneConic]]


def _region_outline(region: SceneRegion) -> list[Spot]:
    upper, lower = _function(region.upper), _function(region.lower)
    a, b = _number(region.start), _number(region.end)
    xs = [a + (b - a) * i / 80 for i in range(81)]
    try:
        return [(x, float(upper(x))) for x in xs] + [(x, float(lower(x))) for x in reversed(xs)]
    except (ValueError, ZeroDivisionError, OverflowError, TypeError) as error:
        raise DiagramError("A shaded region has no values on its range") from error


def _measure(spec: SceneSpec) -> _Figure:
    points = {p.name: (_number(p.x), _number(p.y)) for p in spec.points}
    curves = [(_samples(_function(c.expr), _number(c.start), _number(c.end)), c) for c in spec.curves]
    regions = [_region_outline(r) for r in spec.regions]
    circles = [(points[c.center], _number(c.radius), c) for c in spec.circles if c.center in points]
    conics = [(conic_runs(c, list(points.values())), c) for c in spec.conics]
    return _Figure(points, curves, regions, circles, conics)


def _conic_reach(conics: list[tuple[list[list[Spot]], SceneConic]]) -> tuple[list[float], list[float]]:
    """The x and y values the conics need in view: their runs, a vertical directrix, a parabola's level one."""
    xs, ys = [], []
    for runs, conic in conics:
        xs += [x for run in runs for x, _ in run]
        ys += [y for run in runs for _, y in run]
        for (ox, oy), (dx, dy) in conic_lines(conic):
            if dx == 0:  # a vertical directrix stays in view
                xs.append(ox)
            elif dy == 0 and conic.kind == "parabola":
                ys.append(oy)
    return xs, ys


def _reach(figure: _Figure) -> tuple[list[float], list[float]]:
    """The x and y values that must be in view, the function graphs' y values apart (those are cut at poles)."""
    points, curves = figure.points, figure.curves
    xs = [x for x, _ in points.values()] + [x for runs, _ in curves for run in runs for x, _ in run]
    ys = [y for _, y in points.values()]
    conic_xs, conic_ys = _conic_reach(figure.conics)
    xs += conic_xs
    ys += conic_ys
    for (cx, cy), r, _ in figure.circles:
        xs += [cx - r, cx + r]
        ys += [cy - r, cy + r]
    return xs, ys


def _view(figure: _Figure, axes: bool) -> tuple[float, float, float, float]:
    """The part of the plane the drawing shows (x0, x1, y0, y1): everything drawn, with 8% margins."""
    xs, ys = _reach(figure)
    curve_ys = [y for runs, _ in figure.curves for run in runs for _, y in run]
    if not xs:
        raise DiagramError("The scene has nothing to draw")
    x0, x1 = min(xs), max(xs)
    y0, y1 = value_bounds(curve_ys, tuple(ys)) if curve_ys else (min(ys), max(ys))
    if axes:  # the origin and both axes stay in view on a graph
        x0, x1, y0, y1 = min(x0, 0.0), max(x1, 0.0), min(y0, 0.0), max(y1, 0.0)
    span_x, span_y = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    return x0 - span_x * 0.08, x1 + span_x * 0.08, y0 - span_y * 0.08, y1 + span_y * 0.08


def _centre(points: dict[str, Spot], view: tuple[float, float, float, float]) -> Spot:
    """The middle of the scene's points, or of the view when it has none: labels lean away from it."""
    if points:
        return sum(x for x, _ in points.values()) / len(points), sum(y for _, y in points.values()) / len(points)
    return (view[0] + view[1]) / 2, (view[2] + view[3]) / 2


def _scale(view: tuple[float, float, float, float], graph: bool) -> tuple[float, float]:
    """Millimetres per unit along x and y: a graph fills a fixed box, geometry keeps one scale for both."""
    x0, x1, y0, y1 = view
    inner_w = WIDTH_MM - 2 * PAD_MM
    if graph:
        return inner_w / (x1 - x0), (MAX_HEIGHT_MM * 0.8 - 2 * PAD_MM) / (y1 - y0)
    scale = min(inner_w / (x1 - x0), (MAX_HEIGHT_MM - 2 * PAD_MM) / (y1 - y0))
    return scale, scale


def _draw_regions(canvas: Canvas, spec: SceneSpec, outlines: list[list[Spot]]) -> None:
    for index, region in enumerate(spec.regions):
        if not canvas.shown(region):
            continue
        canvas.out.append(canvas.path(outlines[index], "none", f"region:{index}", canvas.shade(region), closed=True))


def _draw_polygons(canvas: Canvas, spec: SceneSpec, points: dict[str, Spot]) -> None:
    for index, polygon in enumerate(spec.polygons):
        coords = [points[v] for v in polygon.vertices if v in points]
        if len(coords) >= 3 and canvas.shown(polygon):
            canvas.out.append(canvas.path(coords, canvas.stroke(polygon, aux=False), f"polygon:{index}",
                                          canvas.shade(polygon) if polygon.shade else None, closed=True))
            if polygon.shade:
                canvas.placer.shaded.append([canvas.at(point) for point in coords])


def _draw_axes(canvas: Canvas, points: dict[str, Spot], names: tuple[str, str] = ("x", "y")) -> Spot | None:
    """Both axes with their names (x and y, or a velocity graph's t and v); where the origin's O is to be placed,
    unless a point already sits there."""
    out, placer, px, py = canvas.out, canvas.placer, canvas.px, canvas.py
    x0, x1, y0, y1 = canvas.x0, canvas.x1, canvas.y0, canvas.y1
    axis = "0.5pt + rgb(\"#555555\")"
    ax_y, ax_x = py(min(max(0.0, y0), y1)), px(min(max(0.0, x0), x1))
    out.append(line((px(x0), ax_y), (px(x1) + 1.5, ax_y), axis))
    out.append(line((ax_x, py(y0)), (ax_x, py(y1) - 1.5), axis))
    canvas.trace("axis:x", (px(x0), ax_y), (px(x1), ax_y))
    canvas.trace("axis:y", (ax_x, py(y0)), (ax_x, py(y1)))
    out.append(f"place(dx: {mm(px(x1) + 1.8)}, dy: {mm(ax_y - 1.6)}, ${names[0]}$)")
    out.append(f"place(dx: {mm(ax_x + 1)}, dy: {mm(py(y1) - 4.2)}, ${names[1]}$)")
    placer.reserve("axis", "x", (px(x1) + 3.3, ax_y), (3.0, 3.2))
    placer.reserve("axis", "y", (ax_x + 2.5, py(y1) - 2.6), (3.0, 3.2))
    origin_taken = any(math.dist(canvas.at(point), (ax_x, ax_y)) < 2.4 for point in points.values())
    if x0 <= 0 <= x1 and y0 <= 0 <= y1 and "O" not in points and not origin_taken:
        return ax_x, ax_y
    return None


_CurveJob = tuple[int, list[Spot], str]
_LengthJob = tuple[str, Spot, Spot, str]
_AngleJob = tuple[str, Spot, float, str, str, float]
_PointJob = tuple[str, Spot, str, str, Spot, Spot, str]


def _draw_curves(canvas: Canvas, curves: list[tuple[list[list[Spot]], SceneCurve]]) -> list[_CurveJob]:
    """Each function graph, clipped to the view's height; the curves to name, with where they run (mm)."""
    jobs: list[_CurveJob] = []
    for index, (runs, curve) in enumerate(curves):
        visible: list[Spot] = []
        if not canvas.shown(curve):
            continue
        for run in runs:
            inside = [(x, y) for x, y in run if canvas.y0 <= y <= canvas.y1]
            if len(inside) >= 2:
                canvas.out.append(canvas.path(inside, canvas.stroke(curve, CURVE_INK), f"curve:{index}"))
                visible.extend(canvas.at(point) for point in inside)
        if curve.label and visible:
            jobs.append((index, visible, curve.label))
    return jobs


def _draw_circles(canvas: Canvas, circles: list[tuple[Spot, float, SceneCircle]]) -> None:
    for (cx, cy), r, circle in circles:
        if not canvas.shown(circle):
            continue
        ring = [(cx + r * math.cos(t * math.pi / 60), cy + r * math.sin(t * math.pi / 60)) for t in range(121)]
        canvas.out.append(canvas.path(ring, canvas.stroke(circle), f"circle:{circle.center}"))
        canvas.placer.circles.append((canvas.px(cx), canvas.py(cy), r * canvas.sx))


def _draw_conics(canvas: Canvas, conics: list[tuple[list[list[Spot]], SceneConic]]) -> None:
    """Each conic inside the view, then its asymptotes and directrix dashed across it."""
    x0, x1, y0, y1 = canvas.x0, canvas.x1, canvas.y0, canvas.y1
    for index, (runs, conic) in enumerate(conics):
        if not canvas.shown(conic):
            continue
        stroke = canvas.stroke(conic, CURVE_INK)
        for run in runs:
            inside = [(x, y) for x, y in run if x0 <= x <= x1 and y0 <= y <= y1]
            if len(inside) >= 2:
                canvas.out.append(canvas.path(inside, stroke, f"conic:{index}"))
        guide = canvas.stroke(conic, aux=True)
        for number, (origin, direction) in enumerate(conic_lines(conic)):
            clipped = _clip_line(origin, direction, (x0, x1, y0, y1))
            if clipped:
                canvas.out.append(canvas.path(clipped, guide, f"conic:{index}:line:{number}"))


def _draw_segments(canvas: Canvas, spec: SceneSpec, points: dict[str, Spot]) -> list[_LengthJob]:
    """Each segment between two known points; the lengths to print, with their segment's ends (mm)."""
    jobs: list[_LengthJob] = []
    for segment in spec.segments:
        if segment.a not in points or segment.b not in points or not canvas.shown(segment):
            continue
        a, b = canvas.at(points[segment.a]), canvas.at(points[segment.b])
        name = f"{segment.a}{segment.b}"
        canvas.out.append(line(a, b, canvas.stroke(segment)))
        canvas.trace(f"segment:{name}", a, b)
        canvas.placer.segments[name] = (a, b)
        if segment.length:
            jobs.append((name, a, b, segment.length))
    return jobs


def _draw_right_angle(canvas: Canvas, at: Spot, u1: Spot, u2: Spot, stroke: str, owner: str) -> None:
    (vx, vy), s = at, 2.0
    corner = [(vx + u1[0] * s, vy + u1[1] * s), (vx + (u1[0] + u2[0]) * s, vy + (u1[1] + u2[1]) * s),
              (vx + u2[0] * s, vy + u2[1] * s)]
    canvas.out.append(polyline(corner, stroke))
    canvas.trace(owner, corner[0], corner[1])
    canvas.trace(owner, corner[1], corner[2])


def _draw_angle_arc(canvas: Canvas, at: Spot, u1: Spot, u2: Spot, stroke: str, owner: str) -> tuple[float, float]:
    """The arc of an angle mark; the direction of its middle, where the value is printed, and its sweep."""
    vx, vy = at
    t1, t2 = math.atan2(u1[1], u1[0]), math.atan2(u2[1], u2[0])
    sweep = (t2 - t1 + math.pi) % (2 * math.pi) - math.pi
    arc = [(vx + 3.2 * math.cos(t1 + sweep * k / 24), vy + 3.2 * math.sin(t1 + sweep * k / 24)) for k in range(25)]
    canvas.out.append(polyline(arc, stroke))
    for start, end in pairwise(arc):
        canvas.trace(owner, start, end)
    return t1 + sweep / 2, sweep


def _draw_marks(canvas: Canvas, spec: SceneSpec, points: dict[str, Spot]) -> list[_AngleJob]:
    """Right-angle corners and angle arcs; the angle values to print, with the arc's vertex (mm) and middle."""
    jobs: list[_AngleJob] = []
    for mark in spec.marks:
        if not {mark.vertex, mark.a, mark.b} <= set(points) or not canvas.shown(mark):
            continue
        stroke = f"0.5pt + rgb(\"{canvas.colour(mark)}\")"
        v, a, b = (points[name] for name in (mark.vertex, mark.a, mark.b))
        px, py = canvas.px, canvas.py
        u1 = _unit((px(a[0]) - px(v[0]), py(a[1]) - py(v[1])))
        u2 = _unit((px(b[0]) - px(v[0]), py(b[1]) - py(v[1])))
        at = (px(v[0]), py(v[1]))
        owner = f"mark:{mark.kind}:{mark.vertex}{mark.a}{mark.b}"
        if mark.kind == "right_angle":
            _draw_right_angle(canvas, at, u1, u2, stroke, owner)
            continue
        middle, sweep = _draw_angle_arc(canvas, at, u1, u2, stroke, owner)
        if mark.value:
            jobs.append((mark.vertex, at, middle, mark.value, owner, sweep))
    return jobs


def _draw_points(canvas: Canvas, spec: SceneSpec, points: dict[str, Spot]) -> list[_PointJob]:
    """Each point's dot; the names to print, each with the direction away from the figure's centre."""
    jobs: list[_PointJob] = []
    px, py, centre = canvas.px, canvas.py, canvas.centre
    for point in spec.points:
        if not canvas.shown(point) or point.hidden:
            continue
        x, y = points[point.name]
        colour = canvas.colour(point, aux=point.aux)
        if point.open:
            # a hollow dot: where a piece of the graph ends but the function does not take that value
            canvas.out.append(f"place(dx: {mm(px(x) - 0.75)}, dy: {mm(py(y) - 0.75)}, circle(radius: 0.75mm, "
                              f"fill: white, stroke: 0.6pt + rgb(\"{colour}\")))")
        else:
            canvas.out.append(f"place(dx: {mm(px(x) - 0.6)}, dy: {mm(py(y) - 0.6)}, circle(radius: 0.6mm, "
                              f"fill: rgb(\"{colour}\")))")
        canvas.placer.dots[point.name] = (px(x) - 0.8, py(y) - 0.8, px(x) + 0.8, py(y) + 0.8)
        named = point.named and not point.open
        if not named and not point.showCoordinates:
            continue  # its place is read off the axes (_draw_ticks)
        direction = _unit((px(x) - px(centre[0]), py(y) - py(centre[1]))) if (x, y) != centre else (0.0, -1.0)
        name = point.name if named else ""
        text = name + (_coordinates(point.x, point.y) if point.showCoordinates else "")
        stacked = point.showCoordinates and "/" in text
        size = (1.9 * len(name) + ((1.1 if stacked else 1.5) * (len(text) - len(name))), 4.6 if stacked else 3.2)
        math_text = coordinates_math(point.x, point.y) if point.showCoordinates else ""
        jobs.append((point.name, (px(x), py(y)), text, colour, direction, size, math_text))
    return jobs


TICK_GAP_MM = 2.6  # the least room between two tick numbers on one axis
GUIDE = "(paint: rgb(\"#999999\"), thickness: 0.4pt, dash: \"dotted\")"


def _tick_points(canvas: Canvas, spec: SceneSpec) -> list[ScenePoint]:
    """The dots drawn without a name or coordinates: their place is read off the axes."""
    return [point for point in spec.points
            if canvas.shown(point) and not point.hidden and not point.showCoordinates
            and (point.open or not point.named)]


def _tick_text(formula: str) -> str:
    return value_label(formula).replace("-", "\u2212")


def _math_size(text: str) -> tuple[float, float]:
    """The box of a number typeset as math at 7pt: a stacked fraction is taller and as wide as its longer part."""
    body = text.lstrip("\u2212-")
    if "/" in body:
        top, bottom = body.split("/", 1)
        return 1.25 * max(len(top), len(bottom)) + (1.6 if body != text else 0.6), 4.6
    return 1.4 * len(text) + 0.6, 2.8


def _free_spot(canvas: Canvas, spots: list[Spot], size: tuple[float, float]) -> Spot | None:
    """The first spot whose box touches no stroke but the axes, no dot and no label: a number on its own dotted
    guide read as crossed out (−2 right of the y-axis, render sheet)."""
    for spot in spots:
        if not canvas.placer.blocked(_box_at(spot, size), ignore=("axis:",)):
            return spot
    return None


def _box_at(centre: Spot, size: tuple[float, float]) -> tuple[float, float, float, float]:
    return centre[0] - size[0] / 2, centre[1] - size[1] / 2, centre[0] + size[0] / 2, centre[1] + size[1] / 2


def _draw_origin(canvas: Canvas, origin: Spot) -> None:
    """The origin's O in a corner of the axes: below left first, else the first corner nothing crosses. Placed with
    the other names it drifted from the origin (under the tick −1) when the corner was crowded (render sheet)."""
    x, y = origin
    size = (2.2, 3.0)
    corners = [(x - 1.6, y + 2.1), (x + 1.6, y + 2.1), (x - 1.6, y - 2.1), (x + 1.6, y - 2.1)]
    spot = _free_spot(canvas, corners, size) or corners[0]
    canvas.placer.put("axis", "origin", "O", 'text("O")', _box_at(spot, size))


def _draw_ticks(canvas: Canvas, spec: SceneSpec, points: dict[str, Spot], at: int) -> None:
    """Tick numbers on the axes for the coordinates of the dots drawn without a name, with dotted guides from the
    axes to each dot: a limit graph drawn with lettered corners lost the numbers a student reads it by (2022 CSAT
    review, 공통 4). Drawn once every stroke and dot is known, a number goes below the x-axis (left of the y-axis)
    unless every dot it belongs to is on the other side, else beside its tick where nothing is drawn; with no free
    spot the tick stays without its number. The numbers are typeset as math (a stacked fraction, a true minus); the
    marks and guides are put under the dots (`at`)."""
    px, py, placer = canvas.px, canvas.py, canvas.placer
    ax_y, ax_x = py(min(max(0.0, canvas.y0), canvas.y1)), px(min(max(0.0, canvas.x0), canvas.x1))
    columns: dict[float, tuple[str, list[float]]] = {}
    rows: dict[float, tuple[str, list[float]]] = {}
    guides: set[tuple[float, float, float, float]] = set()
    for point in _tick_points(canvas, spec):
        x, y = points[point.name]
        spot = (px(x), py(y))
        if abs(x) > 1e-9:
            columns.setdefault(round(x, 9), (point.x, []))[1].append(y)
        if abs(y) > 1e-9:
            rows.setdefault(round(y, 9), (point.y, []))[1].append(x)
            guides.add((spot[0], ax_y, spot[0], spot[1]))
        if abs(x) > 1e-9:
            guides.add((ax_x, spot[1], spot[0], spot[1]))
    under: list[str] = []
    for x_a, y_a, x_b, y_b in sorted(guides):
        under.append(line((x_a, y_a), (x_b, y_b), GUIDE))
        canvas.trace("guide", (x_a, y_a), (x_b, y_b))
    mark = "0.5pt + rgb(\"#555555\")"
    taken: list[float] = []
    for x, (formula, ys) in sorted(columns.items()):
        if any(abs(px(x) - other) < TICK_GAP_MM for other in taken):
            continue
        taken.append(px(x))
        under.append(line((px(x), ax_y - 0.7), (px(x), ax_y + 0.7), mark))
        text = _tick_text(formula)
        width, height = _math_size(text)
        below, above = ax_y + 1.2 + height / 2, ax_y - 1.2 - height / 2
        rows_first = (above, below) if all(y < 0 for y in ys) else (below, above)
        shift = width / 2 + 0.9
        spots = [(px(x), v) for v in rows_first] + [(px(x) + d, v) for v in rows_first for d in (shift, -shift)]
        spot = _free_spot(canvas, spots, (width, height))
        if spot is not None:
            canvas.out.append(_centred(spot[0], spot[1], f"text(size: 7pt, {value_math(formula)})"))
            placer.reserve("tick", f"x:{text}", spot, (width, height))
    taken = []
    for y, (formula, xs) in sorted(rows.items()):
        if any(abs(py(y) - other) < TICK_GAP_MM for other in taken):
            continue
        taken.append(py(y))
        under.append(line((ax_x - 0.7, py(y)), (ax_x + 0.7, py(y)), mark))
        text = _tick_text(formula)
        width, height = _math_size(text)
        left, right = ax_x - 1.2 - width / 2, ax_x + 1.2 + width / 2
        sides = (right, left) if all(x < 0 for x in xs) else (left, right)
        shift = height / 2 + 0.6
        spots = [(h, py(y)) for h in sides] + [(h, py(y) + d) for h in sides for d in (-shift, shift)]
        spot = _free_spot(canvas, spots, (width, height))
        if spot is not None:
            canvas.out.append(_centred(spot[0], spot[1], f"text(size: 7pt, {value_math(formula)})"))
            placer.reserve("tick", f"y:{text}", spot, (width, height))
    canvas.out[at:at] = under


def _place_labels(canvas: Canvas, lengths: list[_LengthJob], curves: list[_CurveJob], angles: list[_AngleJob],
                  points: list[_PointJob], origin: Spot | None) -> None:
    """Every label asked for once all strokes and dots are known, then placed together (label_placing.solve): each
    label's spots are priced alone, and the placer chooses one spot per label for the whole figure."""
    placer = canvas.placer
    for name, a, b, text in lengths:
        placer.length(name, a, b, text)
    for vertex, at, mid, value, owner, sweep in angles:
        placer.angle(vertex, at, mid, value, owner, sweep)
    for name, at, text, colour, direction, size, math_text in points:
        placer.point(name, at, text, colour, direction, size, math_text)
    if origin is not None:
        placer.origin(origin)
    for index, visible, text in curves:
        placer.curve(index, visible, text)
    placer.solve()
    canvas.out.extend(placer.leaders)
    for label in placer.labels:
        canvas.out.append(_centred((label.box[0] + label.box[2]) / 2, (label.box[1] + label.box[3]) / 2,
                                   label.content))


def _fitted_height(view: tuple[float, float, float, float], points: dict[str, Spot]) -> tuple[float, float, float, float]:
    """A curve beside a figure of one scale is cut to the drawing's proportions around the points: a tangent graph's
    branches ran tall and the triangle on it shrank to a few millimetres (2022 CSAT review, 공통 11, 2026-12-13).
    The curves are clipped to the view's height already."""
    x0, x1, y0, y1 = view
    tallest = (x1 - x0) * (MAX_HEIGHT_MM - 2 * PAD_MM) / (WIDTH_MM - 2 * PAD_MM)
    if y1 - y0 <= tallest or not points:
        return view
    low, high = min(y for _, y in points.values()), max(y for _, y in points.values())
    span = max(tallest, (high - low) * 1.16)
    middle = (low + high) / 2
    return x0, x1, max(y0, middle - span / 2), min(y1, middle + span / 2)


def _shape_of_segments(spec: SceneSpec) -> bool:
    """Whether the segments draw a figure whose shape is the point: a closed path (a triangle drawn side by side) or
    a stated length. An equilateral triangle on a tangent graph came out as a flat obtuse one when the graph filled
    its box (2022 CSAT review, 공통 11, 2026-12-13)."""
    if any(segment.length.strip() for segment in spec.segments):
        return True
    parent: dict[str, str] = {}

    def root(name: str) -> str:
        while parent.setdefault(name, name) != name:
            name = parent[name]
        return name
    for segment in spec.segments:
        a, b = root(segment.a), root(segment.b)
        if a == b:
            return True
        parent[a] = b
    return False


def _draw_scene(spec: SceneSpec, frame: int | None,
                fixed: dict[tuple[str, str, str], tuple[tuple[float, float, float, float], str | None]]
                | None = None) -> SceneLayout:
    figure = _measure(spec)
    points = figure.points
    view = _view(figure, spec.axes)
    # A graph of functions fills its box; a conic, a circle, a polygon or a marked angle keeps one scale for x and y,
    # or a circle is drawn as an ellipse and a right angle as an oblique one (x^2+y^2=25, live run H, 2026-12-06).
    shaped = bool(spec.conics or spec.circles or spec.polygons or spec.marks) or _shape_of_segments(spec)
    if shaped and figure.curves:
        view = _fitted_height(view, points)
    canvas = Canvas(view, _scale(view, graph=bool(figure.curves) and not shaped), _centre(points, view), frame,
                    bool(spec.stages),
                    fixed)
    canvas.out += [f"box(width: {mm(canvas.width)}, height: {mm(canvas.height)}, {{",
                   'set text(size: 8pt, tracking: 0pt, font: ("STIX Two Math", "Pretendard", "Noto Sans KR"))']
    _draw_regions(canvas, spec, figure.regions)
    _draw_polygons(canvas, spec, points)
    names = (spec.axisNames[0], spec.axisNames[1]) if len(spec.axisNames) == 2 else ("x", "y")
    origin = _draw_axes(canvas, points, names) if spec.axes else None
    under_dots = len(canvas.out)
    curve_jobs = _draw_curves(canvas, figure.curves)
    _draw_circles(canvas, figure.circles)
    _draw_conics(canvas, figure.conics)
    length_jobs = _draw_segments(canvas, spec, points)
    angle_jobs = _draw_marks(canvas, spec, points)
    point_jobs = _draw_points(canvas, spec, points)
    if origin is not None:
        _draw_origin(canvas, origin)
    if spec.axes:
        _draw_ticks(canvas, spec, points, under_dots)
    _place_labels(canvas, length_jobs, curve_jobs, angle_jobs, point_jobs, None)
    canvas.out.append("})")
    left, right = canvas.placer.grow
    if left or right:
        # A name stands past the canvas's edge (label_placing.GROW_MM): the drawing grows to hold it, the figure moved
        # right by what grew on the left
        opening = canvas.out.index(f"box(width: {mm(canvas.width)}, height: {mm(canvas.height)}, {{")
        canvas.out[opening] = (f"box(width: {mm(canvas.width + left + right)}, height: {mm(canvas.height)}, "
                               f"place(dx: {mm(left)}, box(width: {mm(canvas.width)}, height: {mm(canvas.height)}, {{")
        canvas.out[-1] = "})))"
    return _layout(canvas, spec, points, _captioned("\n".join(canvas.out), spec, frame))


def _captioned(drawing: str, spec: SceneSpec, frame: int | None) -> str:
    # A stage after 0 puts its caption in the document under the figure (screen, PDF, Word, HWPX); a single drawing
    # keeps its caption inside the image as before.
    caption = spec.caption if not (spec.stages and frame) else ""
    if caption:
        drawing = (f"block(breakable: false, {{ {drawing}\nalign(center, block(above: 1mm, text(size: 8pt, "
                   f"font: (\"Pretendard\", \"Noto Sans KR\"), fill: rgb(\"#555555\"), {_string(caption)})))\n}})")
    return drawing


def _layout(canvas: Canvas, spec: SceneSpec, points: dict[str, Spot], drawing: str) -> SceneLayout:
    """The drawing with what the placer recorded, for the checks that read label boxes and drawn segments."""
    placer = canvas.placer
    return SceneLayout(content=drawing, labels=tuple(placer.labels), dropped=tuple(placer.dropped),
                       notes=tuple(placer.notes),
                       segments=tuple((name, a, b) for name, (a, b) in placer.segments.items()),
                       points=tuple((point.name, canvas.at(points[point.name]))
                                    for point in spec.points if canvas.shown(point)),
                       circles=tuple(placer.circles),
                       shaded=tuple(tuple(polygon) for polygon in placer.shaded),
                       width=canvas.width + placer.grow[1], height=canvas.height,
                       strokes=tuple((stroke.owner, tuple(stroke.points)) for stroke in canvas.strokes),
                       left=placer.grow[0])


def frame_caption(spec: SceneSpec) -> str:
    """The caption a document prints under this frame. The given figure keeps its caption inside the image, so only a
    later stage adds one: its own, or "n단계 그림"."""
    if spec.stages and spec.frame > 0:
        return spec.stages[spec.frame].caption or f"{spec.frame}단계 그림"
    return ""


def typst_scene(spec: SceneSpec) -> str:
    """The scene as Typst content: a box sized to the scene, one scale for both axes unless it is a graph."""
    return layout_scene(spec).content


def _centred(x: float, y: float, content: str) -> str:
    """Content centred on a spot (a point label, a length beside its segment)."""
    return (f"context {{ let c = box({content}); let s = measure(c); "
            f"place(dx: {x:.2f}mm - s.width / 2, dy: {y:.2f}mm - s.height / 2, c) }}")
