"""The checks of a scene against its own coordinates and against the values its steps compute.

Every element check appends its reasons to the list it is given, kind by kind in the order check_scene reports them
(caption, points, segments, polygons, circles, curves, regions, marks, on_curves, auxiliary constructions), so the
model reads one ordered list of what to fix. A check that reads values later checks need returns them.
"""

from __future__ import annotations

import math
import re

from scene_geometry import (
    _angle_at,
    _at,
    _circle_values,
    _close,
    _conic_shaped,
    _coords,
    _function,
    _latex_length,
    _number,
    _stage,
    confirmed_lengths,
)
from scene_schema import (
    AUX_ARGS,
    MAX_AUX,
    MAX_CURVES,
    MAX_MARKS,
    MAX_POINTS,
    MAX_SEGMENTS,
    MAX_SHAPES,
    NAME,
    TOLERANCE,
)
from scene_stages import _caption_invalid
from scene_steps import _math_forms

Point = tuple[float, float]


def _where(points: dict[str, Point], issues: list[str], name: str, owner: str) -> Point | None:
    """The named point's coordinates, or None with the reason recorded."""
    if name not in points:
        issues.append(f"{owner}: unknown point {name!r}")
        return None
    return points[name]


def _point_issues(output: dict, issues: list[str]) -> dict[str, Point]:
    """The coordinates of every well-named point."""
    points: dict[str, Point] = {}
    for p in output.get("points", [])[:MAX_POINTS]:
        name = p.get("name", "")
        if not NAME.match(name) or name in points:
            issues.append(f"point {name!r}: a unique name such as A, B1 or P'")
            continue
        try:
            points[name] = (_number(p["x"]), _number(p["y"]))
        except ValueError as error:
            issues.append(f"point {name}: {error}")
    if len(output.get("points", [])) > MAX_POINTS:
        issues.append(f"at most {MAX_POINTS} points")
    return points


def _segment_issues(output: dict, points: dict[str, Point], issues: list[str]) -> None:
    """A printed length is the distance between the segment's end points."""
    for s in output.get("segments", [])[:MAX_SEGMENTS]:
        a, b = _where(points, issues, s.get("from", ""), "segment"), _where(points, issues, s.get("to", ""), "segment")
        if a and b and s.get("length"):
            try:
                value = _number(s["length"])
            except ValueError as error:
                issues.append(f"segment {s['from']}{s['to']} length: {error}")
                continue
            distance = math.dist(a, b)
            if not _close(distance, value):
                issues.append(f"segment {s['from']}{s['to']}: printed length {s['length']} but the points are "
                              f"{distance:.6g} apart")


def _polygon_issues(output: dict, points: dict[str, Point], issues: list[str]) -> None:
    for poly in output.get("polygons", [])[:MAX_SHAPES]:
        vertices = poly.get("vertices", [])
        if len(vertices) < 3:
            issues.append("polygon: at least three vertices")
        for v in vertices:
            _where(points, issues, v, "polygon")


def _circle_issues(output: dict, points: dict[str, Point], issues: list[str]) -> list[tuple[str, float]]:
    """The centre name and radius of every circle that has both."""
    circles: list[tuple[str, float]] = []
    for c in output.get("circles", [])[:MAX_SHAPES]:
        center = _where(points, issues, c.get("center", ""), "circle")
        try:
            radius = _number(c.get("radius", ""))
        except ValueError as error:
            issues.append(f"circle radius: {error}")
            continue
        if radius <= 0:
            issues.append("circle: radius must be positive")
            continue
        if center:
            circles.append((c.get("center", ""), radius))
    return circles


SAMPLES = (-2.37, -1.13, -0.41, 0.29, 0.83, 1.61, 2.93, 4.57)


def _same_function(expr, known) -> bool:
    """Whether two formulas in x are the same function. They are compared by value first: a factored cubic with a
    surd coefficient and its expansion are the same curve whether or not simplify can show it, and two that differ
    at one sample are settled without it."""
    import sympy as sp
    agree = 0
    for x in SAMPLES:
        a, b = _at(expr, x), _at(known, x)
        if a is None and b is None:
            continue
        if a is None or b is None or abs(a - b) > 1e-9 * max(1.0, abs(a), abs(b)):
            return False
        agree += 1
    if agree >= 4:
        return True
    try:
        return sp.simplify(expr - known) == 0
    except (TypeError, ValueError, NotImplementedError, RecursionError):
        return False


def _stated(expr, known: list) -> bool:
    """Whether a drawn function is one of those the problem or the solution states."""
    return any(_same_function(expr, k) for k in known)


