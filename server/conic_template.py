"""Conic figures from a template: the conic in textbook form plus named points the template places exactly.

Conics are 28% of the explanation drawings (QA figures 2026-11-21) and were drawn as square-root halves with
coordinates the model computed. Here the model (or a rule) only names the conic and the points, and every coordinate
is computed exactly with sympy, so a focus, a point on the curve or a foot on the directrix is where it must be.

    conic_scene({
        "conic": {"kind": "parabola", "p": "2"},                     # y^2 = 8x
        "points": [{"name": "F", "at": "focus"},
                   {"name": "P", "on": "y", "value": "4"},           # the point of the curve with y = 4
                   {"name": "H", "foot_on_directrix": "P"}],         # foot of the perpendicular from P
        "segments": [{"a": "P", "b": "F"}, {"a": "P", "b": "H"}],
        "axes": True})

Point kinds: "at": "focus" | "vertex" | "center" (index 1 or 2 for the two foci or vertices: 1 on the positive side),
"at": [x, y] for a free point, "on": "x" | "y" with "value" (and "sign" 1 or -1 for which of the two points), and
"foot_on_directrix": <point name> for a parabola. The result is a scene_drawing.SceneSpec as a dict.
"""

from __future__ import annotations

import sympy as sp
from conics import Conic, ConicError, X, Y
from conics import number as _num
from conics import text as _text

from server.scene_drawing import SceneSpec

ConicTemplateError = ConicError


def conic_scene(spec: dict) -> dict:
    conic = Conic(spec.get("conic") or {})
    placed: dict[str, tuple[sp.Expr, sp.Expr]] = {}
    for item in spec.get("points", []):
        name = item.get("name")
        if not isinstance(name, str) or name in placed:
            raise ConicTemplateError(f"point name {name!r} is missing or used twice")
        if item.get("at") == "focus":
            placed[name] = conic.focus(int(item.get("index", 1)))
        elif item.get("at") == "vertex":
            placed[name] = conic.vertex(int(item.get("index", 1)))
        elif item.get("at") == "center":
            placed[name] = (conic.h, conic.k)
        elif isinstance(item.get("at"), list):
            placed[name] = (_num(item["at"][0]), _num(item["at"][1]))
        elif item.get("on") in ("x", "y"):
            placed[name] = conic.on(item["on"], _num(item["value"]), int(item.get("sign", 1)))
        elif "foot_on_directrix" in item:
            source = item["foot_on_directrix"]
            if source not in placed:
                raise ConicTemplateError(f"point {source} is used before it is placed")
            placed[name] = conic.foot_on_directrix(placed[source])
        else:
            raise ConicTemplateError(f"point {name}: unknown placement")
    for item in spec.get("points", []):
        if "on" in item:
            x, y = placed[item["name"]]
            if sp.simplify(conic.equation().subs({X: x, Y: y})) != 0:
                raise ConicTemplateError(f"point {item['name']} is not on the curve")
    source = spec.get("conic") or {}
    scene = {
        "schemaVersion": "2", "kind": "scene", "caption": spec.get("caption", ""), "axes": bool(spec.get("axes")),
        "points": [{"name": name, "x": _text(x), "y": _text(y), "stage": 0} for name, (x, y) in placed.items()],
        "segments": [{"a": s["a"], "b": s["b"], "aux": bool(s.get("aux")), "length": s.get("length", "")}
                     for s in spec.get("segments", [])],
        "marks": spec.get("marks", []),
        "conics": [{"kind": conic.kind, "h": _text(conic.h), "k": _text(conic.k), "a": _text(conic.a),
                    "b": _text(conic.b), "p": _text(conic.p), "axis": conic.axis, "reach": source.get("reach", ""),
                    "asymptotes": bool(source.get("asymptotes")), "directrix": bool(source.get("directrix"))}],
    }
    return SceneSpec.model_validate(scene).model_dump()


def distance(scene: dict, a: str, b: str) -> sp.Expr:
    """The exact distance between two named points of a built scene (for checks and tests)."""
    points = {p["name"]: (_num(p["x"]), _num(p["y"])) for p in scene["points"]}
    (ax, ay), (bx, by) = points[a], points[b]
    return sp.radsimp(sp.sqrt(sp.simplify((ax - bx) ** 2 + (ay - by) ** 2)))
