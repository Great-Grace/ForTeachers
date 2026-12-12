"""Explanation scenes are checked against their own coordinates before anything is drawn."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import ContractError, decode_wire, scene_to_wire
from scene import ILLUSTRATE_TASK, SCENE_SCHEMA, check_scene, known_functions, stage_cap


def scene(**parts):
    base = {"draw": True, "caption": "보조선을 그은 직각삼각형", "axes": False, "points": [], "segments": [], "polygons": [],
            "circles": [], "curves": [], "regions": [], "marks": [], "on_curves": []}
    return {**base, **parts}


def point(name, x, y, show=False):
    return {"name": name, "x": x, "y": y, "aux": False, "show_coordinates": show}


TRIANGLE = [point("C", "0", "0"), point("B", "5", "0"), point("A", "0", "12")]


def circle_with_an_unnamed_radius() -> dict:
    """A diameter with an auxiliary radius its explanation may or may not name."""
    return scene(points=[point("O", "0", "0"), point("A", "-2", "0"), point("B", "2", "0"),
                         {**point("P", "0", "2"), "aux": True}],
                 circles=[{"center": "O", "radius": "2", "aux": False}],
                 segments=[{"from": "A", "to": "B", "aux": False, "length": "4"},
                           {"from": "O", "to": "P", "aux": True, "length": "2"}])


class TextFigureLinkageTests(unittest.TestCase):
    """A drawing the explanation adds may only hold what a step names, so the figure reads with the steps."""

    def reasons(self, output, steps, **kwargs) -> list[str]:
        with self.assertRaises(ContractError) as caught:
            check_scene(output, steps=steps, **kwargs)
        return caught.exception.details

    def test_an_auxiliary_point_and_line_the_steps_never_name_are_sent_back(self):
        reasons = " | ".join(self.reasons(circle_with_an_unnamed_radius(), ["지름 AB의 길이는 4이다."]))
        self.assertIn("point P", reasons)
        self.assertIn("segment OP", reasons)

    def test_the_same_scene_holds_when_a_step_names_them(self):
        output = circle_with_an_unnamed_radius()
        self.assertIs(check_scene(output, steps=["반지름 OP의 길이는 2이다."]), output)

    def test_a_point_an_auxiliary_construction_adds_must_be_named(self):
        output = scene(points=TRIANGLE, aux=[{"recipe": "altitude", "args": ["A", "B", "C"], "name": ""}])
        self.assertIn("point H", " | ".join(self.reasons(output, ["삼각형 ABC의 넓이를 구한다."])))
        self.assertIsNotNone(check_scene(output, steps=["꼭짓점 A에서 BC에 내린 수선의 발 H를 잡는다."]))

    def test_an_auxiliary_circle_must_be_named_by_its_centre(self):
        output = scene(points=[point("O", "0", "0"), point("A", "3", "0")],
                       circles=[{"center": "O", "radius": "2", "aux": True}])
        self.assertIn("circle centred at O", " | ".join(self.reasons(output, ["두 점 사이의 거리는 3이다."])))
        self.assertIsNotNone(check_scene(output, steps=["중심 O가 원점이고 점 A를 지나는 원을 그린다."]))

    def test_an_auxiliary_line_between_the_problems_own_points_needs_no_step(self):
        output = scene(points=[point("O", "0", "0"), point("A", "-2", "0"), point("B", "2", "0")],
                       circles=[{"center": "O", "radius": "2", "aux": False}],
                       segments=[{"from": "A", "to": "B", "aux": True, "length": ""}])
        problem = "지름의 양 끝을 A, B라 하고 중심을 O라 할 때 부피를 구하시오."
        self.assertIn("segment AB", " | ".join(self.reasons(output, ["부피를 구한다."])))
        self.assertIsNotNone(check_scene(output, steps=["부피를 구한다."], given=problem))

    def test_a_given_point_the_steps_do_not_name_is_not_a_linkage_failure(self):
        output = scene(points=TRIANGLE)  # no auxiliary element: the problem states the triangle
        self.assertIsNotNone(check_scene(output, steps=["삼각형의 넓이를 구한다."]))

    def test_names_are_read_from_math_runs_so_a_segment_names_both_ends(self):
        output = circle_with_an_unnamed_radius()
        self.assertIsNotNone(check_scene(output, steps=["$\\overline{A B}$와 $\\overline{O P}$의 길이를 구한다."]))


class AuditRegressionTests(unittest.TestCase):
    """The 2026-10-31 re-measure lost constructions and whole figures when the linkage rule asked only for names.
    Each scene here is the public-style shape of an audited case, with the steps' own numbers."""

    def reasons(self, output, steps, **kwargs) -> list[str]:
        with self.assertRaises(ContractError) as caught:
            check_scene(output, steps=steps, **kwargs)
        return caught.exception.details

    def test_right_triangle_legs_are_tied_by_their_lengths_and_their_relation(self):
        output = scene(points=[point("A", "-2", "3"), point("B", "4", "-5"), {**point("C", "4", "3"), "aux": True}],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": "10"},
                                 {"from": "A", "to": "C", "aux": True, "length": "6"},
                                 {"from": "C", "to": "B", "aux": True, "length": "8"}],
                       marks=[{"kind": "right_angle", "vertex": "C", "from": "A", "to": "B", "value": ""}])
        steps = ["가로와 세로의 차를 구해 직각삼각형의 두 변을 잡는다. x좌표 차 4와 -2, y좌표 차 -5와 3",
                 "6^{2} + \\left(-8\\right)^{2} = 100"]
        self.assertIs(check_scene(output, steps=steps), output)

    def test_a_chord_construction_is_tied_by_the_radii_and_the_midpoints(self):
        output = scene(
            points=[point("O", "0", "0"), point("A", "-12", "5"), point("B", "12", "5"), point("C", "-5", "12"),
                    point("D", "5", "12"), {**point("M", "0", "5"), "aux": True},
                    {**point("N", "0", "12"), "aux": True}],
            segments=[{"from": "A", "to": "B", "aux": False, "length": "24"},
                      {"from": "C", "to": "D", "aux": False, "length": "10"},
                      {"from": "O", "to": "N", "aux": True, "length": "12"},
                      {"from": "O", "to": "M", "aux": True, "length": "5"},
                      {"from": "O", "to": "A", "aux": True, "length": "13"},
                      {"from": "O", "to": "C", "aux": True, "length": "13"},
                      {"from": "M", "to": "N", "aux": True, "length": "7"}],
            circles=[{"center": "O", "radius": "13", "aux": False}],
            marks=[{"kind": "right_angle", "vertex": "M", "from": "O", "to": "B", "value": ""},
                   {"kind": "right_angle", "vertex": "N", "from": "O", "to": "D", "value": ""}])
        steps = ["두 현의 절반을 구한다.", "\\frac{24}{2} = 12", "13^{2} - 12^{2} = 5^{2}", "12 - 5 = 7"]
        self.assertIs(check_scene(output, steps=steps), output)

    def test_a_height_at_an_intersection_is_tied_without_the_foot_name(self):
        output = scene(points=[point("A", "-1/2", "0"), point("B", "7", "0"), point("C", "2", "5"),
                              {**point("H", "2", "0"), "aux": True}],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": "15/2"},
                                 {"from": "A", "to": "C", "aux": False, "length": ""},
                                 {"from": "B", "to": "C", "aux": False, "length": ""},
                                 {"from": "C", "to": "H", "aux": True, "length": "5"}],
                       polygons=[{"vertices": ["A", "B", "C"], "shade": True}],
                       marks=[{"kind": "right_angle", "vertex": "H", "from": "B", "to": "C", "value": ""}])
        steps = ["교점의 $y$좌표, 즉 높이를 구한다. 교점에서 $x$축까지의 거리가 높이가 된다.",
                 "2 \\cdot 2 + 1 = 5", "\\frac{1}{2} \\cdot \\frac{15}{2} \\cdot 5 = \\frac{75}{4}"]
        self.assertIs(check_scene(output, steps=steps), output)

    def test_a_cone_radius_and_height_are_tied_by_their_values(self):
        output = scene(points=[point("O", "0", "0"), point("B", "6", "0"), point("C", "-6", "0"),
                              point("A", "0", "2")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": ""},
                                 {"from": "A", "to": "C", "aux": False, "length": ""},
                                 {"from": "C", "to": "B", "aux": False, "length": ""},
                                 {"from": "O", "to": "B", "aux": True, "length": "6"},
                                 {"from": "O", "to": "A", "aux": True, "length": "2"}],
                       marks=[{"kind": "right_angle", "vertex": "O", "from": "B", "to": "A", "value": ""}])
        steps = ["밑면은 반지름이 6인 원이므로 반지름 6을 제곱한다.", "\\pi \\cdot 6^{2} = 36 \\pi",
                 "밑넓이 $36 \\pi$와 높이 2를 곱한다.", "\\frac{1}{3} \\cdot 36 \\pi \\cdot 2 = 24 \\pi"]
        self.assertIs(check_scene(output, steps=steps), output)

    def test_a_sphere_diameter_and_radius_are_tied_by_their_values(self):
        output = scene(points=[point("O", "0", "0"), point("A", "-2", "0"), point("B", "2", "0")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": "4"},
                                 {"from": "O", "to": "B", "aux": True, "length": "2"}],
                       circles=[{"center": "O", "radius": "2", "aux": False}])
        steps = ["지름 4를 2로 나누어 반지름을 구한다.", "\\frac{4}{2} = 2",
                 "V = \\frac{4}{3} \\pi \\cdot 2^{3}"]
        self.assertIs(check_scene(output, steps=steps), output)

    def test_a_similarity_figure_with_no_named_points_is_not_dropped(self):
        output = scene(points=[point("A", "0", "0"), point("B", "6", "0"), point("C", "0", "8"),
                              point("D", "9", "0"), point("E", "19", "0"), point("F", "9", "40/3")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": "6"},
                                 {"from": "B", "to": "C", "aux": False, "length": ""},
                                 {"from": "C", "to": "A", "aux": False, "length": ""},
                                 {"from": "D", "to": "E", "aux": False, "length": "10"},
                                 {"from": "E", "to": "F", "aux": False, "length": ""},
                                 {"from": "F", "to": "D", "aux": False, "length": ""}],
                       polygons=[{"vertices": ["A", "B", "C"], "shade": False},
                                 {"vertices": ["D", "E", "F"], "shade": False}],
                       marks=[{"kind": "right_angle", "vertex": "A", "from": "B", "to": "C", "value": ""},
                              {"kind": "right_angle", "vertex": "D", "from": "E", "to": "F", "value": ""}])
        self.assertIs(check_scene(output, steps=["작은 삼각형의 변 6과 큰 삼각형의 대응변 $x$의 비는 3:5이다."]), output)

    def test_one_untied_auxiliary_segment_is_dropped_and_the_figure_stays(self):
        output = scene(points=[point("M", "0", "0"), point("O", "0", "2"), point("C", "-4", "0"), point("D", "4", "0"),
                              point("A", "-2", "0"), point("B", "2", "0")],
                       segments=[{"from": "C", "to": "D", "aux": False, "length": ""},
                                 {"from": "A", "to": "C", "aux": False, "length": ""},
                                 {"from": "A", "to": "D", "aux": False, "length": ""},
                                 {"from": "A", "to": "B", "aux": False, "length": ""},
                                 {"from": "B", "to": "C", "aux": False, "length": ""},
                                 {"from": "B", "to": "D", "aux": False, "length": ""},
                                 {"from": "O", "to": "M", "aux": True, "length": ""}])
        steps = ["4^{2} + 2^{2} = 20", "20 - 2^{2} = 16"]
        self.assertIn("segment OM", " | ".join(self.reasons(output, steps)))
        cleaned = check_scene(output, steps=steps, drop_untied=True)
        self.assertNotIn(("O", "M"), {(s["from"], s["to"]) for s in cleaned["segments"]})
        self.assertIn({"name": "M"}, [{"name": p["name"]} for p in cleaned["points"]])
        self.assertTrue(any("dropped segment OM" in note for note in cleaned["dropped"]))

    def test_an_untied_auxiliary_point_is_dropped_and_the_rest_is_kept(self):
        output = scene(points=[point("O", "0", "0"), point("A", "2", "0"), point("B", "-1", "1"), point("P", "3", "0"),
                              point("Q", "4", "0"), {**point("C", "0", "1"), "aux": True}],
                       segments=[{"from": "O", "to": "A", "aux": False, "length": ""},
                                 {"from": "O", "to": "B", "aux": False, "length": ""},
                                 {"from": "O", "to": "P", "aux": False, "length": ""},
                                 {"from": "P", "to": "Q", "aux": False, "length": ""},
                                 {"from": "O", "to": "C", "aux": True, "length": ""},
                                 {"from": "A", "to": "P", "aux": True, "length": ""},
                                 {"from": "B", "to": "P", "aux": True, "length": ""}])
        steps = ["$\\overrightarrow{OA}$와 $\\overrightarrow{OP}$의 내적을 구한다.",
                 "$\\overrightarrow{PQ}$의 방향 조건을 세운다."]
        cleaned = check_scene(output, steps=steps, drop_untied=True)
        self.assertNotIn("C", {p["name"] for p in cleaned["points"]})
        self.assertTrue(any("dropped point C" in note for note in cleaned["dropped"]))
        self.assertIn("P", {p["name"] for p in cleaned["points"]})

    def test_a_projection_figure_is_sent_back_for_using_primed_names(self):
        output = scene(points=[point("O", "0", "0"), point("A", "2", "0"), point("B", "0", "4"),
                              {**point("P'", "0", "1"), "aux": True}, {**point("R'", "0", "3"), "aux": True},
                              {**point("Q'", "4/3", "4/3"), "aux": True}],
                       segments=[{"from": "O", "to": "A", "aux": False, "length": ""},
                                 {"from": "O", "to": "B", "aux": False, "length": ""},
                                 {"from": "P'", "to": "R'", "aux": False, "length": ""},
                                 {"from": "P'", "to": "Q'", "aux": False, "length": ""},
                                 {"from": "R'", "to": "Q'", "aux": False, "length": ""}],
                       polygons=[{"vertices": ["P'", "Q'", "R'"], "shade": False}])
        steps = ["P와 R의 정사영은 모두 $y$축 위에 있다.", "Q의 정사영의 $x$좌표를 구한다.",
                 "P'와 R'는 $x$좌표가 0이다."]
        reasons = " | ".join(self.reasons(output, steps))
        self.assertIn("point P': the steps name P", reasons)
        cleaned = check_scene(output, steps=steps, drop_untied=True)
        self.assertEqual({"P", "Q", "R"} & {p["name"] for p in cleaned["points"]}, {"P", "Q", "R"})
        self.assertNotIn("P'", {p["name"] for p in cleaned["points"]})

    def test_the_other_prime_direction_is_sent_back(self):
        output = scene(points=[point("O", "0", "0"), point("P", "1", "0")])
        reasons = " | ".join(self.reasons(output, ["P'의 좌표는 $(1, 0)$이다."]))
        self.assertIn("point P: the steps name P'", reasons)

    def test_the_asked_intercept_stays_while_unnamed_tangent_points_are_dropped(self):
        output = scene(points=[point("C", "0", "1"), point("P", "3/5", "9/5"), point("Q", "-3/5", "1/5"),
                              point("A", "3", "0"), point("B", "0", "9/4"), point("D", "-3", "2"),
                              point("E", "1", "-1")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": ""},
                                 {"from": "D", "to": "E", "aux": False, "length": ""},
                                 {"from": "C", "to": "P", "aux": False, "length": ""},
                                 {"from": "C", "to": "Q", "aux": False, "length": ""}],
                       circles=[{"center": "C", "radius": "1", "aux": False}], axes=True)
        cleaned = check_scene(output, steps=["접선의 $x$절편을 구한다."],
                              given="법선벡터가 (3, 4)인 직선이 원과 접할 때 이 직선의 $x$절편은?",
                              drop_untied=True)
        kept = {p["name"] for p in cleaned["points"]}
        self.assertIn("A", kept)
        self.assertNotIn("B", kept)
        self.assertNotIn("E", kept)
        self.assertTrue(any("dropped point B" in note for note in cleaned["dropped"]))

    def test_an_altitude_requested_by_a_height_step_needs_no_name(self):
        output = scene(points=TRIANGLE, aux=[{"recipe": "altitude", "args": ["A", "B", "C"], "name": ""}])
        self.assertIsNotNone(check_scene(output, steps=["삼각형 ABC의 높이를 구한다."]))


