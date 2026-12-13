"""What ties a drawing's additions to the explanation: an auxiliary element is tied when a step names it, prints its
value, or asks for the standard construction it is. The untied ones are reported as repair instructions."""

from __future__ import annotations

import math
import re

from scene_geometry import (
    _circle_values,
    _close,
    _coords,
    _midpoint,
    _on_line,
    _perpendicular,
    _right_angle_vertices,
    _same_point,
    _segment_key,
    _stage,
)
from scene_schema import AUX_ARGS, DRAWABLES, TOLERANCE
from scene_steps import (
    CHORD_STEP_WORDS,
    DISTANCE_STEP_WORDS,
    HEIGHT_STEP_WORDS,
    RADIUS_STEP_WORDS,
    _has_step,
    _mentions,
    _names_hint,
    _point_hint,
    _scene_name_for,
    _step_names,
    _value_used,
)


def _construction_ties(aux: list[dict], steps: list[str], tied_points: set[str], tied_segments: set[frozenset[str]]):
    """A construction recipe is tied when the step names the relation it builds: an altitude is the foot of the
    perpendicular for a height or distance step, and so on."""
    distance, height = _has_step(steps, DISTANCE_STEP_WORDS), _has_step(steps, HEIGHT_STEP_WORDS)
    keep = set()
    for i, entry in enumerate(aux):
        if not isinstance(entry, dict):
            continue
        recipe = entry.get("recipe")
        if recipe == "altitude" and (height or distance):
            keep.add(i)
            tied_points.update(_construction_points([entry]))
    return keep


def _construction_points(aux: list[dict]) -> list[str]:
    """The point names the auxiliary recipes add, which the steps must name like any other point."""
    names = []
    for entry in aux:
        if not isinstance(entry, dict) or entry.get("recipe") not in AUX_ARGS:
            continue
        name = entry.get("name") or ""
        if not isinstance(name, str):
            continue
        if entry["recipe"] == "external_tangents":
            names += [(name or "T") + "1", (name or "T") + "2"]
        else:
            names.append(name or {"altitude": "H", "median": "M", "incircle": "I", "centroid": "G"}[entry["recipe"]])
    return names


def _prime_issues(output: dict, steps: list[str], only_stage: int | None = None) -> list[str]:
    """A figure that labels P' where the steps say P sends the student looking for a point the explanation never
    names. Only the steps' names decide: a problem that itself writes P' keeps it."""
    if not steps:
        return []
    names = {p.get("name", "") for p in output.get("points", [])
             if isinstance(p, dict) and (only_stage is None or _stage(p) == only_stage)}
    issues = []
    for name in sorted(names):
        if not name:
            continue
        wanted = _scene_name_for(name, names, steps)
        if wanted != name:
            issue = f"point {name}: the steps name {wanted}, not {name}; rename it to {wanted} or use the name the " \
                    f"steps do"
            if issue not in issues:
                issues.append(issue)
    return issues


def _tie_segment(key: frozenset[str], tied_points: set[str], tied_segments: set[frozenset[str]]) -> None:
    tied_segments.add(key)
    tied_points.update(key)


def _named_ties(output: dict, steps: list[str], named: list[str], tied_points: set[str],
                tied_segments: set[frozenset[str]]) -> None:
    """(a) A step names the element, or (b) a step prints the same length, exactly or as the same number. A staged
    addition must be used by its own step, not merely lie between two points the problem already gives (T12: an
    unused radius), so `named` leaves the problem's text out for one."""
    for p in output.get("points", []):
        if isinstance(p, dict) and p.get("aux") and _mentions(p.get("name", ""), steps):
            tied_points.add(p.get("name", ""))
    for s in output.get("segments", []):
        if not s.get("aux"):
            continue
        key = _segment_key(s)
        if all(_mentions(end, named) for end in key) or _value_used(s.get("length", ""), steps):
            _tie_segment(key, tied_points, tied_segments)