def _curve_issues(output: dict, conic_indexes: set[int], known: list, issues: list[str]) -> list:
    """One entry per curve, in order: (function, from, to) for a function of x, "conic" for a conic _apply_conics
    read, None for a curve that cannot be used."""
    curves: list = []
    for i, c in enumerate(output.get("curves", [])[:MAX_CURVES]):
        if i in conic_indexes or (isinstance(c, dict) and _conic_shaped(c.get("expr", ""))):
            curves.append("conic" if i in conic_indexes else None)  # read and checked by _apply_conics
            continue
        try:
            expr, _ = _function(c.get("expr", ""))
            start, end = _number(c.get("from", "")), _number(c.get("to", ""))
        except ValueError as error:
            issues.append(f"curve {i}: {error}")
            curves.append(None)
            continue
        if not start < end:
            issues.append(f"curve {i}: from must be less than to")
        if known and not _stated(expr, known):
            issues.append(f"curve {i}: y={c['expr']} is not a function the problem or the solution states")
        curves.append((expr, start, end))
    return curves


def _region_issues(output: dict, issues: list[str]) -> None:
    """A shaded region's upper function stays above its lower one across the range."""
    for r in output.get("regions", [])[:MAX_SHAPES]:
        try:
            upper, _ = _function(r.get("upper", ""))
            lower, _ = _function(r.get("lower", ""))
            start, end = _number(r.get("from", "")), _number(r.get("to", ""))
        except ValueError as error:
            issues.append(f"region: {error}")
            continue
        samples = [start + (end - start) * k / 8 for k in range(1, 8)]
        if not start < end or any((u := _at(upper, x)) is None or (v := _at(lower, x)) is None or u < v - TOLERANCE
                                  for x in samples):
            issues.append(f"region between {r['upper']} and {r['lower']}: upper must be above lower on ({r['from']}, {r['to']})")


def _angle_value_issues(m: dict, angle: float, issues: list[str]) -> None:
    """A right-angle mark sits on 90 degrees; an angle mark's printed value is the angle its points make."""
    name = f"{m['from']}{m['vertex']}{m['to']}"
    if m.get("kind") == "right_angle" and not _close(angle, 90.0):
        issues.append(f"right angle {name}: the points make {angle:.6g} degrees")
    if m.get("kind") != "angle" or not m.get("value"):
        return
    if not re.fullmatch(r"\d+(\.\d+)?", m["value"]):
        issues.append(f"angle {name}: value is the printed degrees as a plain number (30, 22.5), or \"\"")
        return
    try:
        if not _close(angle, _number(m["value"])):
            issues.append(f"angle {name}: printed {m['value']} degrees but the points make {angle:.6g}")
    except ValueError as error:
        issues.append(f"angle {name}: {error}")


def _mark_issues(output: dict, points: dict[str, Point], issues: list[str]) -> None:
    """A right-angle mark sits on a right angle, and a printed angle is the angle the points make."""
    for m in output.get("marks", [])[:MAX_MARKS]:
        vertex, a, b = (_where(points, issues, m.get(key, ""), "mark") for key in ("vertex", "from", "to"))
        if not (vertex and a and b):
            continue
        angle = _angle_at(vertex, a, b)
        if angle is None:
            issues.append(f"mark at {m['vertex']}: its rays need two other points")
            continue
        _angle_value_issues(m, angle, issues)


def _on_function(point: Point, curve: tuple) -> bool:
    """Whether the point satisfies the function within the range the curve is drawn over."""
    expr, start, end = curve
    y = _at(expr, point[0])
    return not (y is None or not _close(y, point[1]) or not start - TOLERANCE <= point[0] <= end + TOLERANCE)


def _on_curve_issues(output: dict, points: dict[str, Point], curves: list, issues: list[str]) -> set[str]:
    """The points that do lie on a curve they are said to be on."""
    on_curve: set[str] = set()
    for item in output.get("on_curves", []):
        name, index = item.get("point", ""), item.get("curve")
        point = _where(points, issues, name, "on_curves")
        if not isinstance(index, int) or not 0 <= index < len(curves) or curves[index] is None:
            issues.append(f"on_curves {name}: unknown curve {index!r}")
            continue
        if curves[index] == "conic":
            if point:
                on_curve.add(name)  # placed exactly on it by _apply_conics
            continue
        if point:
            if _on_function(point, curves[index]):
                on_curve.add(name)
            else:
                issues.append(f"point {name}: not on curve {index} within its range")
    return on_curve


