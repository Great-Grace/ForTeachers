"""Deterministic function graphs (F4): spec checks, bounded sampling, safe labels and the three outputs."""

from __future__ import annotations

import unittest

from pydantic import ValidationError

from server.diagrams import DiagramError, DiagramSpec, FunctionPlot, PlotPoint, _samples, render, typst_drawing

SQUARE = DiagramSpec(functions=[FunctionPlot(expr="x^2", start="0", end="1", label="y=x^2")],
                     points=[PlotPoint(x="1", y="1", label="(1, 1)")])


class DiagramTests(unittest.TestCase):
    def test_renders_png_svg_and_pdf(self):
        self.assertTrue(render(SQUARE, "png").startswith(b"\x89PNG"))
        self.assertIn(b"<svg", render(SQUARE, "svg")[:200])
        self.assertTrue(render(SQUARE, "pdf").startswith(b"%PDF"))

    def test_a_pole_breaks_the_curve_instead_of_joining_its_branches(self):
        runs = _samples(FunctionPlot(expr="1/(x-1)", start="0", end="2"))
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(x < 1 for x, _ in runs[0]) and all(x > 1 for x, _ in runs[1]))

    def test_labels_are_math_or_plain_strings_never_markup(self):
        spec = DiagramSpec(functions=[FunctionPlot(expr="x", start="0", end="1", label='#read("/etc/passwd")')],
                           points=[PlotPoint(x="0", y="0", label="]#panic()")])
        source = typst_drawing(spec)
        self.assertNotIn('#read', source.replace('"#read', ""))  # only inside a string literal
        self.assertIn('text("#read(\\"/etc/passwd\\")")', source)
        render(spec, "png")  # compiles: the label is shown as text

    def test_bad_specs_are_refused(self):
        for plot in (FunctionPlot(expr="x^2", start="1", end="0"),          # empty range
                     FunctionPlot(expr="x+y", start="0", end="1"),           # another letter
                     FunctionPlot(expr="sqrt(x)", start="-2", end="-1"),     # no real values
                     FunctionPlot(expr="__import__('os')", start="0", end="1")):
            with self.subTest(expr=plot.expr), self.assertRaises(DiagramError):
                typst_drawing(DiagramSpec(functions=[plot]))
        with self.assertRaises(ValidationError):
            DiagramSpec(functions=[])
        with self.assertRaises(ValidationError):
            DiagramSpec(functions=[FunctionPlot(expr="x", start="0", end="1")], xLabel="x)]#")


class FunctionFigureTests(unittest.TestCase):
    def test_a_graph_question_about_one_given_function_gets_its_graph(self):
        from server.diagrams import function_figure
        spec = function_figure([{"value": "y=-1/2*x^2+3*x-1"}], "꼭짓점의 좌표를 구한다", "(3, 7/2)")
        plot = spec.functions[0]
        self.assertEqual((plot.expr, plot.var), ("-1/2*x^2+3*x-1", "x"))
        self.assertLess(float(plot.start), 3)
        self.assertGreater(float(plot.end), 3)
        self.assertEqual([(p.x, p.y) for p in spec.points], [("3", "7/2")])  # the answer is on the graph
        # Extraction often keeps only the right-hand side under a function key (recorded runs, 2026-10-19)
        spec = function_figure([{"key": "function", "value": "x^3-6*x^2+9*x+1"}], "극댓값을 구한다", "5")
        self.assertEqual(spec.functions[0].expr, "x^3-6*x^2+9*x+1")
        self.assertIsNone(function_figure([{"key": "expression", "value": "x^2-1"}], "그래프", "1"))
        # A catalog answer [2, -1] is a point too
        self.assertEqual(len(function_figure([{"value": "y=x^2-4*x+3"}], "꼭짓점의 좌표", [2, -1]).points), 1)

    def test_no_graph_when_it_would_not_help_or_could_mislead(self):
        from server.diagrams import function_figure
        self.assertIsNone(function_figure([{"value": "y=2*x+1"}], "x=3일 때 y의 값을 구한다", "7"))  # not a graph question
        self.assertIsNone(function_figure([{"value": "y=a*x^2+1"}], "꼭짓점의 좌표", "(0, 1)"))  # a parameter
        self.assertIsNone(function_figure([{"value": "y=x^2"}, {"value": "y=x+2"}], "교점의 좌표", "(2, 4)"))  # two
        # An answer point off the graph is not marked
        self.assertEqual(function_figure([{"value": "y=x^2"}], "꼭짓점", "(1, 5)").points, [])


class SceneFunctionTests(unittest.TestCase):
    def test_a_function_named_but_never_written_out_is_a_drawing_error(self):
        # The 2026 수능 공통 13 region "x(x^2-2)f(x)" reached the sampler as a NameError and lost the problem
        from server.scene_curves import _function

        with self.assertRaises(DiagramError) as refused:
            _function("x*(x^2-2)*f(x)")
        self.assertIn("f", str(refused.exception))
        self.assertEqual(_function("x*(x^2-2)")(2.0), 4.0)


