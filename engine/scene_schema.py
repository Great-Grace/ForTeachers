"""The illustrate stage's wire contract: the scene schema, the task text sent to the model, and the limits both
state. Nothing here reads a scene; scene.py checks one against its own coordinates."""

from __future__ import annotations

import re

from contracts import object_schema
from stage_contract_adapter import STRING, STRINGS

BOOLEAN = {"type": "boolean"}
# A geometric series figure draws R1, R2 and R3 one inside the next (up to 4 points each) before the shaded area is
# added, so it needs more points and shapes than a single-step figure.
MAX_POINTS, MAX_SEGMENTS, MAX_SHAPES, MAX_CURVES, MAX_MARKS = 24, 30, 10, 3, 10
MAX_AUX = 6
# What the wire schema and the renderer hold, not what one explanation should get: a four-frame figure of a standard
# or mistakes explanation crowds out the text it belongs to (기하 27 read as "그림 4개", R6/R7), and every extra stage
# is a paid illustrate call with a 70% repair rate. A lesson walks the class through the construction and keeps five.
MAX_STAGES = 5
STAGE_CAPS = {"standard": 3, "mistakes": 3, "lesson": 5}
DEFAULT_STAGE_CAP = 3


def stage_cap(frame: str = "", max_frames: int = MAX_STAGES) -> int:
    """The most stages one explanation's form gets: its own cap, and never more than the caller already allows
    (a short explanation passes two). A form this module does not know gets the standard cap."""
    return min(max_frames, STAGE_CAPS.get(frame, DEFAULT_STAGE_CAP))


NAME = re.compile(r"^[A-Z][A-Za-z0-9']{0,3}$")
# Every drawable carries the stage it appears in (0 is the figure as the problem gives it, k the k-th step's addition).
STAGE = {"type": "integer", "description": "the stage this element first appears in: 0 for the problem's own figure, k for the k-th step's addition"}
STAGE_SCHEMA = object_schema({
    "stepId": {"type": "string", "description": "the id of the step whose addition this stage shows; \"\" for stage 0"},
    "caption": {"type": "string", "description": "a few Korean words naming what this stage adds, without numbers or formulas; \"\" for none"},
})
# The auxiliary constructions server/geometry_aux.py adds, with how many point names each takes.
AUX_ARGS = {"altitude": 3, "median": 3, "incircle": 3, "centroid": 3, "external_tangents": 2}
AUX_SCHEMA = object_schema({
    "recipe": {"type": "string", "enum": list(AUX_ARGS),
               "description": "altitude: perpendicular from args[0] to line args[1]args[2]; median: args[0] to the midpoint of args[1]args[2]; incircle and centroid: the triangle args[0]args[1]args[2]; external_tangents: tangents from args[0] to the circle centred at args[1]"},
    "args": {**STRINGS, "description": "point names the recipe uses, in the order the recipe describes; they must be points you list"},
    "name": {**STRING, "description": "name for the added point (default H, M, I, G); for external_tangents the prefix of the two tangent points (default T1, T2); empty for the default"},
    "stage": STAGE,
})
# How a point is shown. One enum instead of three flags: the schema is at the grammar's limit (54 properties, the
# compiled grammar refused at about 56, 2026-11-09). contracts.scene_from_wire turns it into the scene's own
# show_coordinates, named and open; a recorded scene with show_coordinates is read as before.
DOTS = ("named", "coordinates", "unnamed", "open")
DOT = {"type": "string", "enum": list(DOTS),
       "description": "named: a dot with its name; coordinates: its name and coordinates (only on a listed curve); "
                      "unnamed: a dot no step names, its coordinates shown on the axes; open: a hollow dot without a "
                      "name where a piece of a graph ends but the function does not take that value"}