def _right_angle_ties(output: dict, tied_points: set[str], tied_segments: set[frozenset[str]]) -> None:
    """(c) The legs of a marked right angle, for a step about a height or a distance."""
    right = _right_angle_vertices(output)
    for s in output.get("segments", []):
        if not s.get("aux"):
            continue
        key = _segment_key(s)
        for m in output.get("marks", []):
            if m.get("kind") != "right_angle" or m.get("vertex") not in right:
                continue
            if m.get("vertex") in key and (m.get("from") in key or m.get("to") in key):
                _tie_segment(key, tied_points, tied_segments)


def _is_foot(name: str, other: str, points: dict[str, tuple[float, float]]) -> bool:
    """Whether `name` lies on a segment between two other points and the line to `other` is perpendicular to it."""
    for a, start in points.items():
        for b, end in points.items():
            if a == b or a in (name, other) or b in (name, other):
                continue
            if _on_line(points[name], start, end) and _perpendicular(points[name], points[other], start, end):
                return True
    return False


def _foot_ties(output: dict, points: dict[str, tuple[float, float]], tied_points: set[str],
               tied_segments: set[frozenset[str]]) -> None:
    """(c) A foot of a perpendicular: the aux point lies on the opposite side and its aux segment is perpendicular."""
    for name in points:
        for s in output.get("segments", []):
            if not s.get("aux") or name not in _segment_key(s):
                continue
            key = _segment_key(s)
            other = next(iter(key - {name}), "")
            if other in points and _is_foot(name, other, points):
                _tie_segment(key, tied_points, tied_segments)


def _chord_midpoint_ties(output: dict, points: dict[str, tuple[float, float]], center_name: str, a: str, b: str,
                         tied_points: set[str], tied_segments: set[frozenset[str]]) -> None:
    """The midpoint of the chord ab, and the auxiliary segment from the centre to it."""
    middle = _midpoint(points[a], points[b])
    for name, coords in points.items():
        if name in (a, b) or not _same_point(coords, middle):
            continue
        tied_points.add(name)
        for s in output.get("segments", []):
            key = _segment_key(s)
            if s.get("aux") and center_name in key and name in key:
                _tie_segment(key, tied_points, tied_segments)


def _chord_radius_ties(output: dict, steps: list[str], center_name: str, a: str, b: str, tied_points: set[str],
                       tied_segments: set[frozenset[str]]) -> None:
    """A radius to a chord's endpoint belongs to a step about the radius or the centre, not to any step that merely
    says 현 (geometry review 2026-10-31, T12: a radius no step uses)."""
    for s in output.get("segments", []):
        key = _segment_key(s)
        if (s.get("aux") and center_name in key and (a in key or b in key)
                and (_has_step(steps, RADIUS_STEP_WORDS) or _value_used(s.get("length", ""), steps))):
            _tie_segment(key, tied_points, tied_segments)


def _chord_ties(output: dict, points: dict[str, tuple[float, float]], steps: list[str], tied_points: set[str],
                tied_segments: set[frozenset[str]]) -> None:
    """(c) For a step about a chord: every pair of points on a circle is a chord of it."""
    for center, radius, center_name in _circle_values(output):
        on_circle = [name for name, coords in points.items()
                     if name != center_name and _close(math.dist(coords, center), radius)]
        for i, a in enumerate(on_circle):
            for b in on_circle[i + 1:]:
                _chord_midpoint_ties(output, points, center_name, a, b, tied_points, tied_segments)
                _chord_radius_ties(output, steps, center_name, a, b, tied_points, tied_segments)


def _circle_ties(output: dict, steps: list[str], told: list[str], tied_points: set[str]) -> set[int]:
    """Circles named by a step, carrying a used value, or centred on a tied point."""
    tied_circles: set[int] = set()
    for i, c in enumerate(output.get("circles", [])):
        if not c.get("aux"):
            continue
        center = c.get("center", "")
        if center in tied_points or _mentions(center, told) or _value_used(c.get("radius", ""), steps):
            tied_circles.add(i)
    return tied_circles


