"""Deterministic function graphs (ADR-003, F4): a DiagramSpec of verified formulas becomes one Typst drawing.

The spec holds only formulas in the open grammar, numbers and short labels; nothing a model writes reaches the
page as markup. The same drawing is embedded in the PDF (vector), and compiled to PNG for Word and HWPX and to SVG
for the screen. Sampling is bounded (SAMPLES points per function) and never evaluates Python.
"""

from __future__ import annotations

import hashlib
import math
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from server.diagram_specs import Diagram as Diagram  # noqa: PLC0414 - explicit re-export
from server.diagram_specs import DiagramSpec as DiagramSpec  # noqa: PLC0414 - explicit re-export
from server.diagram_specs import Formula as Formula  # noqa: PLC0414 - explicit re-export
from server.diagram_specs import FunctionPlot as FunctionPlot  # noqa: PLC0414 - explicit re-export
from server.diagram_specs import PlotPoint as PlotPoint  # noqa: PLC0414 - explicit re-export
from server.diagram_specs import SourceFigure as SourceFigure  # noqa: PLC0414 - explicit re-export
from server.drawing_base import DiagramError as DiagramError  # noqa: PLC0414 - explicit re-export
from server.drawing_base import bounds as _bounds
from server.drawing_base import coordinates as _coordinates  # noqa: F401 - kept importable from here
from server.drawing_base import label as _label
from server.drawing_base import number as _number
from server.drawing_base import short as _short
from server.scene_spec import SceneSpec
from server.typst_text import font_paths

SAMPLES = 240
WIDTH_MM, HEIGHT_MM = 64.0, 44.0
PAD_MM = 5.0  # room for axis names and labels inside the box


def _samples(plot: FunctionPlot) -> list[list[tuple[float, float]]]:
    """Runs of finite points; a pole or an undefined stretch breaks the curve."""
    import sympy as sp
    from open_math import MathSyntaxError, parse_statement
    a, b = _number(plot.start), _number(plot.end)
    if not a < b:
        raise DiagramError("The range must run from a smaller to a larger value")
    try:
        expr = parse_statement(plot.expr).clauses[0].operands[0]
    except MathSyntaxError as error:
        raise DiagramError(f"Not a formula: {plot.expr}") from error
    symbol = next((s for s in expr.free_symbols if s.name == plot.var), sp.Symbol(plot.var))
    if expr.free_symbols - {symbol}:
        raise DiagramError("The formula has a letter other than its variable")
    function = sp.lambdify(symbol, expr, modules=["math"])
    runs, current = [], []
    for i in range(SAMPLES + 1):
        x = a + (b - a) * i / SAMPLES
        try:
            y = complex(function(x))
            ok = abs(y.imag) < 1e-9 and math.isfinite(y.real)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            ok = False
        if ok:
            current.append((x, y.real))
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    if not runs:
        raise DiagramError("The function has no real values on the range")
    return runs


def _anchored(x_mm: float, y_mm: float, content: str, right: bool = False) -> str:
    """Content whose left (or right) edge sits at x, so a label near the right side never runs off the box."""
    if right:
        return f"place(top + right, dx: {-(WIDTH_MM - x_mm):.2f}mm, dy: {y_mm:.2f}mm, {content})"
    return f"place(dx: {x_mm:.2f}mm, dy: {y_mm:.2f}mm, {content})"


def _mm(value: float) -> str:
    return f"{value:.2f}mm"


class _Plane:
    """The part of the plane a graph shows, and where its coordinates land in the fixed box (mm)."""

    def __init__(self, x0: float, x1: float, y0: float, y1: float):
        self.x0, self.x1, self.y0, self.y1 = x0, x1, y0, y1
        self.width, self.height = WIDTH_MM - 2 * PAD_MM, HEIGHT_MM - 2 * PAD_MM
        # each axis runs through 0 when 0 is in view, else along the lower edge
        self.ax_y = self.py(0.0) if self.inside(0.0) else self.py(y0)
        self.ax_x = self.px(0.0) if x0 <= 0 <= x1 else self.px(x0)

    def px(self, x: float) -> float:
        return PAD_MM + (x - self.x0) / (self.x1 - self.x0) * self.width

    def py(self, y: float) -> float:
        return PAD_MM + (self.y1 - y) / (self.y1 - self.y0) * self.height

    def inside(self, y: float) -> bool:
        return self.y0 <= y <= self.y1