TOLERANCE = 1e-6
SCENE_SCHEMA = object_schema({
    "draw": BOOLEAN,
    "caption": STRING,
    "axes": BOOLEAN,
    "stages": {"type": "array", "items": STAGE_SCHEMA,
               "description": "one entry per stage: stage 0 is the figure as the problem gives it (stepId \"\"), stage k the construction step k adds (stepId of that step); [] for a single drawing, at most 3"},
    # A point's curves ride on the point: a separate on_curves array of objects pushed the compiled grammar past
    # Anthropic's structured-output limit, and every illustrate call was refused with HTTP 400 (2026-11-09).
    # decode_wire turns them back into the scene's top-level on_curves.
    "points": {"type": "array", "items": object_schema({
        "name": STRING, "x": STRING, "y": STRING, "aux": BOOLEAN, "dot": DOT, "stage": STAGE,
        "on_curves": {"type": "array", "items": {"type": "integer"},
                      "description": "indexes into curves of the curves this point lies on; [] for none"}})},
    "segments": {"type": "array", "items": object_schema({
        "from": STRING, "to": STRING, "aux": BOOLEAN, "length": STRING, "stage": STAGE})},
    "polygons": {"type": "array", "items": object_schema({"vertices": STRINGS, "shade": BOOLEAN, "stage": STAGE})},
    "circles": {"type": "array", "items": object_schema({"center": STRING, "radius": STRING, "aux": BOOLEAN,
                                                         "stage": STAGE})},
    "curves": {"type": "array", "items": object_schema({
        "expr": STRING, "from": STRING, "to": STRING, "label": STRING, "aux": BOOLEAN, "stage": STAGE})},
    "regions": {"type": "array", "items": object_schema({
        "upper": STRING, "lower": STRING, "from": STRING, "to": STRING, "stage": STAGE})},
    "marks": {"type": "array", "items": object_schema({
        "kind": {"type": "string", "enum": ["right_angle", "angle"]}, "vertex": STRING, "from": STRING, "to": STRING,
        "value": STRING, "stage": STAGE})},
    "aux": {"type": "array", "items": AUX_SCHEMA,
            "description": "auxiliary constructions computed from your points and applied in order before drawing; [] for none"},
})
ILLUSTRATE_TASK = (
    "Decide whether one drawing would help a student follow this solution (a geometry figure with the auxiliary lines "
    "the solution uses, or a graph with the points and regions it finds); draw=false when it would not. When it would, "
    "describe the drawing as a scene on a coordinate plane: choose coordinates that satisfy every condition of the "
    "problem and every value the solution finds (for a figure without coordinates, place it, e.g. a right angle at the "
    "origin). All numbers and formulas in the grammar (sqrt(2), 3/2, pi, x^3-3*x+1). points: each named point (A, B, "
    "O, H, P1) with x and y; aux=true for a point the solution adds; dot says how it is shown: \"named\" (a dot "
    "with its name), \"coordinates\" (also its coordinates, only for a point on a listed curve), \"unnamed\" (a dot "
    "without a name, for a corner or end of a graph no step names: its coordinates are printed on the axes) or "
    "\"open\" (a hollow dot without a name where a piece of a graph ends but the function does not take that value, "
    "at the one-sided limit; the dot at the function value stays closed). Name only points the problem or the steps "
    "name; every other point is unnamed or open, never a letter of your own. Instead of computing a point's coordinates, write its x as how it is "
    "constructed and its y as \"\" — its exact coordinates are computed for you, so a foot, a midpoint or a length you "
    "build holds exactly: midpoint(A, B); divide(A, B, m, n) (internal division m:n); foot(P, A, B) (foot of the "
    "perpendicular from P to line AB); meet(A, B, C, D) (lines AB and CD); polar(A, r, t) (r from A at t degrees from "
    "the positive x-axis, e.g. B polar(A, 5, 0) and C polar(A, 3, 60) for AB=5, AC=3, angle A=60); rotate(P, C, t); "
    "reflect(P, A, B) (in line AB), reflect(P, M) (in point M); circle_line(O, r, A, B, k) (k-th point, 1 or 2 by x, where line AB meets the circle "
    "centred O with radius r); on(k, a) (the point of curve k at x=a; on(k, a, -1) the lower one on a conic); focus(k, "
    "i), vertex(k, i), centre(k) (i-th focus or vertex of conic curve k: 1 on the positive side of its axis, (5, 0) for "
    "x^2/9-y^2/16=1, 2 on the negative side; name each focus as the problem does, so a printed PF is the distance to "
    "the focus the problem calls F); directrix_foot(k, P) (foot of P on "
    "the directrix of parabola curve k); on_circle(O, r, t); circle_circle(O, r, Q, s, k); tangent_point(P, O, r, k) "
    "(where a tangent from P touches the circle); shift(P, A, B) (P moved by vector AB, a parallelogram's fourth "
    "vertex); scale(P, C, k) (a similar figure about centre C); divide_out(A, B, m, n); centroid, incenter, "
    "circumcenter or orthocenter(A, B, C); curve_meet(i, j, k) (where curves i and j meet). A choice k counts by x, "
    "then y, 1 the leftmost. Give the first one or two points plain coordinates to fix the layout and build "
    "the rest; prefer a construction whenever the problem states a length, angle, ratio, foot or a point on a curve. "
    "segments: from and to point names; aux=true for an auxiliary line the "
    "solution draws (printed dashed); length is the value to print beside it, \"\" for none; print only a length the "
    "problem or the steps write (a length the steps call k gets none). polygons: vertex names in "
    "order, shade=true to shade it. circles: center name and radius. curves: functions of x with the plotted range "
    "(from, to) and an optional label (y=f(x)); only functions the problem or the solution states. functions lists "
    "them: write a curve's expr, and a region's upper or lower, as @k for the k-th listed function (@0 the first) "
    "instead of retyping it, and a formula only for a function the list does not have. A parabola, ellipse "
    "or hyperbola the problem states is one curve written as its equation in x and y (x^2/9-y^2/16=1, y^2=8*x), never "
    "as square-root halves; its foci, vertices and the points you list on it (on_curves) are placed exactly for you. "
    "regions: the area "
    "between upper and lower functions of x from from to to, shaded. marks: right_angle or angle at vertex between the "
    "rays to from and to; value is the angle in degrees to print as a plain number (30, 22.5), \"\" for none. A point's on_curves lists the "
    "curves it lies on (indexes into curves), [] for none. aux: auxiliary constructions computed from your points and applied in order before drawing: "
    "altitude (vertex, base_a, base_b), median (vertex, base_a, base_b), incircle (three vertices), centroid (three "
    "vertices), external_tangents (external point, circle centre); name names the added point (defaults H, M, I, G; for "
    "external_tangents the prefix T of the two tangent points), \"\" for the default, and [] when none are needed. "
    "Their coordinates are computed for you and are not checked. Every printed length, angle and coordinate is checked "
    "against your coordinates, so use exact values. caption: a few Korean words naming what the drawing shows, without "
    "numbers or formulas. "
    "stages: when the figure grows from step to step, give one entry per stage (at most 3) and put the stage number on "
    "every point, segment, polygon, circle, curve, region, mark and auxiliary construction. Stage 0 is the figure as "
    "the problem gives it: stepId \"\" and the elements the problem already has. Stage k (k >= 1) adds the construction "
    "shown in step k: stepId is that step's id (selected_path.steps ids), caption a few Korean words for what it "
    "adds, and only the new elements carry stage k; an element drawn earlier stays at its earlier stage. Each stage "
    "after 0 must add a construction the step uses — an auxiliary line or foot, the next similar shape, or the "
    "length/angle the step computes, printed on that element — and nothing else: shading or labels alone belong in the "
    "previous stage. At most one stage per step, and a short explanation gets at most two frames. An element may use "
    "only points that exist at its own or an earlier stage, and stage 0 holds only what the problem itself gives "
    "(never aux=true). Name every point a stage adds exactly as that step names it; do not invent D, E, F. If the step "
    "computes a length, angle, radius or ratio that belongs to an element in its stage, print that value there. A "
    "radius ends at the circle's centre. A series problem draws R1 (stage 0), R2 and, only when the ratio is the point "
    "of the step, a third stage; do not draw every term. \n"
    "Leave stages [] for a figure that does not change from step to step. "
    "Name added elements exactly as the explanation does (steps_text has the steps' text and math; point_names "
    "lists the point names the problem and the steps use). A point, segment "
    "or circle marked aux=true must be tied to the steps in one of these ways: its name appears in a step's text or "
    "math; its printed length or value appears there (6 when a step writes 6^2); or it is the standard construction "
    "for a relation a step names — the foot of the perpendicular for a height or distance step, the radius to a "
    "chord's midpoint for a chord step, the radius to the centre only when the step is about the radius, or the legs "
    "of the right triangle for a Pythagoras or distance "
    "step. Points and lines the problem itself gives stay even when a step does not repeat their names. If an added "
    "element is still untied, rename it to the name the steps use (steps_text lists them) or leave it out when it is "
    "only decoration; never drop the rest of a valid figure for one untied element. Use the steps' point names "
    "exactly: do not label P' or a different letter when the steps say P for the same point. A problem whose text "
    "is about a figure — two similar triangles, a circle, a solid — should get draw=true even when its steps name no "
    "points: give the vertices the problem's letters or A, B, C, and put the steps' numbers on it. draw=false is for "
    "a problem no drawing would help, not for one whose points are hard to name. When the problem has its own figure "
    "(figure says so), do not redraw it: draw only when the drawing adds something a step uses (an auxiliary line or "
    "point, a shaded region, a printed value the steps compute, or a stage), else draw=false. A problem whose key is "
    "reading a graph (a cubic and a horizontal line, a piecewise function, a velocity graph) gets the graph. "
    "axes=true for a graph on the coordinate plane, false for a pure geometry figure.")
