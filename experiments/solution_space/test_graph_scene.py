"""A graph of the problem's own functions is drawn without a model, and only when it holds like a model's scene."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import (
    ExtractedFacts,
    Fact,
    GeneratedPath,
    GeneratedStep,
    GenerationRequest,
    GenerationResult,
    SourceRef,
)
from graph_scene import graph_scene
from scene import check_scene, known_functions

# Problems written for these tests (no worksheet's own items).
AREA = "곡선 y=x^2-2x와 직선 y=x로 둘러싸인 부분의 넓이를 구하시오."
AXIS_AREA = "곡선 y=x^2-4와 x축으로 둘러싸인 부분의 넓이를 구하시오."
MEET = "두 곡선 y=x^3-3x와 y=x의 교점의 개수를 구하시오."
TANGENT = "함수 f(x)=x^3+ax의 그래프 위의 점 (1, f(1))에서의 접선이 y=2x-2일 때, a의 값을 구하시오."
LOG_AREA = "곡선 y=ln x와 x축 및 직선 x=e로 둘러싸인 부분의 넓이를 구하시오."


def checked(facts, steps, text):
    output = graph_scene(facts, steps, text)
    assert output is not None, text
    return check_scene(output, functions=known_functions(facts + steps), steps=steps + [text], given=text,
                       step_math=steps)


class GraphSceneTests(unittest.TestCase):
    def test_an_area_between_two_curves_is_shaded_between_their_exact_meeting_points(self):
        scene = checked(["y=x^2-2*x", "y=x"], ["x^2-2*x=x", "x=0, x=3"], AREA)
        self.assertEqual([c["expr"] for c in scene["curves"]], ["x^2 - 2*x", "x"])
        self.assertEqual([(p["x"], p["y"]) for p in scene["points"]], [("0", "0"), ("3", "3")])
        self.assertEqual(scene["regions"], [{"upper": "x", "lower": "x^2 - 2*x", "from": "0", "to": "3"}])
        self.assertEqual(scene["caption"], "둘러싸인 부분의 넓이")

    def test_an_area_with_the_x_axis_and_a_stated_line(self):
        scene = checked(["y=x^2-4"], ["x^2-4=0"], AXIS_AREA)
        self.assertEqual(scene["regions"], [{"upper": "0", "lower": "x^2 - 4", "from": "-2", "to": "2"}])
        scene = checked(["y=ln(x)", "x=e"], [], LOG_AREA)
        self.assertEqual(scene["regions"], [{"upper": "ln(x)", "lower": "0", "from": "1", "to": "e"}])
        self.assertEqual(scene["curves"][0]["label"], "y=ln(x)")

    def test_meeting_points_are_named_in_order_with_their_coordinates(self):
        scene = checked(["y=x^3-3*x", "y=x"], ["x^3-4*x=0"], MEET)
        self.assertEqual([(p["name"], p["x"], p["y"]) for p in scene["points"]],
                         [("A", "-2", "-2"), ("B", "0", "0"), ("C", "2", "2")])
        self.assertTrue(all(p["show_coordinates"] for p in scene["points"]))
        self.assertEqual(scene["regions"], [])

    def test_the_letters_the_solution_finds_are_filled_in_and_a_found_line_is_drawn(self):
        scene = checked(["f(x)=x^3+a*x", "y=2*x-2"], ["3+a=2", "a=-1"], TANGENT)
        self.assertEqual([c["expr"] for c in scene["curves"]], ["x^3 - x", "2*x - 2"])
        self.assertIn(("1", "0"), [(p["x"], p["y"]) for p in scene["points"]])

    def test_figures_conics_unknown_letters_and_missing_areas_are_left_to_the_model(self):
        self.assertIsNone(graph_scene(["y=x^2"], [], "삼각형 ABC에서 곡선 y=x^2 위의 점"))
        self.assertIsNone(graph_scene(["y=x^2"], [], "곡선 y=x^2의 그래프", has_image=True))
        self.assertIsNone(graph_scene(["x^2/9-y^2/16=1"], [], "쌍곡선 x^2/9-y^2/16=1의 그래프"))
        self.assertIsNone(graph_scene(["y=x^2+k*x"], [], "곡선 y=x^2+kx의 그래프"))
        self.assertIsNone(graph_scene(["y=x^2+1"], [], "곡선 y=x^2+1과 x축으로 둘러싸인 부분의 넓이"))
        self.assertIsNone(graph_scene([], ["x=2"], "곡선의 그래프"))
        self.assertIsNone(graph_scene(["y=x", "y=2*x", "y=3*x", "y=4*x"], [], "네 직선의 그래프"))


class NoModelCallTests(unittest.TestCase):
    """The illustrate stage draws the graph itself and spends no call on it."""

    def test_an_area_problem_is_drawn_without_an_illustrate_call(self):
        from pipeline import HarnessPipeline

        class Refusing:
            def invoke(self, spec):
                raise AssertionError(f"no model call expected, got {spec.stage}")

        source = SourceRef("text", 1, AREA, [0, len(AREA)])
        facts = ExtractedFacts("open", "area", [Fact("f1", "function", "y=x^2-2*x", "explicit_text", "y=x^2-2x", source),
                                                Fact("f2", "line", "y=x", "explicit_text", "y=x", source)])
        steps = [GeneratedStep("s1", "routine_calculation", "두 그래프의 교점", "x^2-2*x=x, x=0, x=3", [], []),
                 GeneratedStep("s2", "definite_integral", "넓이", "integral(x-(x^2-2*x), x, 0, 3)=9/2", [], [])]
        selected = GeneratedPath("p1", "정적분", ["definite_integral"], steps, "9/2")
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "in", Refusing(), output_dir=Path(temporary) / "out")
            self.addCleanup(pipeline.store.close)
            request = GenerationRequest("t1", "kr-middle-high1-v1", text=AREA, mode="replay", idempotency_key="k",
                                        direction={"frame": "standard"})
            result = GenerationResult("run", "failed", "t1", 1)
            runtime = {"calls": 0, "repair_used": False, "provider_results": []}
            scene = pipeline._illustrate(request, "run", runtime, selected, facts, AREA,
                                         [f"{s.claim} {s.math}" for s in steps], result)
        self.assertEqual(scene["regions"][0]["from"], "0")
        self.assertEqual((result.provenance["illustration"], result.provenance["illustration_source"]),
                         ("drawn", "graph"))
        self.assertEqual(runtime["calls"], 0)


if __name__ == "__main__":
    unittest.main()
