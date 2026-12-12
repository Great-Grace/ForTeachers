"""An explanation scene as a validated model (F8): points, segments, circles, curves, conics, marks, auxiliary
constructions and the stages an evolving figure is shown in. Models only; server/scene_drawing.py draws them."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from server.aux_rules import construction_problems
from server.drawing_base import DiagramError, number
from server.stage_contracts import Model

Formula = Annotated[str, Field(min_length=1, max_length=200)]
Name = Annotated[str, Field(pattern=r"^[A-Z][A-Za-z0-9']{0,3}$")]
STAGE = Annotated[int, Field(ge=0, le=4)]  # the stage an element first appears in (0: the problem's own figure)


class ScenePoint(Model):
    """A dot. named=False draws it without its name (its name only joins it to segments): a limit graph's corners
    were lettered L, A, B, C, D, G, E, F, R that the explanation never used (2022 CSAT review). open=True draws a
    hollow dot, where a piece of a graph ends but the function does not take that value."""
    name: Name
    x: Formula
    y: Formula
    aux: bool = False
    showCoordinates: bool = False
    named: bool = True
    open: bool = False
    hidden: bool = False  # no dot at all: a point only an angle mark's ray runs through (the code's own graphs)
    stage: STAGE = 0


class SceneSegment(Model):
    a: Name
    b: Name
    aux: bool = False
    length: Annotated[str, Field(max_length=60)] = ""  # open grammar, printed beside the segment
    stage: STAGE = 0


class ScenePolygon(Model):
    vertices: Annotated[list[Name], Field(min_length=3, max_length=8)]
    shade: bool = False
    stage: STAGE = 0


class SceneCircle(Model):
    center: Name
    radius: Formula
    aux: bool = False
    stage: STAGE = 0


class SceneCurve(Model):
    expr: Formula  # in x
    start: Formula
    end: Formula
    label: Annotated[str, Field(max_length=60)] = ""
    aux: bool = False
    stage: STAGE = 0


class SceneConic(Model):
    """A parabola, ellipse or hyperbola in its textbook form, drawn whole (two branches, a closed oval) rather than as
    the square-root halves a function curve allows: those took four of the three curves a scene holds (QA figures
    2026-11-21, conics 28% of all drawings).

    parabola, axis x: (y-k)^2 = 4p(x-h); axis y: (x-h)^2 = 4p(y-k).
    ellipse: (x-h)^2/a^2 + (y-k)^2/b^2 = 1.
    hyperbola, axis x: (x-h)^2/a^2 - (y-k)^2/b^2 = 1; axis y: (y-k)^2/a^2 - (x-h)^2/b^2 = 1.
    reach: how far along the axis an open curve is drawn from its vertex (parabola) or centre (hyperbola); empty to
    fit the scene's points. asymptotes and directrix are drawn dashed across the view."""
    kind: Literal["parabola", "ellipse", "hyperbola"]
    h: Formula = "0"
    k: Formula = "0"
    a: Formula = "1"
    b: Formula = "1"
    p: Formula = "1"
    axis: Literal["x", "y"] = "x"
    reach: Annotated[str, Field(max_length=200)] = ""
    asymptotes: bool = False
    directrix: bool = False
    aux: bool = False
    stage: STAGE = 0


class SceneRegion(Model):
    upper: Formula
    lower: Formula
    start: Formula
    end: Formula
    stage: STAGE = 0


class SceneMark(Model):
    kind: Literal["right_angle", "angle"]
    vertex: Name
    a: Name
    b: Name
    value: Annotated[str, Field(max_length=30)] = ""  # degrees
    stage: STAGE = 0


class SceneAux(Model):
    """An auxiliary construction server/geometry_aux.py adds from the scene's own points."""
    recipe: Literal["altitude", "median", "incircle", "centroid", "external_tangents"]
    args: Annotated[list[Name], Field(min_length=2, max_length=3)]
    name: Annotated[str, Field(pattern=r"^(?:[A-Z][A-Za-z0-9']{0,3})?$")] = ""  # "" keeps the recipe's default
    stage: STAGE = 0


class SceneStage(Model):
    """One step of an evolving figure: stage 0 is the figure as the problem gives it, stage k the k-th step's
    addition; the caption names what the stage adds."""
    stepId: Annotated[str, Field(max_length=100)] = ""
    caption: Annotated[str, Field(max_length=40)] = ""