def _printed_coordinate_issues(output: dict, on_curve: set[str], issues: list[str]) -> None:
    for p in output.get("points", []):
        if p.get("show_coordinates") and p.get("name") not in on_curve:
            issues.append(f"point {p.get('name')}: coordinates are printed only for a point on a listed curve")


def _piece_ends(output: dict, points: dict[str, Point], curves: list) -> list[Point]:
    """Where the drawn pieces of a graph end: each segment's end points and each function curve's two ends."""
    ends = [points[name] for s in output.get("segments", [])[:MAX_SEGMENTS] if isinstance(s, dict)
            for name in (s.get("from"), s.get("to")) if name in points]
    for curve in curves:
        if isinstance(curve, tuple):
            expr, start, end = curve
            ends += [(x, y) for x in (start, end) if (y := _at(expr, x)) is not None]
    return ends


def _dot_issues(output: dict, points: dict[str, Point], curves: list, piecewise: list | None,
                issues: list[str]) -> None:
    """An open dot marks the one-sided limit where a piece of the graph ends, so it sits at a drawn piece's end and
    never where a closed dot says the function takes that value; with the problem's piecewise function known, the
    open dot is at one of its one-sided limits but not at its value, and a closed dot at a jump is at its value (2022
    CSAT review: every end was drawn closed, against the explanation)."""
    ends = _piece_ends(output, points, curves)
    closed = [points[p["name"]] for p in output.get("points", []) if isinstance(p, dict) and not p.get("open")
              and p.get("name") in points]
    graph = piecewise[0] if piecewise and len(piecewise) == 1 else None
    for p in output.get("points", []):
        if not isinstance(p, dict) or p.get("name") not in points:
            continue
        x, y = at = points[p["name"]]
        if p.get("open"):
            if not any(_close(x, ex) and _close(y, ey) for ex, ey in ends):
                issues.append(f"open dot {p['name']}: it marks where a drawn piece of the graph ends (its one-sided "
                              "limit); put it at the end of a segment or curve, or make it a closed dot")
            if any(_close(x, cx) and _close(y, cy) for cx, cy in closed):
                issues.append(f"open dot {p['name']}: a closed dot sits at the same place; the function takes that "
                              "value there, so leave only the closed dot")
            if graph is not None:
                issues.extend(graph.open_dot_issues(p["name"], at))
        elif graph is not None and not p.get("aux"):
            issues.extend(graph.closed_dot_issues(p["name"], at))


def _aux_shape_issue(entry) -> str:
    """Why an entry is not a recipe with the point names it takes, or \"\" when it is one."""
    if not isinstance(entry, dict) or not isinstance(entry.get("recipe"), str):
        return "aux: each entry is {recipe, args, name}"
    recipe = entry["recipe"]
    if recipe not in AUX_ARGS:
        return f"aux recipe {recipe!r}: use one of {', '.join(AUX_ARGS)}"
    args = entry.get("args")
    if not isinstance(args, list) or len(args) != AUX_ARGS[recipe] or not all(isinstance(arg, str) for arg in args):
        return f"{recipe}: args names exactly {AUX_ARGS[recipe]} points"
    return ""


def _has_circle_at(output: dict, center: str) -> bool:
    return any(c.get("center") == center for c in output.get("circles", [])[:MAX_SHAPES])


def _aux_entry_issues(entry, output: dict, points: dict[str, Point], issues: list[str]) -> None:
    shape_issue = _aux_shape_issue(entry)
    if shape_issue:
        issues.append(shape_issue)
        return
    recipe, args = entry["recipe"], entry["args"]
    for arg in args:
        _where(points, issues, arg, recipe)
    name = entry.get("name") or ""
    if not isinstance(name, str) or (name and not NAME.match(name)):
        issues.append(f"{recipe} name {name!r}: a point name such as H or T1, or \"\" for the default")
    if recipe == "external_tangents" and args[1] in points and not _has_circle_at(output, args[1]):
        issues.append(f"external_tangents: no circle centred at {args[1]!r}")


def _aux_issues(output: dict, points: dict[str, Point], issues: list[str]) -> list:
    """The scene's auxiliary constructions as a list (empty when it is not one)."""
    aux = output.get("aux") or []
    if not isinstance(aux, list):
        issues.append("aux: a list of auxiliary constructions")
        aux = []
    if len(aux) > MAX_AUX:
        issues.append(f"at most {MAX_AUX} auxiliary constructions")
    for entry in aux[:MAX_AUX]:
        _aux_entry_issues(entry, output, points, issues)
    return aux


def _construction_issues(points: dict[str, Point], circles: list[tuple[str, float]], aux: list) -> list[str]:
    """What the renderer's construction rules refuse for these points, circles and recipes."""
    from server.geometry_aux import construction_problems
    return construction_problems(points, circles, aux)