class SceneCheckTests(unittest.TestCase):
    def reasons(self, output, **kwargs) -> list[str]:
        with self.assertRaises(ContractError) as caught:
            check_scene(output, **kwargs)
        return caught.exception.details

    def test_a_triangle_with_its_lengths_and_right_angle_holds(self):
        output = scene(points=TRIANGLE, segments=[
            {"from": "A", "to": "B", "aux": False, "length": "13"},
            {"from": "B", "to": "C", "aux": False, "length": "5"},
            {"from": "C", "to": "A", "aux": True, "length": ""}],
            polygons=[{"vertices": ["A", "B", "C"], "shade": False}],
            marks=[{"kind": "right_angle", "vertex": "C", "from": "A", "to": "B", "value": ""}])
        self.assertIs(check_scene(output, facts=["$\\overline{AB}=13$"]), output)

    def test_printed_values_that_the_points_do_not_make_are_sent_back(self):
        output = scene(points=TRIANGLE, segments=[{"from": "A", "to": "B", "aux": False, "length": "12"}],
                       marks=[{"kind": "right_angle", "vertex": "B", "from": "A", "to": "C", "value": ""},
                              {"kind": "angle", "vertex": "C", "from": "A", "to": "B", "value": "60"}])
        reasons = " | ".join(self.reasons(output))
        self.assertIn("printed length 12", reasons)
        self.assertIn("right angle ABC", reasons)
        self.assertIn("angle ACB: printed 60", reasons)

    def test_confirmed_figure_lengths_must_hold(self):
        output = scene(points=TRIANGLE)
        self.assertIn("AB=14", " ".join(self.reasons(output, facts=["$\\overline{AB}=14$"])))
        self.assertIsNotNone(check_scene(output, facts=["$\\overline{\\mathrm{A}\\mathrm{B}}=13$"]))

    def test_curves_points_on_them_and_printed_coordinates(self):
        functions = known_functions(["f(x)=x^3-3*x+1", "y=x+1"])
        good = scene(axes=True, points=[point("A", "2", "3", show=True), point("C", "0", "1")],
                     curves=[{"expr": "x^3-3*x+1", "from": "-2", "to": "2.5", "label": "y=f(x)", "aux": False},
                             {"expr": "x+1", "from": "-2", "to": "3", "label": "y=x+1", "aux": False}],
                     regions=[{"upper": "x+1", "lower": "x^3-3*x+1", "from": "0", "to": "2"}],
                     on_curves=[{"point": "A", "curve": 0}, {"point": "A", "curve": 1}, {"point": "C", "curve": 0}])
        self.assertIsNotNone(check_scene(good, functions=functions))
        bad = scene(axes=True, points=[point("A", "2", "4", show=True), point("B", "1", "1", show=True)],
                    curves=[{"expr": "x^2", "from": "-2", "to": "2", "label": "", "aux": False}],
                    regions=[{"upper": "x^3-3*x+1", "lower": "x+1", "from": "0", "to": "2"}],
                    on_curves=[{"point": "A", "curve": 0}])
        reasons = " | ".join(self.reasons(bad, functions=functions))
        self.assertIn("y=x^2 is not a function", reasons)
        self.assertIn("point B: coordinates are printed only", reasons)
        self.assertIn("upper must be above lower", reasons)

    def test_a_function_put_together_from_what_the_solution_states_is_stated(self):
        import sympy as sp
        x = sp.Symbol("x")

        def stated(texts, expr):
            return any(sp.simplify(known - expr) == 0 for known in known_functions(texts))

        letters = ["f(x)=x^3+a*x^2+b*x", "a=-3, b=0"]
        self.assertTrue(stated(letters, x**3 - 3 * x**2))  # the letters the solution found
        self.assertFalse(stated(letters, x**3 + 3 * x**2))
        self.assertTrue(stated(["f(x)=x^2-4*x", "g(x)=f(x)+k", "k=3"], x**2 - 4 * x + 3))  # written with another
        self.assertTrue(stated(["f(x)=x^2-4*x", "k=3"], sp.Integer(3)))  # the horizontal line y=k
        self.assertFalse(stated(["f(x)=x^2-4*x", "k=3"], sp.Integer(5)))
        self.assertFalse(stated(["f(x)=x^2+a*x", "a=1", "a=-2"], x**2 + x))  # a case split fills nothing in
        self.assertFalse(stated(["f(x)=x^2+a*x", "x=2"], sp.Integer(2)))  # a value of x is not a line y=2

    def test_no_drawing_and_bad_captions(self):
        self.assertIsNone(check_scene({"draw": False}))
        cleaned = check_scene(scene(points=TRIANGLE, caption="AB=13인 삼각형"))
        self.assertEqual(cleaned["caption"], "")
        self.assertTrue(any("invalid caption" in note for note in cleaned["auto_fixed"]))

    def test_auxiliary_constructions_the_renderer_can_apply_hold(self):
        output = scene(points=TRIANGLE, aux=[{"recipe": "altitude", "args": ["A", "B", "C"], "name": ""},
                                             {"recipe": "centroid", "args": ["A", "B", "C"], "name": "G"}])
        self.assertIsNotNone(check_scene(output))
        from server.diagrams import render
        from server.scene_drawing import scene_from_stage
        self.assertIn(b"<svg", render(scene_from_stage(check_scene(output)), "svg")[:200])

    def test_an_auxiliary_name_that_the_scene_already_uses_is_sent_back(self):
        output = scene(points=TRIANGLE, aux=[{"recipe": "altitude", "args": ["A", "B", "C"], "name": "B"}])
        reasons = " | ".join(self.reasons(output))
        self.assertIn("altitude: the added point 'B' already exists in the scene", reasons)

    def test_a_default_auxiliary_name_that_is_taken_is_sent_back(self):
        output = scene(points=[*TRIANGLE, point("H", "1", "1")],
                       aux=[{"recipe": "altitude", "args": ["A", "B", "C"], "name": ""}])
        reasons = " | ".join(self.reasons(output))
        self.assertIn("altitude: the added point 'H' already exists in the scene", reasons)

    def test_two_auxiliary_constructions_cannot_add_the_same_point(self):
        output = scene(points=TRIANGLE, aux=[
            {"recipe": "altitude", "args": ["A", "B", "C"], "name": ""},
            {"recipe": "median", "args": ["B", "C", "A"], "name": "H"}])
        reasons = " | ".join(self.reasons(output))
        self.assertIn("median: the added point 'H' is already added by another auxiliary construction", reasons)

    def test_auxiliary_constructions_on_degenerate_inputs_are_sent_back(self):
        collinear = [point("A", "0", "0"), point("B", "1", "0"), point("C", "2", "0")]
        cases = [
            ("altitude", scene(points=TRIANGLE, aux=[{"recipe": "altitude", "args": ["A", "B", "B"],
                                                       "name": ""}]),
             "altitude: the base through 'B' and 'B' has zero length"),
            ("median", scene(points=TRIANGLE, aux=[{"recipe": "median", "args": ["A", "B", "B"], "name": ""}]),
             "median: the base through 'B' and 'B' has zero length"),
            ("incircle", scene(points=collinear, aux=[{"recipe": "incircle", "args": ["A", "B", "C"],
                                                       "name": ""}]),
             "incircle: the points 'A', 'B' and 'C' are collinear"),
            ("centroid", scene(points=collinear, aux=[{"recipe": "centroid", "args": ["A", "B", "C"],
                                                       "name": ""}]),
             "centroid: the points 'A', 'B' and 'C' are collinear"),
            ("external_tangents inside", scene(
                points=[point("O", "0", "0"), point("P", "1", "0")],
                circles=[{"center": "O", "radius": "2", "aux": False}],
                aux=[{"recipe": "external_tangents", "args": ["P", "O"], "name": ""}]),
             "external_tangents: 'P' is inside or on the circle centred at 'O'"),
            ("external_tangents at the centre", scene(
                points=[point("O", "0", "0"), point("P", "0", "0")],
                circles=[{"center": "O", "radius": "2", "aux": False}],
                aux=[{"recipe": "external_tangents", "args": ["P", "O"], "name": ""}]),
             "external_tangents: 'P' is inside or on the circle centred at 'O'"),
        ]
        for label, output, reason in cases:
            with self.subTest(case=label):
                self.assertIn(reason, " | ".join(self.reasons(output)))

    def test_unknown_recipes_bad_args_and_unknown_points_are_sent_back(self):
        output = scene(points=TRIANGLE, aux=[{"recipe": "bisector", "args": ["A", "B", "C"], "name": ""},
                                             {"recipe": "altitude", "args": ["A", "B"], "name": ""},
                                             {"recipe": "median", "args": ["A", "B", "Q"], "name": ""},
                                             {"recipe": "external_tangents", "args": ["A", "B"], "name": ""}])
        reasons = " | ".join(self.reasons(output))
        self.assertIn("aux recipe 'bisector': use one of altitude, median, incircle, centroid, external_tangents", reasons)
        self.assertIn("altitude: args names exactly 3 points", reasons)
        self.assertIn("median: unknown point 'Q'", reasons)
        self.assertIn("external_tangents: no circle centred at 'B'", reasons)
        self.assertIn("aux: a list", " | ".join(self.reasons(scene(points=TRIANGLE, aux="altitude"))))