def _plane(runs: list[list[tuple[float, float]]], points: list[tuple[float, float, PlotPoint]]) -> _Plane:
    """The view that holds the curves and the points, with an axis brought in when it is near."""
    xs = [x for run in runs for x, _ in run] + [x for x, _, _ in points]
    ys = [y for run in runs for _, y in run]
    x0, x1 = min(xs), max(xs)
    x0, x1 = (min(x0, 0.0), max(x1, 0.0)) if x0 <= 0 <= x1 or abs(min(abs(x0), abs(x1))) < (x1 - x0) * 0.3 else (x0, x1)
    y0, y1 = _bounds(ys, tuple(y for _, y, _ in points) + ((0.0,) if min(ys) <= 0 <= max(ys) else ()))
    if y0 > 0 and y0 < (y1 - y0) * 0.5:
        y0 = 0.0  # show the x-axis when the curve sits just above it
    if y1 < 0 and -y1 < (y1 - y0) * 0.5:
        y1 = 0.0
    return _Plane(x0, x1, y0, y1)


def _axes(plane: _Plane, spec: DiagramSpec) -> list[str]:
    """Both axes with their names, and O where they cross in view."""
    px, py, ax_x, ax_y = plane.px, plane.py, plane.ax_x, plane.ax_y
    x0, x1, y0, y1 = plane.x0, plane.x1, plane.y0, plane.y1
    out = [f"place(line(start: ({_mm(px(x0) - 1)}, {_mm(ax_y)}), end: ({_mm(px(x1) + 2)}, {_mm(ax_y)}), stroke: axis))",
           f"place(line(start: ({_mm(ax_x)}, {_mm(py(y0) + 1)}), end: ({_mm(ax_x)}, {_mm(py(y1) - 2)}), stroke: axis))",
           f"place(dx: {_mm(px(x1) + 2.2)}, dy: {_mm(ax_y - 1.6)}, {_label(spec.xLabel)})",
           f"place(dx: {_mm(ax_x + 1)}, dy: {_mm(py(y1) - 4.6)}, {_label(spec.yLabel)})"]
    if x0 <= 0 <= x1 and plane.inside(0.0):
        out.append(f"place(dx: {_mm(ax_x - 3.2)}, dy: {_mm(ax_y + 0.6)}, text(style: \"italic\", \"O\"))")
    return out


def _clipped(run: list[tuple[float, float]], plane: _Plane) -> list[list[tuple[float, float]]]:
    """The run's stretches inside the box, so a pole does not shoot off the page."""
    segments, current = [], []
    for x, y in run:
        if plane.inside(y):
            current.append((x, y))
        elif current:
            segments.append(current)
            current = []
    if current:
        segments.append(current)
    return segments


def _curves(plane: _Plane, runs: list[list[tuple[float, float]]]) -> list[str]:
    out = []
    for run in runs:
        for segment in _clipped(run, plane):
            if len(segment) < 2:
                continue
            moves = [f"curve.move(({_mm(plane.px(segment[0][0]))}, {_mm(plane.py(segment[0][1]))}))"]
            moves += [f"curve.line(({_mm(plane.px(x))}, {_mm(plane.py(y))}))" for x, y in segment[1:]]
            out.append(f"place(curve(stroke: 0.9pt + ink, {', '.join(moves)}))")
    return out


def _marked_point(plane: _Plane, x: float, y: float, point: PlotPoint) -> list[str]:
    """A point's dot with its dashed guides to the axes and its label."""
    px, py, ax_x, ax_y = plane.px, plane.py, plane.ax_x, plane.ax_y
    out = []
    if point.guides:
        out.append(f"place(line(start: ({_mm(px(x))}, {_mm(py(y))}), end: ({_mm(px(x))}, {_mm(ax_y)}), "
                   f"stroke: (paint: rgb(\"#777777\"), thickness: 0.4pt, dash: \"dashed\")))")
        out.append(f"place(line(start: ({_mm(px(x))}, {_mm(py(y))}), end: ({_mm(ax_x)}, {_mm(py(y))}), "
                   f"stroke: (paint: rgb(\"#777777\"), thickness: 0.4pt, dash: \"dashed\")))")
    out.append(f"place(dx: {_mm(px(x) - 0.7)}, dy: {_mm(py(y) - 0.7)}, circle(radius: 0.7mm, fill: ink))")
    if point.label:
        right = px(x) > WIDTH_MM * 0.65  # near the right edge the label goes to the left of the point
        # Below the x-axis the label goes under the point, so it never sits on the axis line.
        label_y = py(y) + 1.0 if py(y) > ax_y else max(py(y) - 4.2, 0.0)
        out.append(_anchored(px(x) - 1.2 if right else px(x) + 1.2, label_y, _label(point.label), right))
    return out