def _curve_ties(output: dict, told: list[str]) -> set[int]:
    """Curves without a label, or whose label a step or the problem uses."""
    tied_curves: set[int] = set()
    for i, c in enumerate(output.get("curves", [])):
        if not c.get("aux"):
            continue
        label = c.get("label", "")
        if not label or any(label in (text or "") for text in told):
            tied_curves.add(i)
    return tied_curves


def _tie_report(output: dict, aux: list[dict], steps: list[str], given: str = "",
                allow_given: bool = True) -> dict:
    """What the steps tie: an auxiliary point, segment, circle or curve is tied when a step names it, prints its
    value, or asks for the standard construction it is (foot of a perpendicular, radius to a chord, right-triangle
    legs). The rules are explicit so a scene can be checked and repaired deterministically."""
    told = [*steps, given] if given else list(steps)
    points = _coords(output)
    tied_points: set[str] = set()
    tied_segments: set[frozenset[str]] = set()
    distance = _has_step(steps, DISTANCE_STEP_WORDS)
    height = _has_step(steps, HEIGHT_STEP_WORDS)
    chord = _has_step(steps, CHORD_STEP_WORDS)
    _named_ties(output, steps, told if allow_given else list(steps), tied_points, tied_segments)
    # (c) the standard construction for a relation a step names.
    if distance or height:
        _right_angle_ties(output, tied_points, tied_segments)
        _foot_ties(output, points, tied_points, tied_segments)
    if chord:
        _chord_ties(output, points, steps, tied_points, tied_segments)
    tied_recipes = _construction_ties(aux, steps, tied_points, tied_segments)
    for key in list(tied_segments):
        tied_points.update(key)
    return {"points": tied_points, "segments": tied_segments, "recipes": tied_recipes,
            "circles": _circle_ties(output, steps, told, tied_points), "curves": _curve_ties(output, told)}


def _untied_point_issues(output: dict, report: dict, hint: str, mine) -> list[str]:
    issues: list[str] = []
    for p in output.get("points", []):
        if isinstance(p, dict) and mine(p) and p.get("aux") and p.get("name", "") not in report["points"]:
            issues.append(f"point {p.get('name')}: an auxiliary point no step names or uses; {hint}, or leave it "
                          f"out of the drawing if it is only decoration")
    return issues


def _untied_construction_issues(aux: list[dict], report: dict, hint: str, mine) -> list[str]:
    issues: list[str] = []
    for i, entry in enumerate(aux):
        if not mine(entry) or i in report["recipes"]:
            continue
        for name in _construction_points([entry]):
            if name not in report["points"]:
                issues.append(f"point {name}: added by an auxiliary construction no step asks for; {hint}, or leave "
                              f"the construction out of the drawing")
    return issues


def _untied_segment_issues(output: dict, report: dict, hint: str, mine) -> list[str]:
    issues: list[str] = []
    for s in output.get("segments", []):
        if not mine(s) or not s.get("aux") or _segment_key(s) in report["segments"]:
            continue
        issues.append(f"segment {s.get('from')}{s.get('to')}: an auxiliary line no step names or uses by length; "
                      f"{hint}, or leave it out of the drawing")
    return issues


def _untied_round_issues(output: dict, report: dict, hint: str, mine) -> list[str]:
    """Auxiliary circles and curves the steps do not tie."""
    issues: list[str] = []
    for i, c in enumerate(output.get("circles", [])):
        if mine(c) and c.get("aux") and i not in report["circles"]:
            issues.append(f"circle centred at {c.get('center')}: an auxiliary circle no step names or uses; {hint}, "
                          f"or leave it out of the drawing")
    for i, c in enumerate(output.get("curves", [])):
        if mine(c) and c.get("aux") and i not in report["curves"]:
            issues.append(f"curve {i}: an auxiliary curve whose label no step or the problem uses; name it as the "
                          f"steps do or leave it out of the drawing")
    return issues