TRIG_STEPS = ["코사인법칙으로 BC의 길이를 구한다.", "C에서 AB에 내린 수선의 발 H를 잡는다."]
TRIG_GIVEN = "삼각형 ABC에서 AB=8, AC=5, 각 A=60도일 때 BC의 길이를 구하시오."


def triangle_stages():
    """A triangle that grows: the given figure, the computed side BC, then the altitude foot (original figure)."""
    return scene(
        caption="코사인법칙을 쓰는 삼각형",
        stages=[{"stepId": "", "caption": "주어진 삼각형"},
                {"stepId": "s1", "caption": "변을 그린다"},
                {"stepId": "s2", "caption": "수선의 발을 잡는다"}],
        points=[{**point("A", "0", "0"), "stage": 0}, {**point("B", "8", "0"), "stage": 0},
                {**point("C", "5/2", "5*sqrt(3)/2"), "stage": 0}],
        segments=[{"from": "A", "to": "B", "aux": False, "length": "8", "stage": 0},
                  {"from": "A", "to": "C", "aux": False, "length": "5", "stage": 0},
                  {"from": "B", "to": "C", "aux": False, "length": "7", "stage": 1}],
        marks=[{"kind": "angle", "vertex": "A", "from": "B", "to": "C", "value": "60", "stage": 0}],
        aux=[{"recipe": "altitude", "args": ["C", "A", "B"], "name": "H", "stage": 2}])