class SceneSpec(Model):
    schemaVersion: Literal["2", "3"] = "2"
    kind: Literal["scene"] = "scene"
    caption: Annotated[str, Field(max_length=40)] = ""
    axes: bool = False
    # The axes' names when they are not x and y: a velocity graph's t and v (set by the code's own graph drawing)
    axisNames: Annotated[list[Annotated[str, Field(pattern=r"^[a-zA-Z]$")]], Field(max_length=2)] = \
        Field(default_factory=list)
    stages: Annotated[list[SceneStage], Field(max_length=5)] = Field(default_factory=list)
    # Which stage this drawing shows; every block of one staged scene carries the whole scene and its own frame, so
    # the frames share one extent and one set of label positions.
    frame: STAGE = 0
    points: Annotated[list[ScenePoint], Field(max_length=24)] = Field(default_factory=list)
    segments: Annotated[list[SceneSegment], Field(max_length=30)] = Field(default_factory=list)
    polygons: Annotated[list[ScenePolygon], Field(max_length=10)] = Field(default_factory=list)
    circles: Annotated[list[SceneCircle], Field(max_length=10)] = Field(default_factory=list)
    curves: Annotated[list[SceneCurve], Field(max_length=3)] = Field(default_factory=list)
    conics: Annotated[list[SceneConic], Field(max_length=3)] = Field(default_factory=list)
    regions: Annotated[list[SceneRegion], Field(max_length=10)] = Field(default_factory=list)
    marks: Annotated[list[SceneMark], Field(max_length=10)] = Field(default_factory=list)
    aux: Annotated[list[SceneAux], Field(max_length=6)] = Field(default_factory=list)

    @field_validator("points")
    @classmethod
    def unique_names(cls, value: list[ScenePoint]) -> list[ScenePoint]:
        if len({p.name for p in value}) != len(value):
            raise ValueError("Point names must be unique")
        return value

    @model_validator(mode="after")
    def frame_is_a_stage(self):
        if self.stages and self.frame >= len(self.stages):
            raise ValueError(f"frame {self.frame} is not one of the {len(self.stages)} stages")
        if not self.stages and self.frame:
            raise ValueError("a scene without stages has only frame 0")
        return self

    @model_validator(mode="after")
    def aux_points_are_new_and_constructible(self):
        """Auxiliary constructions add points; a raw render request must not replace a point the scene already has."""
        if not self.aux:
            return self
        points = {}
        for p in self.points:
            try:
                points[p.name] = (number(p.x), number(p.y))
            except (DiagramError, IndexError, AttributeError):
                pass  # an unreadable coordinate still fails at drawing with its own message
        circles = []
        for c in self.circles:
            try:
                circles.append((c.center, number(c.radius)))
            except (DiagramError, IndexError, AttributeError):
                pass
        issues = construction_problems(points, circles, [entry.model_dump() for entry in self.aux])
        if issues:
            raise ValueError("; ".join(issues))
        return self


def scene_from_stage(output: dict) -> SceneSpec:
    """The illustrate stage's checked output as a stored scene (schemaVersion 3 when it has stages)."""
    on_curve = {item["point"] for item in output.get("on_curves", [])}
    stages = output.get("stages") or []
    return SceneSpec(
        schemaVersion="3" if stages else "2",
        caption=output.get("caption", ""), axes=bool(output.get("axes")),
        axisNames=list(output.get("axis_names") or [])[:2],
        stages=[SceneStage(stepId=stage.get("stepId", ""), caption=stage.get("caption", "")) for stage in stages],
        points=[ScenePoint(name=p["name"], x=p["x"], y=p["y"], aux=p.get("aux", False),
                           showCoordinates=p.get("show_coordinates", False) and p["name"] in on_curve,
                           named=p.get("named", True) and not p.get("open", False), open=p.get("open", False),
                           hidden=p.get("hidden", False),
                           stage=p.get("stage", 0))
                for p in output.get("points", [])],
        segments=[SceneSegment(a=s["from"], b=s["to"], aux=s.get("aux", False), length=s.get("length", ""),
                              stage=s.get("stage", 0))
                  for s in output.get("segments", [])],
        polygons=[ScenePolygon(vertices=p["vertices"], shade=p.get("shade", False), stage=p.get("stage", 0))
                  for p in output.get("polygons", [])],
        circles=[SceneCircle(center=c["center"], radius=c["radius"], aux=c.get("aux", False), stage=c.get("stage", 0))
                 for c in output.get("circles", [])],
        curves=[SceneCurve(expr=c["expr"], start=c["from"], end=c["to"], label=c.get("label", ""),
                           aux=c.get("aux", False), stage=c.get("stage", 0))
                for c in output.get("curves", []) if _conic_of(c) is None],
        conics=[SceneConic(**_conic_of(c), asymptotes=bool(c.get("guides")) and _conic_of(c)["kind"] == "hyperbola",
                           directrix=bool(c.get("guides")) and _conic_of(c)["kind"] == "parabola",
                           aux=c.get("aux", False), stage=c.get("stage", 0))
                for c in output.get("curves", []) if _conic_of(c) is not None],
        regions=[SceneRegion(upper=r["upper"], lower=r["lower"], start=r["from"], end=r["to"], stage=r.get("stage", 0))
                 for r in output.get("regions", [])],
        marks=[SceneMark(kind=m["kind"], vertex=m["vertex"], a=m["from"], b=m["to"], value=m.get("value", ""),
                         stage=m.get("stage", 0))
               for m in output.get("marks", [])],
        aux=[SceneAux(recipe=a["recipe"], args=a["args"], name=a.get("name") or "", stage=a.get("stage", 0))
             for a in output.get("aux") or []])


def _conic_of(curve: dict) -> dict | None:
    """A stage curve written as a parabola, ellipse or hyperbola equation in x and y, as SceneConic fields."""
    expr = curve.get("expr", "") if isinstance(curve, dict) else ""
    left, _, right = expr.partition("=")
    if "y" not in expr or left.strip() == "y" or right.strip() == "y":
        return None
    from conics import read_conic
    conic = read_conic(expr)
    return conic.params() if conic is not None else None