class FigureBlockTests(unittest.TestCase):
    def test_only_figure_blocks_carry_a_diagram(self):
        from server.models import DocBlock
        DocBlock(kind="figure", diagram=SQUARE)
        for bad in ({"kind": "figure"}, {"kind": "step", "diagram": SQUARE}):
            with self.subTest(bad=bad["kind"]), self.assertRaises(ValidationError):
                DocBlock(**bad)

    def test_exports_embed_the_drawing(self):
        import io
        import zipfile

        from server.docx_export import build_docx
        from server.models import DocBlock
        from server.pdf_export import build_pdf
        from server.tests.test_docx_export import golden_worksheet
        worksheet = golden_worksheet("standard", 1)
        problem = worksheet.problems[0]
        solution = problem.solution.model_copy(update={"document": [*problem.solution.document,
                                                                    DocBlock(id="fig", kind="figure", diagram=SQUARE)]})
        worksheet = worksheet.model_copy(update={"problems": [problem.model_copy(update={"solution": solution})]})
        self.assertIn(b"/Subtype /Image", build_pdf(worksheet, "student").replace(b"/Subtype/Image", b"/Subtype /Image"))
        with zipfile.ZipFile(io.BytesIO(build_docx(worksheet, "student"))) as package:
            self.assertTrue(any(name.startswith("word/media/") for name in package.namelist()))

    def test_the_screen_gets_svg_from_the_same_renderer(self):
        from server.testing import RunningServer
        running = RunningServer()
        self.addCleanup(running.close)
        reply = running.browser.request("POST", "/api/diagrams/render", SQUARE.model_dump())
        self.assertEqual(reply.status, 200)
        self.assertIn(b"<svg", reply.body[:200])
        bad = running.browser.request("POST", "/api/diagrams/render",
                                      {"functions": [{"expr": "sqrt(x)", "start": "-2", "end": "-1"}]})
        self.assertEqual((bad.status, bad.data["error"]["code"]), (422, "diagram_failed"))


class IsolatedCompileTests(unittest.TestCase):
    """Since 2026-11-08 a drawing is compiled in a child process (server.typst_worker), like a document: a compile
    that outlives RENDER_TIMEOUT is killed and reported as a drawing failure instead of holding a request thread."""

    def setUp(self):
        from server.diagrams import forget_renders
        forget_renders()  # these tests make the compile fail on purpose; a drawing kept by an earlier test would hide it

    def test_a_compile_past_the_timeout_is_a_drawing_failure_within_the_timeout(self):
        import sys
        import time
        from unittest.mock import patch
        sleeper = [sys.executable, "-c", "import time; time.sleep(5)"]
        started = time.monotonic()
        with (patch("server.typst_worker._worker_command", return_value=sleeper),
              patch("server.diagrams.RENDER_TIMEOUT", 0.2),
              self.assertRaises(DiagramError) as caught):
            render(SQUARE, "svg")
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertIn("did not finish", str(caught.exception))

    def test_the_screen_gets_the_usual_error_shape_when_the_compile_times_out(self):
        from unittest.mock import patch

        from server.testing import RunningServer
        running = RunningServer()
        self.addCleanup(running.close)
        with patch("server.diagrams.RENDER_TIMEOUT", 0.000001):
            reply = running.browser.request("POST", "/api/diagrams/render", SQUARE.model_dump())
        self.assertEqual((reply.status, reply.data["error"]["code"]), (422, "diagram_failed"))
        reply = running.browser.request("POST", "/api/diagrams/render", SQUARE.model_dump())
        self.assertEqual(reply.status, 200)  # the thread is free: the next request is served

    def test_a_child_that_exits_or_returns_no_drawing_is_a_drawing_failure(self):
        import sys
        from unittest.mock import patch
        for command in ([sys.executable, "-c", "import sys; sys.exit(1)"], [sys.executable, "-c", "print('not an svg')"]):
            with (self.subTest(command=command[-1]), patch("server.typst_worker._worker_command", return_value=command),
                  self.assertRaises(DiagramError)):
                render(SQUARE, "svg")

    def test_the_sandbox_closes_the_users_folders_the_data_folder_and_the_network(self):
        from pathlib import Path

        from server.typst_worker import CHECKOUT, sandbox_policy
        root = Path("/tmp/forteachers-root").resolve()  # /tmp is /private/tmp on macOS
        policy = sandbox_policy(root, [])
        self.assertIn('(deny network-outbound (remote ip "*:*"))', policy)
        self.assertIn('(deny file-read* file-write* (subpath "/Users"))', policy)
        self.assertIn(f'(allow file-read* (subpath "{CHECKOUT}"))', policy)
        self.assertIn(f'(allow file-read* file-write* (subpath "{root}"))', policy)
        # The two denials come last, so they win over the checkout's allowance.
        self.assertGreater(policy.index(f'(subpath "{CHECKOUT / "server" / "data"}")'), policy.index(f'(subpath "{CHECKOUT}")'))
        self.assertIn(f'(deny file-read* file-write* (literal "{CHECKOUT / ".env"}"))', policy.splitlines()[-1])