def _visible_structure(output: dict, report: dict, steps: list[str], given: str,
                       only_stage: int | None) -> tuple[list[str], bool, set[str]]:
    """What the steps and the problem say, whether that gives names to prune against, and the points the figure
    cannot lose. A later stage must not keep a point alive: structure is judged only from what this stage can
    already show."""
    points = _coords(output)
    told = [*steps, given] if given else list(steps)
    visible = output if only_stage is None else {
        **output, **{kind: [item for item in output.get(kind) or [] if _stage(item) <= only_stage]
                     for kind in DRAWABLES}}
    prune = bool(_step_names(told)) or bool(_circle_values(visible))
    return told, prune, _structural_points(visible, report, steps, given, points) if prune else set(points)


def _unnamed_point_issues(p: dict, told: list[str], hint: str, prune: bool, structural: set[str],
                          only_stage: int | None) -> list[str]:
    """A drawn, non-auxiliary point no step or the problem names. A dot drawn without a name (a graph's corner or
    open end) needs none."""
    issues: list[str] = []
    if p.get("named") is False or p.get("open"):
        return issues
    if prune and p.get("name", "") not in structural:
        issues.append(f"point {p.get('name')}: no step or the problem names it; {hint}, or leave it out of the "
                      f"drawing if it is only decoration")
    # A point added by a later step must be the name that step uses; a letter only the figure knows leaves the
    # student looking for it (S02/S04/S06, geometry review 2026-10-31).
    if only_stage is not None and only_stage > 0 and not _mentions(p.get("name", ""), told):
        issues.append(f"point {p.get('name')}: stage {only_stage} adds it but its step never names it "
                      f"({_point_hint(told)}); rename it to one of those names or leave the point out")
    return issues


def _unnamed_element_issues(output: dict, report: dict, steps: list[str], given: str, hint: str, mine,
                            only_stage: int | None) -> list[str]:
    """Drawn, non-auxiliary points no step or the problem names, and the lines that join them."""
    issues: list[str] = []
    told, prune, structural = _visible_structure(output, report, steps, given, only_stage)
    for p in output.get("points", []):
        if isinstance(p, dict) and mine(p) and not p.get("aux"):
            issues.extend(_unnamed_point_issues(p, told, hint, prune, structural, only_stage))
    for s in output.get("segments", []):
        if mine(s) and not s.get("aux") and prune and not _segment_key(s) <= structural:
            issues.append(f"segment {s.get('from')}{s.get('to')}: a point it joins is not named by a step or the "
                          f"problem; name both ends or leave the line out")
    return issues


def _spoken_by_steps(output: dict, aux: list[dict], steps: list[str], given: str = "",
                     only_stage: int | None = None) -> list[str]:
    """A drawing element the explanation adds must be tied to the steps: named, valued, or the standard construction
    a step asks for. Returns every untied element as a repair instruction that names what the steps do use. With
    `only_stage`, the steps are that stage's step and only the elements it adds are reported, so each addition must
    be tied to the step that draws it rather than to any later step."""
    report = _tie_report(output, aux, steps, given, allow_given=only_stage is None)
    hint = _names_hint(steps)
    mine = lambda item: only_stage is None or _stage(item) == only_stage

    issues = [*_untied_point_issues(output, report, hint, mine),
              *_untied_construction_issues(aux, report, hint, mine),
              *_untied_segment_issues(output, report, hint, mine),
              *_untied_round_issues(output, report, hint, mine)]
    issues.extend(_unnamed_element_issues(output, report, steps, given, hint, mine, only_stage))
    issues.extend(_prime_issues(output, steps, only_stage))
    return issues