class StagedSceneTests(unittest.TestCase):
    """A figure that evolves: each stage adds the construction of its step, and each addition is tied to that step."""

    def reasons(self, output, **kwargs) -> list[str]:
        with self.assertRaises(ContractError) as caught:
            check_scene(output, **kwargs)
        return caught.exception.details

    def test_a_staged_triangle_holds_and_each_stage_is_tied_to_its_step(self):
        output = triangle_stages()
        # the first step's math writes BC=7, so the length printed on its stage is one the explanation uses
        self.assertIs(check_scene(output, steps=TRIG_STEPS, given=TRIG_GIVEN, step_ids=["s1", "s2"],
                                  step_math=["BC=7", ""]), output)

    def test_a_version_2_scene_without_stages_is_one_stage(self):
        output = scene(points=TRIANGLE, segments=[{"from": "A", "to": "B", "aux": False, "length": "13"}],
                       polygons=[{"vertices": ["A", "B", "C"], "shade": False}])
        self.assertIs(check_scene(output, steps=["AB의 길이는 13이다."]), output)

    def test_a_stage_field_without_stages_is_sent_back(self):
        output = scene(points=[{**point("A", "0", "0"), "stage": 1}])
        self.assertIn("declares no stages", " | ".join(self.reasons(output)))

    def test_stage_0_names_the_problem_figure_and_later_stages_name_their_step(self):
        bad = {**triangle_stages(), "stages": [{"stepId": "s1", "caption": "주어진 삼각형"},
                                               {"stepId": "", "caption": "변을 그린다"},
                                               {"stepId": "s2", "caption": "수선의 발"}]}
        reasons = " | ".join(self.reasons(bad, steps=TRIG_STEPS, given=TRIG_GIVEN, step_ids=["s1", "s2"]))
        self.assertIn("stage 0 is the figure as the problem gives it", reasons)
        self.assertIn("stage 1: stepId names the step", reasons)

    def test_a_stage_naming_a_step_the_solution_does_not_have_is_sent_back(self):
        bad = triangle_stages()
        bad["stages"][1] = {"stepId": "s9", "caption": "변을 그린다"}
        reasons = " | ".join(self.reasons(bad, steps=TRIG_STEPS, given=TRIG_GIVEN, step_ids=["s1", "s2"]))
        self.assertIn("step 's9' is not a step of this solution", reasons)

    def test_stages_must_follow_the_step_order_and_add_something(self):
        out_of_order = triangle_stages()
        out_of_order["stages"][1] = {"stepId": "s2", "caption": "수선"}
        out_of_order["stages"][2] = {"stepId": "s1", "caption": "변"}
        reasons = " | ".join(self.reasons(out_of_order, steps=TRIG_STEPS, given=TRIG_GIVEN,
                                          step_ids=["s1", "s2"]))
        self.assertIn("later stage must show a later step", reasons)
        from scene import _auto_fix
        empty = triangle_stages()
        empty["aux"][0]["stage"] = 1  # stage 2 now adds nothing
        fixed, notes = _auto_fix(empty, 5)
        self.assertEqual(len(fixed["stages"]), 2)
        self.assertTrue(any("merged stage 2 into stage 1" in note for note in notes))

    def test_an_element_may_use_only_points_that_exist_by_its_stage(self):
        output = triangle_stages()  # stages 0..2; a fourth stage would be folded into the third
        output["points"].append({**point("D", "6", "1"), "stage": 2})
        output["segments"].append({"from": "A", "to": "D", "aux": False, "length": "", "stage": 1})
        reasons = " | ".join(self.reasons(output, steps=[TRIG_STEPS[0], "점 D를 잡는다."], given=TRIG_GIVEN,
                                          step_ids=["s1", "s2"]))
        self.assertIn("segment AD (stage 1) uses point D that appears at stage 2", reasons)

    def test_an_addition_tied_only_to_a_later_step_is_sent_back(self):
        output = scene(
            stages=[{"stepId": "", "caption": "주어진 삼각형"},
                    {"stepId": "s1", "caption": "점을 잡는다"},
                    {"stepId": "s2", "caption": "변을 그린다"}],
            points=[{**point("A", "0", "0"), "stage": 0}, {**point("B", "4", "0"), "stage": 0},
                    {**point("C", "0", "3"), "stage": 0}, {**point("P", "2", "1"), "stage": 1, "aux": True}],
            segments=[{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 2},
                      {"from": "A", "to": "C", "aux": False, "length": "3", "stage": 2}])
        reasons = " | ".join(self.reasons(output, steps=["삼각형의 넓이를 구한다.", "점 P에서 AB로 선을 긋는다."],
                                          given="삼각형 ABC", step_ids=["s1", "s2"]))
        self.assertIn("point P", reasons)

    def test_a_repair_drops_only_the_untied_stage_and_renumbers_the_rest(self):
        output = scene(
            stages=[{"stepId": "", "caption": "주어진 삼각형"},
                    {"stepId": "s1", "caption": "점을 잡는다"},
                    {"stepId": "s2", "caption": "변을 그린다"}],
            points=[{**point("A", "0", "0"), "stage": 0}, {**point("B", "4", "0"), "stage": 0},
                    {**point("C", "0", "3"), "stage": 0}, {**point("P", "2", "1"), "stage": 1, "aux": True}],
            segments=[{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 2},
                      {"from": "A", "to": "C", "aux": False, "length": "3", "stage": 2}])
        cleaned = check_scene(output, steps=["삼각형의 넓이를 구한다.", "AB와 AC를 그린다."], given="삼각형 ABC",
                              step_ids=["s1", "s2"], drop_untied=True)
        self.assertNotIn("P", [p["name"] for p in cleaned["points"]])
        self.assertEqual([stage["stepId"] for stage in cleaned["stages"]], ["", "s2"])
        self.assertEqual({s["stage"] for s in cleaned["segments"] if s["aux"] is False}, {1})
        self.assertTrue(any("dropped point P" in note for note in cleaned["dropped"]))

    def test_at_most_five_stages(self):
        output = triangle_stages()
        output["stages"] = [{"stepId": "", "caption": "그림"}] + [{"stepId": f"s{k}", "caption": "단계"}
                                                                 for k in range(1, 6)]
        from scene import _auto_fix
        fixed, _notes = _auto_fix(output, 5)
        self.assertLessEqual(len(fixed["stages"]), 5)
        self.assertTrue(all(len(stage.get("caption", "")) <= 40 for stage in fixed["stages"]))

    def test_more_curves_than_the_drawing_holds_is_a_rejected_scene(self):
        """Four curves once raised the stored model's own error out of the check and failed the whole explanation."""
        output = triangle_stages()
        output["curves"] = [{"expr": f"x+{k}", "from": "0", "to": "1", "stage": 0} for k in range(4)]
        from scene import _auto_fix
        with self.assertRaises(ContractError):
            _auto_fix(output, 5)


