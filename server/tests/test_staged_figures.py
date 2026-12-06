"""A staged explanation figure: one block per stage, each after its step, and never merged with a neighbour in an
export (todo 46)."""

from __future__ import annotations

import io
import unittest
import zipfile

from PIL import Image

from server.doc_blocks import assemble_document
from server.docx_export import build_docx, document_xml
from server.export_document import Figure, worksheet_items
from server.harness import _figures, scene_figure_blocks
from server.hwpx_export import build_hwpx
from server.models import Solution, Step, Worksheet
from server.pdf_export import typst_source
from server.tests.test_docx_export import golden_worksheet

STAGES = [{"stepId": "", "caption": "주어진 삼각형"},
          {"stepId": "s1", "caption": "변을 그린다"},
          {"stepId": "s2", "caption": "수선의 발을 잡는다"}]
TRIANGLE_SCENE = {
    "draw": True, "caption": "코사인법칙을 쓰는 삼각형", "axes": False, "stages": STAGES,
    "points": [{"name": "A", "x": "0", "y": "0", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "B", "x": "8", "y": "0", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "C", "x": "5/2", "y": "5*sqrt(3)/2", "aux": False, "show_coordinates": False, "stage": 0}],
    "segments": [{"from": "A", "to": "B", "aux": False, "length": "8", "stage": 0},
                 {"from": "A", "to": "C", "aux": False, "length": "5", "stage": 0},
                 {"from": "B", "to": "C", "aux": False, "length": "7", "stage": 1}],
    "polygons": [], "circles": [], "curves": [], "regions": [],
    "marks": [{"kind": "angle", "vertex": "A", "from": "B", "to": "C", "value": "60", "stage": 0}],
    "on_curves": [],
    "aux": [{"recipe": "altitude", "args": ["C", "A", "B"], "name": "H", "stage": 2}],
}


def staged_solution() -> Solution:
    return Solution(
        title="코사인법칙", summary="", finalAnswer="7",
        steps=[Step(id="s1", heading="첫째 단계", body=r"코사인법칙으로 \(BC\)를 구한다.", latex="BC=7"),
               Step(id="s2", heading="수선을 내린다", body="수선의 발을 잡는다.", latex="CH")],
        checks=[], status="approved", verification="verified")


def staged_problem(documents: dict[str, list] | None = None):
    problem = golden_worksheet("standard", 1).problems[0]
    solution = staged_solution()
    document = assemble_document("standard", solution, {"concept": "코사인법칙을 쓴다."},
                                 _figures(problem, None, {}, "7", TRIANGLE_SCENE))
    problem = problem.model_copy(update={
        "solution": solution.model_copy(update={"document": document}), "needsFigure": False})
    return problem


def png(width: int = 120, height: int = 80) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (220, 200, 180)).save(buffer, format="PNG")
    return buffer.getvalue()


class StagedEmissionTests(unittest.TestCase):
    def test_a_staged_scene_becomes_one_figure_block_per_stage_with_its_step(self):
        problem = staged_problem()
        figures = _figures(problem, None, {}, "7", TRIANGLE_SCENE)
        self.assertEqual([figure.id for figure in figures],
                         ["figure-scene", "figure-scene-1", "figure-scene-2"])
        self.assertEqual([figure.stepRef for figure in figures], [None, "s1", "s2"])
        self.assertEqual([figure.diagram.frame for figure in figures], [0, 1, 2])
        self.assertTrue(all(len(figure.diagram.stages) == 3 for figure in figures))

    def test_a_single_scene_still_opens_the_solution(self):
        scene = {**TRIANGLE_SCENE, "stages": [], "aux": [], "marks": []}
        scene["segments"] = [scene["segments"][0]]
        figures = scene_figure_blocks(scene)
        self.assertEqual([(figure.id, figure.stepRef) for figure in figures], [("figure-scene", None)])

    def test_every_frame_puts_the_stage_right_after_its_step(self):
        figures = _figures(staged_problem(), None, {}, "7", TRIANGLE_SCENE)
        for frame in ("standard", "lesson", "mistakes"):
            document = assemble_document(frame, staged_solution(), {"concept": "개념"}, figures)
            ids = [block.id for block in document]
            self.assertEqual(ids.index("figure-scene-1"), ids.index("s1") + 1, frame)
            self.assertEqual(ids.index("figure-scene-2"), ids.index("s2") + 1, frame)
            self.assertLess(ids.index("figure-scene"), ids.index("s1"), frame)

    def test_a_figure_whose_step_was_folded_out_sits_where_the_step_was(self):
        solution = staged_solution().model_copy(update={"steps": [Step(id="s1", heading="하나", body="", latex=None)]})
        figure = _figures(staged_problem(), None, {}, "7", TRIANGLE_SCENE)[2]  # stepRef s2, now missing
        document = assemble_document("standard", solution, {}, [figure])
        ids = [block.id for block in document]
        self.assertEqual(ids.index("figure-scene-2"), ids.index("s1") + 1)
        self.assertLess(ids.index("figure-scene-2"), ids.index("answer"))


class StagedExportTests(unittest.TestCase):
    def test_a_stage_is_its_own_figure_with_its_caption(self):
        items = worksheet_items(_worksheet(staged_problem()), "student")
        figures = [item for item in items if isinstance(item, Figure)]
        self.assertEqual([figure.caption for figure in figures], ["", "변을 그린다", "수선의 발을 잡는다"])
        self.assertTrue(all(figure.solo for figure in figures))

    def test_pdf_and_docx_never_put_two_stages_in_one_row(self):
        a, b = Figure(png(), 20.0, 15.0, "하나", solo=True), Figure(png(), 20.0, 15.0, "둘", solo=True)
        grouped = [Figure(png(), 20.0, 15.0, "하나"), Figure(png(), 20.0, 15.0, "둘")]
        self.assertEqual(typst_source([a, b]).count("#problem-figures(("), 2)
        self.assertEqual(typst_source(grouped).count("#problem-figures(("), 1)
        self.assertEqual(document_xml([a, b]).count("<w:tbl>"), 2)
        self.assertEqual(document_xml(grouped).count("<w:tbl>"), 1)

    def test_hwpx_prints_each_stage_after_its_step(self):
        data = build_hwpx(_worksheet(staged_problem()), "student")
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            xml = package.read("Contents/section0.xml").decode()
            self.assertEqual(sum(1 for name in package.namelist() if name.startswith("BinData/")), 3)
        self.assertLess(xml.index("변을 그린다", xml.index("첫째")), xml.index("수선을 내린다"))
        self.assertGreater(xml.rindex("수선의 발을 잡는다"), xml.index("수선을 내린다"))

    def test_pdf_and_docx_draw_every_stage(self):
        worksheet = _worksheet(staged_problem())
        data = build_docx(worksheet, "student")
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            media = [name for name in package.namelist() if name.startswith("word/media/")]
        self.assertEqual(len(media), 3)
        self.assertTrue(build_hwpx(worksheet, "student").startswith(b"PK"))


def _worksheet(problem) -> Worksheet:
    return Worksheet(id="w1", title="단계 그림", revision=1, frame="standard", updatedAt="", problems=[problem])


if __name__ == "__main__":
    unittest.main()