TRIANGLE_SCENE = {"draw": True, "caption": "직각삼각형", "axes": False,
                  "points": [{"name": n, "x": x, "y": y, "aux": False, "show_coordinates": False}
                             for n, x, y in (("C", "0", "0"), ("B", "3", "0"), ("A", "0", "4"))],
                  "segments": [{"from": "A", "to": "B", "aux": True, "length": "5"}],
                  "polygons": [{"vertices": ["A", "B", "C"], "shade": True}], "circles": [], "curves": [],
                  "regions": [], "marks": [{"kind": "right_angle", "vertex": "C", "from": "A", "to": "B", "value": ""}],
                  "on_curves": []}


class SceneFigureTests(unittest.TestCase):
    def test_a_checked_scene_opens_the_solution_and_every_export_draws_it(self):
        import io
        import zipfile

        from server.doc_blocks import assemble_document
        from server.docx_export import build_docx
        from server.harness import _figures
        from server.hwpx_export import build_hwpx
        from server.pdf_export import build_pdf
        from server.tests.test_docx_export import golden_worksheet
        worksheet = golden_worksheet("standard", 1)
        problem = worksheet.problems[0]
        figures = _figures(problem, None, {}, "5", TRIANGLE_SCENE)
        self.assertEqual([(f.id, f.diagram.kind) for f in figures], [("figure-scene", "scene")])
        self.assertIn(b"<svg", render(figures[0].diagram, "svg")[:200])
        document = assemble_document("standard", problem.solution, {"concept": "피타고라스 정리"}, figures)
        kinds = [block.kind for block in document]
        self.assertLess(kinds.index("figure"), kinds.index("step"))  # the drawing opens the solution
        worksheet = worksheet.model_copy(update={"problems": [problem.model_copy(update={
            "solution": problem.solution.model_copy(update={"document": document})})]})
        self.assertIn(b"/Subtype /Image", build_pdf(worksheet, "student").replace(b"/Subtype/Image", b"/Subtype /Image"))
        with zipfile.ZipFile(io.BytesIO(build_docx(worksheet, "student"))) as package:
            self.assertTrue(any(name.startswith("word/media/") for name in package.namelist()))
        with zipfile.ZipFile(io.BytesIO(build_hwpx(worksheet, "student"))) as package:
            self.assertTrue(any(name.startswith("BinData/") for name in package.namelist()))

    def test_without_a_scene_a_problem_that_needed_its_figure_shows_it_again(self):
        from server.harness import _figures
        from server.stage_contracts import Asset, SourceRef
        from server.tests.test_docx_export import golden_worksheet
        problem = golden_worksheet("standard", 1).problems[0]
        asset = Asset(id="a1", problemId=problem.id, contentHash="sha256:" + "0" * 64, mediaType="image/png",
                      source=SourceRef(sourceId="s", documentHash="sha256:" + "1" * 64, page=1, crop=(0.1, 0.1, 0.5, 0.5)))
        problem = problem.model_copy(update={"assets": [asset], "needsFigure": True, "figureFactsConfirmed": True})
        figures = _figures(problem, None, {}, "5", None)
        self.assertEqual([(f.id, f.diagram.kind, f.diagram.assetId) for f in figures], [("figure-source", "source", "a1")])
        self.assertEqual(_figures(problem.model_copy(update={"needsFigure": False}), None, {}, "5", None), [])
        # The exports take it from the page, like the problem's figure; without the page it is left out
        from server.export_document import Figure, problem_items
        from server.models import DocBlock
        solution = problem.solution.model_copy(update={"document": [
            DocBlock(id="figure-source", kind="figure", diagram=figures[0].diagram), *problem.solution.document]})
        problem = problem.model_copy(update={"solution": solution, "assets": [asset]})
        png = render(SQUARE, "png")
        shown = [item for item in problem_items(problem, "student", figures=lambda _p, _a: png) if isinstance(item, Figure)]
        self.assertEqual(len(shown), 2)  # under the problem text, and again in the solution
        self.assertFalse([item for item in problem_items(problem, "student") if isinstance(item, Figure)])

    def test_a_scene_label_never_becomes_markup(self):
        from server.scene_drawing import scene_from_stage, typst_scene
        evil = {**TRIANGLE_SCENE, "caption": '#read("/etc/passwd")'}
        self.assertNotIn("#read", typst_scene(scene_from_stage(evil)).replace('"#read', ""))

    def test_a_coordinate_is_its_exact_value_or_at_most_two_decimals(self):
        from server.diagrams import _coordinates, _short
        # An irrational point printed six digits: T(6.12372, -1.22474) (2026-10-30).
        self.assertEqual(_coordinates("5*sqrt(6)/2", "-sqrt(6)/2"), "(5√6/2, -√6/2)")
        self.assertEqual(_coordinates("4", "4*sqrt(3)"), "(4, 4√3)")
        self.assertEqual(_coordinates("1/2", "-3"), "(1/2, -3)")
        self.assertEqual(_coordinates("sqrt(2)+sqrt(3)", "2"), "(3.15, 2)")  # long exact form: rounded
        self.assertEqual(_short(6.12372), "6.12")
        self.assertEqual(_short(-1.22474), "-1.22")
        self.assertEqual(_short(-0.001), "0")

    def test_a_scene_prints_the_point_coordinates_from_its_own_formulas(self):
        from server.scene_drawing import scene_from_stage, typst_scene
        stage = {**TRIANGLE_SCENE,
                 "points": TRIANGLE_SCENE["points"] + [
                     {"name": "T", "x": "5*sqrt(6)/2", "y": "-sqrt(6)/2", "aux": False, "show_coordinates": True}],
                 "on_curves": [{"point": "T"}]}
        drawing = typst_scene(scene_from_stage(stage))
        self.assertIn('"T"; $(frac(5 sqrt(6), 2), -frac(sqrt(6), 2))$', drawing)  # typeset as math
        self.assertNotIn("6.12372", drawing)