if __name__ == "__main__":
    unittest.main()


class SceneWireTests(unittest.TestCase):
    """The illustrate wire carries a point's curves on the point (a top-level array of objects made the compiled
    grammar too large for Anthropic, 2026-11-09); the scene keeps them as top-level on_curves."""

    def test_wire_curves_become_the_scenes_on_curves_and_back(self):
        from jsonschema import validate
        wire = scene(points=[{**point("A", "2", "3", show=True), "stage": 0, "on_curves": [0, 1]},
                             {**point("C", "0", "1"), "stage": 0, "on_curves": []}])
        del wire["on_curves"]
        wire.update(stages=[], aux=[])
        decoded = decode_wire("illustrate", wire)
        self.assertEqual(decoded["on_curves"], [{"point": "A", "curve": 0}, {"point": "A", "curve": 1}])
        self.assertNotIn("on_curves", decoded["points"][0])
        validate(scene_to_wire(decoded), SCENE_SCHEMA)

    def test_a_scene_already_in_the_internal_shape_is_kept(self):
        recorded = scene(points=[point("A", "2", "3")], on_curves=[{"point": "A", "curve": 0}])
        self.assertEqual(decode_wire("illustrate", recorded)["on_curves"], [{"point": "A", "curve": 0}])

    def test_the_wire_schema_stays_within_anthropics_grammar_limit(self):
        # Probed live on 2026-11-09: these 54 properties compile; 56 with a top-level on_curves array, or 58 with
        # four more string fields, were refused as "compiled grammar is too large". Growing the scene needs a new
        # live probe (a 16-token call) before this number moves.
        count = 0

        def walk(node):
            nonlocal count
            if isinstance(node, dict):
                count += len(node.get("properties", {}))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(SCENE_SCHEMA)
        self.assertLessEqual(count, 54)


