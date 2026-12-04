"""The drawings a figure block can carry, as validated models: a function graph (F4), an explanation scene or the
problem's own figure (F8). Models only; drawing them is server/diagrams.py and server/scene_drawing.py."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator

from server.scene_spec import SceneSpec
from server.stage_contracts import Model

Formula = Annotated[str, Field(min_length=1, max_length=200)]


class FunctionPlot(Model):
    expr: Formula  # in var, e.g. 5-4*cos(theta)
    var: Annotated[str, Field(min_length=1, max_length=20)] = "x"
    start: Formula
    end: Formula
    label: Annotated[str, Field(max_length=60)] = ""  # open grammar, e.g. y=x^2


class PlotPoint(Model):
    x: Formula
    y: Formula
    label: Annotated[str, Field(max_length=20)] = ""
    guides: bool = True  # dashed lines to the axes


class DiagramSpec(Model):
    schemaVersion: Literal["1"] = "1"
    kind: Literal["function_graph"] = "function_graph"
    functions: Annotated[list[FunctionPlot], Field(min_length=1, max_length=3)]
    points: Annotated[list[PlotPoint], Field(max_length=8)] = Field(default_factory=list)
    xLabel: Annotated[str, Field(max_length=20)] = "x"
    yLabel: Annotated[str, Field(max_length=20)] = "y"

    @field_validator("xLabel", "yLabel")
    @classmethod
    def plain_axis_name(cls, value: str) -> str:
        if value and not value.replace("_", "").isalnum():
            raise ValueError("Axis names are letters and digits")
        return value


class SourceFigure(Model):
    """The problem's own figure shown again in the explanation (F8): one of the problem's assets, not a drawing."""
    schemaVersion: Literal["1"] = "1"
    kind: Literal["source"] = "source"
    assetId: Annotated[str, Field(min_length=1, max_length=100)]


# A figure block's drawing: a function graph (F4), an explanation scene or the problem's own figure (F8).
Diagram = Annotated[DiagramSpec | SceneSpec | SourceFigure, Field(discriminator="kind")]