# Words that make a problem about a figure or a graph; bare 원 or 각 would also match 원소 or 생각.
DRAWING_WORDS = ("그림", "삼각형", "사각형", "다각형", "반지름", "지름", "원의", "원이", "원과", "원을", "원 위", "선분", "직선",
                 "곡선", "그래프", "넓이", "좌표평면", "접선", "수선", "평행", "수직", "중점", "둘러싸인", "\\angle",
                 "\\overline", "\\triangle")


def wants_drawing(problem_text: str, direction: dict | None) -> bool:
    """Whether the problem is about a figure or a graph, so a drawing may help: it came with a figure, or its text
    names figures, points, lines, curves or areas."""
    if isinstance(direction, dict) and direction.get("figure_image"):
        return True
    return any(word in problem_text for word in DRAWING_WORDS)


# Every drawable carries the stage it first appears in; a scene without stages is one drawing (stage 0).
DRAWABLES = ("points", "segments", "polygons", "circles", "curves", "regions", "marks", "aux")


# A curve or a region boundary written as a reference to the illustrate context's functions list: @0, @1, ...
LISTED = re.compile(r"^\s*@(\d+)\s*$")
# A run of point names in a text: A, P1, B', AB in \overline{AB}, ABC in 삼각형 ABC (each letter one point)
NAME_RUN = re.compile(r"(?<![A-Za-z\\])((?:[A-Z]'?[0-9]?){1,4})(?![A-Za-z])")
MAX_LISTED_FUNCTIONS, MAX_POINT_NAMES = 12, 20