def _element_issues(output: dict, functions: list | None, conic_indexes: set[int],
                    issues: list[str], piecewise: list | None = None) -> tuple[dict[str, Point], list, list]:
    """Every element of the scene against its coordinates. Returns the points' coordinates, the curves as
    _curve_issues reads them, and the auxiliary constructions."""
    if _caption_invalid(output.get("caption", "")):
        issues.append("caption: a few Korean words, at most 40 characters, without numbers or formulas")
    points = _point_issues(output, issues)
    _segment_issues(output, points, issues)
    _polygon_issues(output, points, issues)
    circles = _circle_issues(output, points, issues)
    curves = _curve_issues(output, conic_indexes, functions or [], issues)
    _region_issues(output, issues)
    _mark_issues(output, points, issues)
    _printed_coordinate_issues(output, _on_curve_issues(output, points, curves, issues), issues)
    _dot_issues(output, points, curves, piecewise, issues)
    aux = _aux_issues(output, points, issues)
    issues.extend(_construction_issues(points, circles, aux[:MAX_AUX]))
    return points, curves, aux


def _fact_issues(facts: list[str] | None, points: dict[str, Point]) -> list[str]:
    """The teacher-confirmed lengths (\\overline{AB}=5, \\overline{OB}=2\\sqrt{2}) hold for the scene's points."""
    issues = []
    for fact in facts or []:
        for a, b, written, value in confirmed_lengths(fact):
            if a in points and b in points and not _close(math.dist(points[a], points[b]), value):
                issues.append(f"the confirmed condition {a}{b}={written} does not hold for your points "
                              f"({math.dist(points[a], points[b]):.6g})")
    return issues


# A length the problem's own text states between two named points: AB = 4, PF = 10, PF' = 2\sqrt{3}. Only "=" with a
# plain number counts (a ratio AB : BC or an inequality PF' > PF is not a length).
STATED_LENGTH = re.compile(r"(?<![A-Za-z\\{])([A-Z]'?[0-9]?)([A-Z]'?[0-9]?)\s*=\s*([0-9]+(?:\.[0-9]+)?(?:\\sqrt\{[0-9]+\})?|\\sqrt\{[0-9]+\})"
                           r"(?![0-9.]|\s*[a-zA-Z(^\\])")


def _stated_length_issues(given: str, points: dict[str, Point]) -> list[str]:
    """The lengths the problem states between two points hold for the scene's points, whether or not the drawing
    prints them: an ellipse drawn with PF = 3 put P nearer the focus it named F' (live run G, 2026-12-05)."""
    issues = []
    for a, b, value in STATED_LENGTH.findall(given or ""):
        if a == b or a not in points or b not in points:
            continue
        try:
            wanted = _latex_length(value)
        except ValueError:
            continue
        found = math.dist(points[a], points[b])
        if not _close(found, wanted):
            issues.append(f"the problem states {a}{b}={value} but your points are {found:.6g} apart; place {a} and "
                          f"{b} (or name them) so it holds")
    return issues


def _segment_carries(output: dict, points: dict, shown: set, k: int, value: float) -> tuple[str, bool]:
    """The first stage-k segment as long as the value (\"\" for none), and whether one of them prints it."""
    element, displayed = "", False
    for s in output.get("segments", []):
        if _stage(s) != k or not {s.get("from"), s.get("to")} <= points.keys():
            continue
        a, b = points[s.get("from", "")], points[s.get("to", "")]
        if not _close(math.dist(a, b), value):
            continue
        name = f"{s.get('from')}{s.get('to')}"
        element = element or f"segment {name}"
        if s.get("length") and _close(_number(s["length"]), value) and name in shown:
            displayed = True
    return element, displayed


def _mark_carries(output: dict, points: dict, k: int, value: float) -> tuple[str, bool]:
    """The first stage-k mark whose angle is the value (\"\" for none), and whether one of them prints it."""
    element, displayed = "", False
    for mark in output.get("marks", []):
        if _stage(mark) != k or not {mark.get("vertex"), mark.get("from"), mark.get("to")} <= points.keys():
            continue
        angle = _angle_at(points[mark["vertex"]], points[mark["from"]], points[mark["to"]])
        if angle is None or not _close(angle, value):
            continue
        element = element or f"angle at {mark.get('vertex')}"
        if mark.get("value") and _close(_number(mark["value"]), value):
            displayed = True
    return element, displayed