def _reached(graph: dict[str, set[str]], name: str, start: str) -> set[str]:
    """The points reachable from `start` without passing through `name`."""
    reached, stack = set(), [start]
    while stack:
        current = stack.pop()
        if current == name or current in reached:
            continue
        reached.add(current)
        stack.extend(graph[current])
    return reached


def _cycle_points(names: set[str], edges: list[tuple[str, str]]) -> set[str]:
    """Points on a closed outline of given segments: the vertices of a triangle or quadrilateral stay even when no
    step names them, because the figure itself is the problem's shape."""
    graph: dict[str, set[str]] = {name: set() for name in names}
    for a, b in edges:
        if a in graph and b in graph:
            graph[a].add(b)
            graph[b].add(a)
    on_cycle = set()
    for name, neighbours in graph.items():
        for start in neighbours:
            reached = _reached(graph, name, start)
            if any(other in reached for other in neighbours if other != start):
                on_cycle.add(name)
                break
    return on_cycle


def _segment_structure(output: dict, told: list[str], steps: list[str]) -> tuple[set[str], list[tuple[str, str]]]:
    """The ends of the segments a step or the problem names or whose length a step uses, and the given (non-auxiliary)
    segments as edges of the figure's outline."""
    structural: set[str] = set()
    edges: list[tuple[str, str]] = []
    for s in output.get("segments", []):
        if not isinstance(s, dict):
            continue
        key = _segment_key(s)
        if len(key) == 2 and all(_mentions(end, told) for end in key) or _value_used(s.get("length", ""), steps):
            structural.update(key)
        if not s.get("aux") and len(key) == 2:
            edges.append(tuple(key))
    return structural, edges


def _circle_structure(output: dict, points: dict[str, tuple[float, float]]) -> set[str]:
    """The centre of every circle and the points on it."""
    structural: set[str] = set()
    for center, radius, center_name in _circle_values(output):
        structural.add(center_name)
        for name, coords in points.items():
            if _close(math.dist(coords, center), radius):
                structural.add(name)
    return structural


def _curve_structure(output: dict) -> set[str]:
    """The points said to lie on a curve, the points whose coordinates are printed and the dots drawn without a name
    (a graph's corners and ends, read off the axes)."""
    structural: set[str] = set()
    for item in output.get("on_curves", []):
        if isinstance(item, dict):
            structural.add(item.get("point", ""))
    for p in output.get("points", []):
        if isinstance(p, dict) and (p.get("show_coordinates") or p.get("named") is False or p.get("open")):
            structural.add(p.get("name", ""))
    return structural


def _intercept_structure(given: str, points: dict[str, tuple[float, float]]) -> set[str]:
    """The problem may ask for an intercept without naming the point: keep the intercept the question is about."""
    structural: set[str] = set()
    if re.search(r"x\s*\$?\s*절편", given):
        structural.update(name for name, (_, y) in points.items() if abs(y) <= TOLERANCE)
    if re.search(r"y\s*\$?\s*절편", given):
        structural.update(name for name, (x, _) in points.items() if abs(x) <= TOLERANCE)
    return structural


def _structural_points(output: dict, report: dict, steps: list[str], given: str,
                       points: dict[str, tuple[float, float]]) -> set[str]:
    """Points the figure cannot lose: named by the steps or the problem, on a named or valued segment, in the
    problem's own outline, on a kept circle, or tied to the steps."""
    told = [*steps, given] if given else list(steps)
    structural = {name for name in points if _mentions(name, told)}
    named, edges = _segment_structure(output, told, steps)
    structural.update(named)
    for poly in output.get("polygons", []):
        if isinstance(poly, dict):
            structural.update(poly.get("vertices", []))
    structural.update(_circle_structure(output, points))
    structural.update(report["points"])
    structural.update(_cycle_points(set(points), edges))
    structural.update(_curve_structure(output))
    structural.update(_intercept_structure(given, points))
    return structural