def typst_drawing(spec: DiagramSpec) -> str:
    """The graph as Typst content (a fixed-size box), for embedding in a document or compiling alone."""
    runs = [run for plot in spec.functions for run in _samples(plot)]
    points = [(_number(p.x), _number(p.y), p) for p in spec.points]
    plane = _plane(runs, points)
    out = [f"box(width: {_mm(WIDTH_MM)}, height: {_mm(HEIGHT_MM)}, {{",
           'set text(size: 8pt, tracking: 0pt)',
           "let ink = rgb(\"#222222\")", "let axis = 0.5pt + rgb(\"#555555\")"]
    out += _axes(plane, spec)
    out += _curves(plane, runs)
    for x, y, point in points:
        if plane.x0 <= x <= plane.x1 and plane.inside(y):
            out += _marked_point(plane, x, y, point)
    out.append("})")
    drawing = "\n".join(out)
    captions = [_label(plot.label) for plot in spec.functions if plot.label]
    if not captions:
        return drawing
    # Function names go in a caption under the graph, where they can never cross a curve or leave the box.
    caption = ", ".join(f"[#{c}]" if c.startswith("text(") else c for c in captions)
    return (f"block(breakable: false, {{ {drawing}\nalign(center, block(above: 1mm, text(size: 8pt, "
            f"[{caption}])))\n}})")


def drawing(spec: Diagram) -> str:
    """A drawn diagram as Typst content; the problem's own figure is an image the exporters take from the page."""
    if isinstance(spec, SourceFigure):
        raise DiagramError("The problem's own figure is not drawn")
    if isinstance(spec, SceneSpec):
        from server.scene_drawing import typst_scene  # scene_drawing builds on this module's siblings
        return typst_scene(spec)
    return typst_drawing(spec)


RENDER_TIMEOUT: float = 20.0  # a drawing is a few hundred lines; a compile past this is killed, not awaited


# Compiled drawings kept by what was compiled: the same Typst source in the same format is the same bytes, whoever
# asks. An export draws each figure once for the file and the preview draws them again after every edit; without
# this each drawing cost a child process (0.7 to 1.3 s). Failures are never kept.
RENDER_CACHE_BYTES = 48 * 1024 * 1024
_rendered: OrderedDict[str, bytes] = OrderedDict()
_rendered_lock = threading.Lock()


def _source(spec: Diagram) -> str:
    return f'#set page(width: auto, height: auto, margin: 1mm, fill: white)\n#{drawing(spec)}'


def _key(source: str, fmt: str) -> str:
    return hashlib.sha256(f"{fmt}\0{source}".encode()).hexdigest()


def _kept(key: str) -> bytes | None:
    with _rendered_lock:
        found = _rendered.get(key)
        if found is not None:
            _rendered.move_to_end(key)
        return found


def _keep(key: str, document: bytes) -> None:
    if len(document) > RENDER_CACHE_BYTES:
        return
    with _rendered_lock:
        _rendered[key] = document
        _rendered.move_to_end(key)
        while sum(len(value) for value in _rendered.values()) > RENDER_CACHE_BYTES:
            _rendered.popitem(last=False)


def forget_renders() -> None:
    """Drop every kept drawing (tests that make the compile fail on purpose start from nothing kept)."""
    with _rendered_lock:
        _rendered.clear()


def render(spec: Diagram, fmt: Literal["png", "svg", "pdf"] = "png") -> bytes:
    """The drawing alone, compiled with the bundled fonts in an isolated child process (server.typst_worker). The
    compile root is an empty directory, never the checkout, so no file is readable from the drawing source whatever
    a spec carries; a compile that outlives RENDER_TIMEOUT is a drawing failure, never a hung request thread."""
    from server.typst_worker import TypstWorkerError, compile_source
    source = _source(spec)
    key = _key(source, fmt)
    kept = _kept(key)
    if kept is not None:
        return kept
    try:
        with tempfile.TemporaryDirectory() as root:
            document = compile_source(source, fonts=font_paths(), root=Path(root), timeout=RENDER_TIMEOUT, fmt=fmt,
                                      ppi=300 if fmt == "png" else None)
    except TypstWorkerError as error:
        raise DiagramError(f"Drawing failed: {error}") from error
    _keep(key, document)
    return document


def prerender(specs: Sequence[Diagram], fmt: Literal["png", "svg", "pdf"] = "png") -> None:
    """Draw several figures in one child process ahead of `render`, which then finds them kept. Only a saving:
    a figure that cannot be drawn, or a batch that fails or times out, is left for `render` to report as before."""
    from server.typst_worker import TypstWorkerError, compile_sources
    wanted: dict[str, str] = {}
    for spec in specs:
        if isinstance(spec, SourceFigure):
            continue
        try:
            source = _source(spec)
        except DiagramError:
            continue
        key = _key(source, fmt)
        if _kept(key) is None:
            wanted[key] = source
    if len(wanted) <= 1:  # one drawing gains nothing from a batch
        return
    try:
        with tempfile.TemporaryDirectory() as root:
            documents = compile_sources(list(wanted.values()), fonts=font_paths(), root=Path(root),
                                        timeout=RENDER_TIMEOUT, fmt=fmt, ppi=300 if fmt == "png" else None)
    except TypstWorkerError:
        return
    for key, document in zip(wanted, documents, strict=True):
        if document is not None:
            _keep(key, document)