def _radius_printed(output: dict, circle: dict, shown: set, k: int, value: float) -> bool:
    """Whether a segment from the circle's centre, drawn by stage k, prints the value as its length."""
    displayed = False
    for s in output.get("segments", []):
        if _stage(s) > k or not s.get("length"):
            continue
        if circle.get("center") in {s.get("from"), s.get("to")} and _close(_number(s["length"]), value) \
                and f"{s.get('from')}{s.get('to')}" in shown:
            displayed = True
    return displayed


def _circle_carries(output: dict, points: dict, shown: set, k: int, value: float) -> tuple[str, bool]:
    """The first stage-k circle whose radius is the value (\"\" for none), and whether a labelled radius segment
    drawn by then prints it."""
    element, displayed = "", False
    for circle in output.get("circles", []):
        if _stage(circle) != k or circle.get("center") not in points:
            continue
        try:
            radius = _number(circle.get("radius", ""))
        except ValueError:
            continue
        if not _close(radius, value):
            continue
        element = element or f"circle at {circle.get('center')}"
        displayed = _radius_printed(output, circle, shown, k, value) or displayed
    return element, displayed


def _unprinted_carrier(output: dict, points: dict, shown: set, k: int, value: float) -> str:
    """The first stage-k element carrying the value (a segment, then an angle mark, then a circle) when none of the
    elements carrying it prints it; \"\" when nothing carries it or one prints it."""
    carriers = (_segment_carries(output, points, shown, k, value), _mark_carries(output, points, k, value),
                _circle_carries(output, points, shown, k, value))
    if any(displayed for _, displayed in carriers):
        return ""
    return next((name for name, _ in carriers if name), "")


def _stage_labels(output: dict, count: int) -> dict[int, set] | None:
    """The owners of the labels each frame prints, or None when the drawing stage cannot hold the scene (it reports
    that itself)."""
    from server.scene_drawing import layout_scene, scene_from_stage
    try:
        spec = scene_from_stage(output)
        layouts = {k: layout_scene(spec.model_copy(update={"frame": k})) for k in range(count)}
    except (ValueError, TypeError, KeyError, IndexError):  # the drawing stage reports what it cannot hold
        return None
    return {k: {label.owner for label in layout.labels} for k, layout in layouts.items()}


def _value_display_issues(output: dict, stage_math: dict[int, str]) -> list[str]:
    """A stage that draws an element carrying the value its step computes must print that value. A circle's radius,
    a radius segment, a computed angle: the student has to see the number the step found (S02/S04/S06)."""
    stages = output.get("stages") or []
    if not stages or not stage_math:
        return []
    points = _coords(output)
    shown = _stage_labels(output, len(stages))
    if shown is None:
        return []
    issues: list[str] = []
    for k in range(1, len(stages)):
        for value, form in _math_forms(stage_math.get(k, "")):
            element = _unprinted_carrier(output, points, shown[k], k, value)
            if element:
                unit = "°" if element.startswith("angle") else ""
                issues.append(f"stage {k} (step {stages[k].get('stepId')!r}): the step computes {form}{unit} on "
                              f"{element}, but the stage does not print {form}{unit}. Put {form}{unit} on that "
                              f"segment or mark that angle in stage {k}.")
    return issues


def _radius_length(s: dict, points: dict) -> float | None:
    """The printed length of a labelled auxiliary segment between two known points, when it is a number."""
    if not s.get("aux") or not s.get("length") or not {s.get("from"), s.get("to")} <= points.keys():
        return None
    try:
        return _number(s["length"])
    except ValueError:
        return None


def _stops_inside(s: dict, points: dict, center: tuple[float, float], radius: float) -> bool:
    """Whether the segment runs from a point on the circle to a point strictly inside it."""
    distances = [math.dist(points[end], center) for end in (s.get("from"), s.get("to"))]
    return any(_close(distance, radius) for distance in distances) and any(
        0 < distance < radius and not _close(distance, radius) for distance in distances)


def _radius_issues(output: dict) -> list[str]:
    """An auxiliary segment drawn as a circle's radius must reach the centre: it must not run from a point on the
    circle to a point strictly inside it (T03: a short dashed radius that stops before O)."""
    issues = []
    points = _coords(output)
    for center, radius, center_name in _circle_values(output):
        for s in output.get("segments", []):
            value = _radius_length(s, points)
            if value is None or not _close(value, radius) or center_name in {s.get("from"), s.get("to")}:
                continue
            if _stops_inside(s, points, center, radius):
                issues.append(f"segment {s.get('from')}{s.get('to')} is labelled {s['length']}, the radius of the "
                              f"circle at {center_name}, but it stops inside the circle instead of reaching "
                              f"{center_name}")
    return issues