MATHRM = re.compile(r"\\(?:mathrm|rm|text)\s*\{\s*([A-Z](?:[A-Z']|_[0-9]|_\{[0-9]\}|\\prime|\^)*)\s*\}")
SUBSCRIPT = re.compile(r"([A-Z]'?)_(?:\{\s*([0-9])\s*\}|([0-9])(?![0-9]))")
PRIME = re.compile(r"(?<=[A-Z])\s*(?:\^\s*\{\s*\\prime\s*\}|\^\s*\\prime(?![A-Za-z])|′|’)")
LOW_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def plain_names(text):
    """A text with its point names in the form the scene uses: F_1, F_{1}, \\mathrm{F}_1 and F₁ read F1, and
    F^{\\prime} reads F'. A problem that names its foci F_1 and F_2 had its drawing refused for those names, and
    its point_names said F (2022 수능 run, 2026-12-13). Lower-case names (a_1, x_2) are left as written."""
    if not isinstance(text, str) or not text:
        return text
    text = PRIME.sub("'", MATHRM.sub(r"\1", text))
    text = re.sub(r"(?<=[A-Z'])[₀-₉]", lambda found: found.group(0).translate(LOW_DIGITS), text)
    return SUBSCRIPT.sub(lambda found: found.group(1) + (found.group(2) or found.group(3)), text)