if __name__ == "__main__":
    unittest.main()


class KeptDrawingTests(unittest.TestCase):
    """Since 2026-11-23 a compiled drawing is kept by its Typst source, and a file's figures are compiled together
    in one child process: the bytes are the same as compiling each alone."""

    CUBE = DiagramSpec(functions=[FunctionPlot(expr="x^3", start="-1", end="1", label="y=x^3")])
    LINE = DiagramSpec(functions=[FunctionPlot(expr="2*x+1", start="0", end="2")])

    def setUp(self):
        from server.diagrams import forget_renders
        forget_renders()

    def test_a_batch_gives_each_drawing_the_bytes_of_compiling_it_alone(self):
        from unittest.mock import patch

        from server import typst_worker
        from server.diagrams import forget_renders, prerender
        alone = [render(spec, "png") for spec in (SQUARE, self.CUBE, self.LINE)]
        forget_renders()
        prerender([SQUARE, self.CUBE, self.LINE])
        # Everything is kept now: a compile would be a second child process
        with patch.object(typst_worker, "compile_source", side_effect=AssertionError("compiled again")):
            self.assertEqual([render(spec, "png") for spec in (SQUARE, self.CUBE, self.LINE)], alone)

    def test_a_drawing_is_compiled_once_and_another_format_is_its_own(self):
        from unittest.mock import patch

        from server import typst_worker
        first = render(SQUARE, "svg")
        with patch.object(typst_worker, "compile_source", wraps=typst_worker.compile_source) as compiled:
            self.assertEqual(render(SQUARE, "svg"), first)
            self.assertEqual(compiled.call_count, 0)
            self.assertTrue(render(SQUARE, "png").startswith(b"\x89PNG"))
            self.assertEqual(compiled.call_count, 1)

    def test_a_failed_compile_is_not_kept_and_a_failed_batch_leaves_each_drawing_to_report_itself(self):
        import sys
        from unittest.mock import patch

        from server.diagrams import prerender
        broken = [sys.executable, "-c", "import sys; sys.exit(1)"]
        with patch("server.typst_worker._worker_command", return_value=broken):
            prerender([SQUARE, self.CUBE])  # never raises
            with self.assertRaises(DiagramError):
                render(SQUARE, "png")
        self.assertTrue(render(SQUARE, "png").startswith(b"\x89PNG"))  # nothing wrong was kept

    def test_a_source_typst_refuses_does_not_stop_the_rest_of_the_batch(self):
        import tempfile
        from pathlib import Path

        from server.typst_text import font_paths
        from server.typst_worker import compile_sources
        with tempfile.TemporaryDirectory() as root:
            documents = compile_sources(["#box[ok]", "#this-is-not-typst(", "#box[again]"], fonts=font_paths(),
                                        root=Path(root), timeout=20, fmt="png", ppi=300)
        self.assertEqual([d is not None for d in documents], [True, False, True])

    def test_the_kept_drawings_stay_under_the_byte_limit(self):
        from unittest.mock import patch

        from server import diagrams
        with patch.object(diagrams, "RENDER_CACHE_BYTES", 1):
            render(SQUARE, "svg")
            self.assertEqual(len(diagrams._rendered), 0)
