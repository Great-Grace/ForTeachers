"""Auxiliary line constructions for explanation scenes: altitude foot, median midpoint, incircle, centroid and
external tangents, computed exactly from the scene's points."""

from __future__ import annotations

import math

from server.aux_rules import AUX_ARG_COUNT as AUX_ARG_COUNT  # noqa: PLC0414 - explicit re-export
from server.aux_rules import POINT_NAME as POINT_NAME  # noqa: PLC0414 - explicit re-export
from server.aux_rules import POINT_NAMES as POINT_NAMES  # noqa: PLC0414 - explicit re-export
from server.aux_rules import construction_problems as construction_problems  # noqa: PLC0414 - explicit re-export
from server.aux_rules import output_names as output_names  # noqa: PLC0414 - explicit re-export
from server.drawing_base import number as _number
from server.scene_spec import (
    SceneCircle,
    SceneMark,
    ScenePoint,
    SceneSegment,
    SceneSpec,
)


def _require_new_names(spec: SceneSpec, names: tuple[str, ...]) -> None:
    """A construction adds its points; it never replaces a named point the scene already has."""
    taken = {p.name for p in spec.points}
    for name in names:
        if name in taken:
            raise ValueError(f"point {name!r} already exists; choose another name for the auxiliary construction")


def _fmt(val: float) -> str:
    """Format float cleanly for Typst formula strings."""
    s = f"{val:.4f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _get_coords(spec: SceneSpec, name: str) -> tuple[float, float]:
    for p in spec.points:
        if p.name == name:
            return (_number(p.x), _number(p.y))
    raise ValueError(f"Point '{name}' not found in SceneSpec")


def add_altitude(spec: SceneSpec, vertex: str, base_a: str, base_b: str, h_name: str = "H") -> SceneSpec:
    """Drop perpendicular from vertex to line (base_a, base_b).

    Adds point H (aux=True), segment vertex-H (aux=True), and right_angle mark at H.
    """
    _require_new_names(spec, (h_name,))
    vx, vy = _get_coords(spec, vertex)
    ax, ay = _get_coords(spec, base_a)
    bx, by = _get_coords(spec, base_b)

    dx, dy = bx - ax, by - ay
    line_len_sq = dx * dx + dy * dy
    if line_len_sq < 1e-9:
        raise ValueError("base_a and base_b must be distinct points")

    # Projection parameter t = dot(V - A, B - A) / |B - A|^2
    t = ((vx - ax) * dx + (vy - ay) * dy) / line_len_sq
    hx = ax + t * dx
    hy = ay + t * dy

    new_points = list(spec.points)
    new_points.append(ScenePoint(name=h_name, x=_fmt(hx), y=_fmt(hy), aux=True))

    new_segments = list(spec.segments)
    new_segments.append(SceneSegment(a=vertex, b=h_name, aux=True))

    new_marks = list(spec.marks)
    # Determine base direction for right angle mark
    target_base = base_b if t <= 0.5 else base_a
    new_marks.append(SceneMark(kind="right_angle", vertex=h_name, a=vertex, b=target_base))

    return spec.model_copy(update={"points": new_points, "segments": new_segments, "marks": new_marks})


def add_median(spec: SceneSpec, vertex: str, base_a: str, base_b: str, m_name: str = "M") -> SceneSpec:
    """Add median from vertex to midpoint M of (base_a, base_b)."""
    _require_new_names(spec, (m_name,))
    ax, ay = _get_coords(spec, base_a)
    bx, by = _get_coords(spec, base_b)

    mx = (ax + bx) / 2.0
    my = (ay + by) / 2.0

    new_points = list(spec.points)
    new_points.append(ScenePoint(name=m_name, x=_fmt(mx), y=_fmt(my), aux=True))

    new_segments = list(spec.segments)
    new_segments.append(SceneSegment(a=vertex, b=m_name, aux=True))

    return spec.model_copy(update={"points": new_points, "segments": new_segments})