def growing_triangle(stages: int = 4) -> dict:
    """A triangle that gains one midpoint and one segment per stage: AB's M, BC's N, CA's P, AM's R."""
    additions = [("M", "2", "0", "A", "2", "s1", "AB의 중점"),
                 ("N", "2", "3/2", "B", "5/2", "s2", "BC의 중점"),
                 ("P", "0", "3/2", "C", "3/2", "s3", "CA의 중점"),
                 ("R", "1", "0", "M", "1", "s4", "AM의 중점")]
    points_ = [{**point("A", "0", "0"), "stage": 0}, {**point("B", "4", "0"), "stage": 0},
               {**point("C", "0", "3"), "stage": 0}]
    segments_ = [{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 0},
                 {"from": "B", "to": "C", "aux": False, "length": "5", "stage": 0},
                 {"from": "C", "to": "A", "aux": False, "length": "3", "stage": 0}]
    entries = [{"stepId": "", "caption": "주어진 삼각형"}]
    for k, (name, x, y, start, length, step_id, caption) in enumerate(additions[:max(0, stages - 1)], 1):
        points_.append({**point(name, x, y), "stage": k})
        segments_.append({"from": start, "to": name, "aux": False, "length": length, "stage": k})
        entries.append({"stepId": step_id, "caption": caption})
    return scene(stages=entries, points=points_, segments=segments_)


