import json
import unittest

import build_review

SCENE = {
    "schemaVersion": "2", "kind": "scene", "caption": "삼각형 ABC와 높이 AH", "axes": False,
    "points": [{"name": "A", "x": "0", "y": "0"}, {"name": "B", "x": "6", "y": "0"}, {"name": "C", "x": "2", "y": "4"}],
    "segments": [{"a": "A", "b": "B"}, {"a": "B", "b": "C"}, {"a": "C", "b": "A"}],
    "aux": [{"recipe": "altitude", "args": ["C", "A", "B"], "name": ""}],
}
GRAPH = {
    "schemaVersion": "1", "kind": "function_graph",
    "functions": [{"expr": "x^2 - 2x", "var": "x", "start": "-1", "end": "3", "label": "y=x^2-2x"}],
    "points": [{"x": "1", "y": "-1", "label": "(1, -1)", "guides": True}],
}
BLOCKS = [
    {"kind": "concept", "body": "넓이는 밑변 곱하기 높이의 절반입니다."},
    {"kind": "figure", "diagram": SCENE},
    {"kind": "step", "heading": "높이를 구한다", "body": "점 H는 $\\overline{AB}$ 위에 있습니다."},
    {"kind": "figure", "diagram": GRAPH},
    {"kind": "answer", "latex": "12"},
]
SELECTION = [{"id": "pyth-E", "frame": "standard"}]


def escaped(svg: str) -> str:
    """How a drawing appears inside the page's JSON payload."""
    return json.dumps(svg[:60], ensure_ascii=False)[1:-1]


def row(blocks: list[dict]) -> dict:
    return {"id": "pyth-E", "frame": "standard", "state": "completed",
            "solution": {"title": "삼각형의 넓이", "verification": "verified", "document": blocks}}


class FigurePageTest(unittest.TestCase):
    def build(self, blocks: list[dict], cases: dict | None = None) -> tuple[list[dict], str]:
        entries = build_review.page_items([row(blocks)], SELECTION, cases)
        return entries, build_review.render_page("test", entries)

    def test_figures_are_drawn_and_kept_in_block_order(self) -> None:
        entries, page = self.build(BLOCKS)
        kinds = [block["kind"] for block in entries[0]["blocks"]]
        self.assertEqual(kinds, ["concept", "figure", "step", "figure", "answer"])
        scene, graph = entries[0]["blocks"][1], entries[0]["blocks"][3]
        self.assertTrue(scene["svg"].startswith("<svg"))
        self.assertTrue(graph["svg"].startswith("<svg"))
        self.assertNotIn("figureError", scene)
        # the scene is the aux-altitude one: the drawing carries the foot H and its perpendicular mark
        self.assertGreater(scene["svg"].count("<path"), 5)
        self.assertLess(page.index(escaped(scene["svg"])), page.index(escaped(graph["svg"])))
        data = json.loads(page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
        self.assertEqual([block["kind"] for block in data["items"][0]["blocks"]],
                         ["concept", "figure", "step", "figure", "answer"])
        self.assertIn('class="figure"', page)
        for block in data["items"][0]["blocks"]:
            self.assertNotIn("figureError", block)

    def test_a_drawing_that_cannot_be_made_leaves_a_visible_reason(self) -> None:
        blocks = [{"kind": "figure", "diagram": {"schemaVersion": "1", "kind": "source", "assetId": "page-1"}}]
        entries, page = self.build(blocks)
        block = entries[0]["blocks"][0]
        self.assertNotIn("svg", block)
        self.assertTrue(block["figureError"])
        self.assertIn("그림을 그리지 못함: ", page)
        self.assertIn(block["figureError"], page)

    def test_the_problem_statement_figure_is_drawn_when_the_case_carries_one(self) -> None:
        case = {"pyth-E": {"id": "pyth-E", "level": "M", "type": "삼각형", "text": "그림과 같이 ...",
                           "scene": SCENE}}
        entries, page = self.build(BLOCKS, cases=case)
        figure = entries[0]["problemFigure"]
        self.assertTrue(figure["svg"].startswith("<svg"))
        self.assertIn('class="figure problem-figure"', page)
        self.assertIn(escaped(figure["svg"]), page)
        # a case without a scene keeps the page as before
        plain, plain_page = self.build(BLOCKS)
        self.assertNotIn("problemFigure", plain[0])
        data = json.loads(plain_page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
        self.assertNotIn("problemFigure", data["items"][0])

    def test_a_statement_figure_that_cannot_be_drawn_says_so(self) -> None:
        broken = {**SCENE, "points": [{"name": "A", "x": "0", "y": "0"}]}
        case = {"pyth-E": {"id": "pyth-E", "level": "M", "type": "삼각형", "text": "그림과 같이 ...",
                           "scene": broken}}
        entries, page = self.build(BLOCKS, cases=case)
        self.assertIn("error", entries[0]["problemFigure"])
        self.assertIn("문제 그림을 그리지 못함: ", page)

    def test_a_case_without_a_result_keeps_its_statement_figure(self) -> None:
        case = {"pyth-E": {"id": "pyth-E", "level": "M", "type": "삼각형", "text": "그림과 같이 ...",
                           "scene": SCENE}}
        entries = build_review.page_items([], SELECTION, case)
        self.assertFalse(entries[0]["blocks"])
        self.assertTrue(entries[0]["problemFigure"]["svg"].startswith("<svg"))

    def test_each_figure_block_is_drawn_as_its_own_stage_of_the_scene(self) -> None:
        staged = {
            **SCENE, "stages": [{"stepId": "", "caption": "주어진 삼각형"},
                                {"stepId": "s1", "caption": "높이를 그린다"}],
            "points": [{**point, "stage": 0} for point in SCENE["points"]],
            "segments": [{**segment, "stage": 0} for segment in SCENE["segments"]],
            "aux": [],
        }
        first = {**staged, "frame": 0}
        second = {**staged, "frame": 1, "aux": [{**SCENE["aux"][0], "stage": 1}]}
        entries, page = self.build([{"kind": "figure", "diagram": first},
                                    {"kind": "step", "heading": "높이", "body": ""},
                                    {"kind": "figure", "diagram": second}])
        zero, one = entries[0]["blocks"][0], entries[0]["blocks"][2]
        self.assertEqual(zero["frame"], 0)
        self.assertEqual(one["frame"], 1)
        self.assertNotEqual(zero["svg"], one["svg"], "a later frame must not redraw the given figure")
        self.assertEqual(zero["caption"], "")  # the given figure keeps its caption inside the image
        self.assertEqual(one["caption"], "높이를 그린다")
        self.assertIn("그림${caption}", page)  # the page prints the stage caption with the figure label
        data = json.loads(page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
        blocks = data["items"][0]["blocks"]
        self.assertEqual([block.get("frame") for block in blocks], [0, None, 1])
        self.assertEqual([block.get("caption") for block in blocks], ["", None, "높이를 그린다"])

    def test_a_broken_scene_is_reported_instead_of_dropped(self) -> None:
        broken = {**SCENE, "aux": [{"recipe": "altitude", "args": ["C", "A", "Z"], "name": ""}]}
        entries, page = self.build([{"kind": "concept", "body": "도입"}, {"kind": "figure", "diagram": broken}])
        block = entries[0]["blocks"][1]
        self.assertIn("figureError", block)
        self.assertIn("그림을 그리지 못함: ", page)


if __name__ == "__main__":
    unittest.main()