def add_incircle(spec: SceneSpec, a_name: str, b_name: str, c_name: str, i_name: str = "I") -> SceneSpec:
    """Compute and add inscribed circle of triangle (A, B, C) with incenter I and radius r."""
    _require_new_names(spec, (i_name,))
    ax, ay = _get_coords(spec, a_name)
    bx, by = _get_coords(spec, b_name)
    cx, cy = _get_coords(spec, c_name)

    a = math.dist((bx, by), (cx, cy))
    b = math.dist((cx, cy), (ax, ay))
    c = math.dist((ax, ay), (bx, by))

    perimeter = a + b + c
    if perimeter < 1e-9:
        raise ValueError("Degenerate triangle")

    # Incenter I = (a A + b B + c C) / perimeter
    ix = (a * ax + b * bx + c * cx) / perimeter
    iy = (a * ay + b * by + c * cy) / perimeter

    # Area using cross product: |(B - A) x (C - A)| / 2
    area = abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2.0
    radius = 2.0 * area / perimeter

    new_points = list(spec.points)
    new_points.append(ScenePoint(name=i_name, x=_fmt(ix), y=_fmt(iy), aux=True))

    new_circles = list(spec.circles)
    new_circles.append(SceneCircle(center=i_name, radius=_fmt(radius), aux=True))

    return spec.model_copy(update={"points": new_points, "circles": new_circles})


def add_centroid(spec: SceneSpec, a_name: str, b_name: str, c_name: str, g_name: str = "G") -> SceneSpec:
    """Compute centroid G = (A + B + C)/3 and draw 3 medians with aux=True."""
    _require_new_names(spec, (g_name,))
    ax, ay = _get_coords(spec, a_name)
    bx, by = _get_coords(spec, b_name)
    cx, cy = _get_coords(spec, c_name)

    gx = (ax + bx + cx) / 3.0
    gy = (ay + by + cy) / 3.0

    new_points = list(spec.points)
    new_points.append(ScenePoint(name=g_name, x=_fmt(gx), y=_fmt(gy), aux=True))

    new_segments = list(spec.segments)
    # Add medians from vertices to centroid
    for v in (a_name, b_name, c_name):
        new_segments.append(SceneSegment(a=v, b=g_name, aux=True))

    return spec.model_copy(update={"points": new_points, "segments": new_segments})


def add_external_tangents(
    spec: SceneSpec,
    p_name: str,
    circle_idx: int = 0,
    t1_name: str = "T1",
    t2_name: str = "T2",
) -> SceneSpec:
    """Compute and add two tangent lines from external point P to circle."""
    _require_new_names(spec, (t1_name, t2_name))
    if circle_idx >= len(spec.circles):
        raise ValueError(f"Circle index {circle_idx} out of range")

    circle = spec.circles[circle_idx]
    px, py = _get_coords(spec, p_name)
    ox, oy = _get_coords(spec, circle.center)
    r = _number(circle.radius)

    d = math.dist((px, py), (ox, oy))
    if d <= r + 1e-6:
        raise ValueError("Point must be strictly outside the circle to draw tangents")

    theta = math.atan2(py - oy, px - ox)
    alpha = math.acos(r / d)

    t1x = ox + r * math.cos(theta + alpha)
    t1y = oy + r * math.sin(theta + alpha)
    t2x = ox + r * math.cos(theta - alpha)
    t2y = oy + r * math.sin(theta - alpha)

    new_points = list(spec.points)
    new_points.extend([
        ScenePoint(name=t1_name, x=_fmt(t1x), y=_fmt(t1y), aux=True),
        ScenePoint(name=t2_name, x=_fmt(t2x), y=_fmt(t2y), aux=True),
    ])

    new_segments = list(spec.segments)
    # Tangent segments: P -> T1, P -> T2
    new_segments.append(SceneSegment(a=p_name, b=t1_name, aux=True))
    new_segments.append(SceneSegment(a=p_name, b=t2_name, aux=True))
    # Radii segments: O -> T1, O -> T2
    new_segments.append(SceneSegment(a=circle.center, b=t1_name, aux=True))
    new_segments.append(SceneSegment(a=circle.center, b=t2_name, aux=True))

    new_marks = list(spec.marks)
    new_marks.append(SceneMark(kind="right_angle", vertex=t1_name, a=p_name, b=circle.center))
    new_marks.append(SceneMark(kind="right_angle", vertex=t2_name, a=p_name, b=circle.center))

    return spec.model_copy(update={"points": new_points, "segments": new_segments, "marks": new_marks})