class StageCapTests(unittest.TestCase):
    """A standard or mistakes explanation shows at most three frames, a lesson five (기하 27 read as "그림 4개")."""

    def test_each_form_carries_its_own_cap(self):
        self.assertEqual(stage_cap("standard"), 3)
        self.assertEqual(stage_cap("mistakes"), 3)
        self.assertEqual(stage_cap("lesson"), 5)
        self.assertEqual(stage_cap(), 3)  # a caller that names no form gets the standard cap
        self.assertEqual(stage_cap("unheard-of"), 3)
        self.assertEqual(stage_cap("lesson", 2), 2)  # a short explanation keeps its two frames

    def test_the_instruction_asks_for_at_most_three_stages(self):
        self.assertIn("(at most 3)", ILLUSTRATE_TASK)
        self.assertNotIn("(at most 5)", ILLUSTRATE_TASK)

    def test_a_scene_within_the_cap_is_returned_unchanged(self):
        output = growing_triangle(3)
        self.assertIs(check_scene(output), output)

    def test_a_scene_without_stages_is_returned_unchanged(self):
        output = scene(points=TRIANGLE, segments=[{"from": "A", "to": "B", "aux": False, "length": "13"}])
        self.assertIs(check_scene(output), output)

    def test_a_four_stage_scene_is_folded_and_keeps_the_completed_frame(self):
        out = check_scene(growing_triangle(4))
        self.assertEqual(len(out["stages"]), 3)
        self.assertTrue(any("at most 3 frames" in note for note in out["auto_fixed"]))
        self.assertEqual([stage["stepId"] for stage in out["stages"]], ["", "s1", "s2"])
        # The fold moves elements, it drops none: the last stage's addition now sits in the final frame.
        self.assertEqual({p["name"] for p in out["points"]}, {"A", "B", "C", "M", "N", "P"})
        self.assertEqual({p["name"] for p in out["points"] if p.get("stage") == 2}, {"N", "P"})
        self.assertEqual(len(out["segments"]), 6)

    def test_a_lesson_keeps_five_stages(self):
        out = check_scene(growing_triangle(5), frame="lesson")
        self.assertEqual(len(out["stages"]), 5)
        self.assertFalse(any("frames" in note for note in (out.get("auto_fixed") or [])))

    def test_the_folded_frames_still_render(self):
        from server.scene_drawing import layout_scene, scene_from_stage
        out = check_scene(growing_triangle(5))
        spec = scene_from_stage(out)
        self.assertEqual({p["stage"] for p in out["points"]}, set(range(len(out["stages"]))))
        for k in range(len(out["stages"])):
            self.assertTrue(layout_scene(spec.model_copy(update={"frame": k})).content)

    def test_a_caption_beside_the_fold_is_still_cleared(self):
        output = growing_triangle(4)
        output["stages"][2]["caption"] = "2단계"
        out = check_scene(output)
        self.assertEqual(len(out["stages"]), 3)
        self.assertFalse(any(any(ch.isdigit() for ch in stage["caption"]) for stage in out["stages"]))