def point_names(texts: list[str]) -> list[str]:
    """The point names the problem and the steps use, in order of first use (F_1 as F1, the form a scene takes)."""
    names: list[str] = []
    for text in texts:
        for run in NAME_RUN.findall(plain_names(text or "")):
            for name in re.findall(r"[A-Z]'?[0-9]?", run):
                if name not in names:
                    names.append(name)
    return names[:MAX_POINT_NAMES]


POINT_KEYS = {"points": ("name",), "segments": ("from", "to"), "circles": ("center",),
              "marks": ("vertex", "from", "to"), "on_curves": ("point",), "aux": ("name",)}
CONSTRUCTION = re.compile(r"^\s*[a-z_]+\s*\(")


def with_plain_names(output):
    """The scene with every point name in its plain form (plain_names), wherever a name is written: the points, what
    joins them, and the constructions that build one point from others."""
    if not isinstance(output, dict):
        return output

    def plain(value):
        return plain_names(value.replace("$", "").strip()) if isinstance(value, str) else value

    changed = dict(output)
    for kind, keys in POINT_KEYS.items():
        if isinstance(output.get(kind), list):
            changed[kind] = [{**item, **{key: plain(item[key]) for key in keys if key in item}}
                             if isinstance(item, dict) else item for item in output[kind]]
    for kind, key in (("polygons", "vertices"), ("aux", "args")):
        if isinstance(changed.get(kind), list):
            changed[kind] = [{**item, key: [plain(name) for name in item[key]]}
                             if isinstance(item, dict) and isinstance(item.get(key), list) else item
                             for item in changed[kind]]
    if isinstance(changed.get("points"), list):
        changed["points"] = [{**p, "x": plain_names(p["x"])} if isinstance(p, dict) and isinstance(p.get("x"), str)
                             and CONSTRUCTION.match(p["x"]) else p for p in changed["points"]]
    return changed if changed != output else output  # a scene already in plain names is returned as it came


def with_listed_functions(output, functions: list[str]):
    """The scene with every @k in a curve's expr or a region's upper or lower replaced by the k-th listed function.
    A reference past the list is left as written, so the checks report it like any unreadable formula."""
    if not isinstance(output, dict):
        return output

    def pick(text):
        found = LISTED.match(text) if isinstance(text, str) else None
        return functions[int(found.group(1))] if found and int(found.group(1)) < len(functions) else text

    curves = [{**c, "expr": pick(c.get("expr"))} if isinstance(c, dict) else c for c in output.get("curves") or []]
    regions = [{**r, "upper": pick(r.get("upper")), "lower": pick(r.get("lower"))} if isinstance(r, dict) else r
               for r in output.get("regions") or []]
    return {**output, "curves": curves, "regions": regions}