GRAPH_WORDS = ("그래프", "꼭짓점", "최댓값", "최솟값", "극댓값", "극솟값", "극값", "증가", "감소", "교점", "접선", "개형",
               "대칭축", "치역")


def _given_function(facts: list[dict]):
    """The problem's one function y=... or f(x)=... in x alone, as (expression, variable, written form)."""
    import sympy as sp
    from open_math import MathSyntaxError, parse_statement
    found = []
    for fact in facts:
        value = fact.get("value")
        if not isinstance(value, str):
            continue
        if "=" not in value:
            # Extraction often keeps only the right-hand side: {"key": "function", "value": "x^3-6*x^2+9*x+1"}
            if "function" not in str(fact.get("key", "")) and "함수" not in str(fact.get("key", "")):
                continue
            value = f"y={value}"
        try:
            clause = parse_statement(value).clauses[0]
        except (MathSyntaxError, IndexError):
            continue
        if clause.ops != ("=",):
            continue
        left, right = clause.operands
        named = getattr(left, "is_Symbol", False) and left.name == "y" or isinstance(left, sp.core.function.AppliedUndef)
        variables = right.free_symbols
        if named and len(variables) == 1 and not (isinstance(left, sp.core.function.AppliedUndef)
                                                  and left.args != (next(iter(variables)),)):
            found.append((right, next(iter(variables)), value))
    return found[0] if len(found) == 1 else None


def _point(answer: object):
    """A final answer that is one point (a, b) or [a, b], as two numbers."""
    from open_math import MathSyntaxError, parse_statement
    if isinstance(answer, list) and len(answer) == 2 and all(isinstance(v, int | float) for v in answer):
        return float(answer[0]), float(answer[1])
    if not isinstance(answer, str):
        return None
    text = answer.strip().strip("$")
    if not (text.startswith("(") and text.endswith(")")):
        return None
    try:
        values = parse_statement(text).clauses[0].operands[0]
        a, b = (complex(v.evalf()) for v in values)
    except (MathSyntaxError, TypeError, ValueError, AttributeError):
        return None
    return (a.real, b.real) if abs(a.imag) + abs(b.imag) < 1e-9 else None


def _turning_points(expr, var) -> list[float]:
    """Where the graph has something to show: its critical points and its real roots (six of each at most)."""
    import sympy as sp
    xs = []
    try:
        for found in (sp.solve(sp.diff(expr, var), var), sp.solve(expr, var)):
            xs += [float(v) for v in found if v.is_real][:6]
    except (NotImplementedError, TypeError, ValueError):
        pass
    return xs


def _answer_on_graph(expr, var, answer: object) -> tuple[float, float] | None:
    """The final answer as a point, when it is one and lies on the graph."""
    point = _point(answer)
    if point is None:
        return None
    try:
        on_graph = abs(float(expr.subs(var, point[0])) - point[1]) < 1e-9
    except (TypeError, ValueError):
        on_graph = False
    return point if on_graph else None


def function_figure(facts: list[dict], goal: str, answer: object) -> DiagramSpec | None:
    """A graph for a problem about one given function (vertex, extrema, increase, ...), drawn from the extracted
    function alone. Its range covers the critical points, the real roots and an answer point; None when the problem
    is not about such a graph or the function cannot be drawn."""
    if not any(word in goal for word in GRAPH_WORDS):
        return None
    given = _given_function(facts)
    if given is None:
        return None
    expr, var, written = given
    xs = _turning_points(expr, var)
    point = _answer_on_graph(expr, var, answer)
    if point is not None:
        xs.append(point[0])
    low, high = (min(xs), max(xs)) if xs else (-3.0, 3.0)
    margin = max(2.0, (high - low) * 0.3)
    low, high = math.floor(low - margin), math.ceil(high + margin)
    label = written.replace(" ", "")
    points = [PlotPoint(x=_short(point[0]), y=_short(point[1]), label=f"({_short(point[0])}, {_short(point[1])})")] \
        if point is not None else []
    spec = DiagramSpec(functions=[FunctionPlot(expr=written.split("=", 1)[1].strip(), var=var.name, start=str(low),
                                               end=str(high), label=label[:60])],
                       points=points, xLabel=var.name if var.name.isalnum() else "x")
    try:
        typst_drawing(spec)
    except DiagramError:
        return None
    return spec
