"""Which auxiliary constructions a scene can take: the points each recipe adds and why one cannot be built.

Pure rules over coordinates, with no scene model: the scene model's own validator (server/scene_spec.py) and the
constructions (server/geometry_aux.py) both use them."""

from __future__ import annotations

import math
import re

POINT_NAMES = {"altitude": "H", "median": "M", "incircle": "I", "centroid": "G"}
AUX_ARG_COUNT = {"altitude": 3, "median": 3, "incircle": 3, "centroid": 3, "external_tangents": 2}
POINT_NAME = re.compile(r"^[A-Z][A-Za-z0-9']{0,3}$")


def output_names(recipe: str, name: str = "") -> tuple[str, ...]:
    """The point names a construction adds, from its explicit name or its default."""
    if recipe == "external_tangents":
        prefix = name or "T"
        return (prefix + "1", prefix + "2")
    return (name or POINT_NAMES[recipe],) if recipe in POINT_NAMES else ()


def construction_problems(points: dict[str, tuple[float, float]], circles: list[tuple[str, float]],
                          aux: list[dict]) -> list[str]:
    """Why these auxiliary constructions cannot be added: a point they add is already taken, or the input geometry
    has no construction (a zero-length base, collinear triangle, or a point not strictly outside its circle).

    The scene check rejects these before drawing, and the renderer's SceneSpec rejects them too, so an accepted scene
    is drawn without replacing any point. Entries malformed in another way are left to the caller.
    """
    issues: list[str] = []
    scene_names = set(points)
    added: set[str] = set()
    for entry in aux:
        if not isinstance(entry, dict):
            continue
        recipe = entry.get("recipe")
        if recipe not in AUX_ARG_COUNT:
            continue
        args = entry.get("args")
        if not isinstance(args, list) or len(args) != AUX_ARG_COUNT[recipe] or not all(isinstance(a, str) for a in args):
            continue
        name = entry.get("name") or ""
        if not isinstance(name, str):
            continue
        for output in output_names(recipe, name):
            if not POINT_NAME.match(output):
                issues.append(f"{recipe}: the added point {output!r} is not a point name such as H or T1")
            elif output in scene_names:
                issues.append(f"{recipe}: the added point {output!r} already exists in the scene; choose another name")
            elif output in added:
                issues.append(f"{recipe}: the added point {output!r} is already added by another auxiliary construction")
            else:
                added.add(output)
        try:
            coords = [points[arg] for arg in args]
        except KeyError:
            continue
        if recipe in ("altitude", "median"):
            (ax, ay), (bx, by) = coords[1], coords[2]
            if (bx - ax) ** 2 + (by - ay) ** 2 < 1e-9:
                issues.append(f"{recipe}: the base through {args[1]!r} and {args[2]!r} has zero length")
        elif recipe in ("incircle", "centroid"):
            a, b, c = coords
            cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(cross) <= 1e-9 * max(1.0, math.dist(a, b) * math.dist(a, c)):
                issues.append(f"{recipe}: the points {args[0]!r}, {args[1]!r} and {args[2]!r} are collinear")
        elif recipe == "external_tangents":
            radius = next((r for centre, r in circles if centre == args[1]), None)
            if radius is None or radius <= 0:
                continue
            if math.dist(coords[0], points[args[1]]) <= radius + 1e-6:
                issues.append(f"external_tangents: {args[0]!r} is inside or on the circle centred at {args[1]!r}, "
                              f"so it has no tangent")
    return issues
