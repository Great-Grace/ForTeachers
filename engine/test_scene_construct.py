"""A point written as a construction gets exact coordinates before the scene is checked."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import ContractError
from scene import check_scene
from scene_construct import construction, with_constructions


def point(name, x, y="", **extra):
    return {"name": name, "x": x, "y": y, "aux": False, "show_coordinates": False, **extra}


def scene(points, **parts):
    return {"draw": True, "caption": "그림", "axes": False, "stages": [], "points": points, "segments": [],
            "polygons": [], "circles": [], "curves": [], "regions": [], "marks": [], "aux": [], **parts}


def coordinates(output):
    built, issues = with_constructions(output)
    assert not issues, issues
    return {p["name"]: (p["x"], p["y"]) for p in built["points"]}


class VocabularyTests(unittest.TestCase):
    def test_a_triangle_from_two_sides_and_their_angle_with_its_foot_and_midpoint(self):
        found = coordinates(scene([point("A", "0", "0"), point("B", "polar(A, 4, 0)"), point("C", "polar(A, 2, 60)"),
                                   point("H", "foot(C, A, B)"), point("M", "midpoint(B, C)")]))
        self.assertEqual(found["C"], ("1", "sqrt(3)"))
        self.assertEqual(found["H"], ("1", "0"))
        self.assertEqual(found["M"], ("5/2", "sqrt(3)/2"))

    def test_division_meeting_rotation_and_reflection(self):
        found = coordinates(scene([point("A", "0", "0"), point("B", "6", "0"), point("C", "0", "6"),
                                   point("P", "divide(A, B, 1, 2)"), point("G", "meet(A, M, B, N)"),
                                   point("M", "midpoint(B, C)"), point("N", "midpoint(A, C)"),
                                   point("R", "rotate(B, A, 90)"), point("S", "reflect(A, B, C)")]))
        self.assertEqual(found["P"], ("2", "0"))
        self.assertEqual(found["G"], ("2", "2"))  # a point may use points listed after it
        self.assertEqual(found["R"], ("0", "6"))
        self.assertEqual(found["S"], ("6", "6"))

    def test_points_on_curves_and_the_special_points_of_conics(self):
        curves = [{"expr": "x^2/9-y^2/16=1", "from": "-6", "to": "6", "label": "", "aux": False},
                  {"expr": "y^2=8*x", "from": "0", "to": "4", "label": "", "aux": False},
                  {"expr": "x^2-2*x", "from": "-1", "to": "3", "label": "", "aux": False}]
        found = coordinates(scene([point("F", "focus(0, 1)"), point("G", "focus(0, 2)"), point("V", "vertex(0)"),
                                   point("P", "on(1, 2)"), point("Q", "on(1, 2, -1)"), point("H", "directrix_foot(1, P)"),
                                   point("K", "focus(1)"), point("S", "on(2, 3)")], curves=curves, axes=True))
        self.assertEqual((found["F"], found["G"], found["V"]), (("5", "0"), ("-5", "0"), ("3", "0")))
        self.assertEqual((found["P"], found["Q"]), (("2", "4"), ("2", "-4")))
        self.assertEqual((found["H"], found["K"], found["S"]), (("-2", "4"), ("2", "0"), ("3", "3")))

    def test_circles_tangents_and_the_centres_of_a_triangle(self):
        found = coordinates(scene([point("O", "0", "0"), point("P", "on_circle(O, 5, 90)"), point("T", "5", "0"),
                                   point("Q", "circle_circle(O, 5, T, 5, 2)"), point("E", "0", "-10"),
                                   point("K", "tangent_point(E, O, 5, 2)")]))
        self.assertEqual((found["P"], found["Q"]), (("0", "5"), ("5/2", "5*sqrt(3)/2")))
        self.assertEqual(found["K"], ("5*sqrt(3)/2", "-5/2"))  # OK is perpendicular to EK
        found = coordinates(scene([point("A", "0", "0"), point("B", "6", "0"), point("C", "0", "8"),
                                   point("G", "centroid(A, B, C)"), point("I", "incenter(A, B, C)"),
                                   point("R", "circumcenter(A, B, C)"), point("H", "orthocenter(A, B, C)"),
                                   point("D", "shift(C, A, B)"), point("S", "scale(B, A, 3/2)"),
                                   point("X", "divide_out(A, B, 3, 1)")]))
        self.assertEqual([found[n] for n in "GIRHDSX"],
                         [("2", "8/3"), ("2", "2"), ("3", "4"), ("0", "0"), ("6", "8"), ("9", "0"), ("9", "0")])

    def test_where_two_curves_meet(self):
        curves = [{"expr": "x^2/25+y^2/9=1", "from": "-5", "to": "5", "label": "", "aux": False},
                  {"expr": "x^2-2*x", "from": "-1", "to": "3", "label": "", "aux": False},
                  {"expr": "x", "from": "-1", "to": "4", "label": "", "aux": False}]
        found = coordinates(scene([point("A", "curve_meet(1, 2, 1)"), point("B", "curve_meet(1, 2, 2)"),
                                   point("C", "curve_meet(0, 2, 2)")], curves=curves, axes=True))
        self.assertEqual((found["A"], found["B"]), (("0", "0"), ("3", "3")))
        self.assertEqual(found["C"], ("15*sqrt(34)/34", "15*sqrt(34)/34"))

    def test_what_cannot_be_built_is_reported_and_left_as_written(self):
        output = scene([point("A", "0", "0"), point("B", "1", "0"), point("C", "2", "0"), point("D", "3", "0"),
                        point("P", "meet(A, B, C, D)"), point("Q", "midpoint(A, Z)"), point("R", "midpoint(S, A)"),
                        point("S", "midpoint(R, A)"), point("T", "focus(0)")])
        built, issues = with_constructions(output)
        self.assertEqual(len(issues), 5, issues)
        self.assertIn("do not meet", issues[0])
        self.assertEqual(built["points"][4]["x"], "meet(A, B, C, D)")
        self.assertIsNone(construction("sqrt(2)"))  # a formula is not a construction


class CheckedTests(unittest.TestCase):
    def test_a_foot_built_by_construction_passes_its_right_angle_and_printed_length(self):
        output = scene([point("A", "0", "0"), point("B", "polar(A, 4, 0)"), point("C", "polar(A, 2, 60)"),
                        {**point("H", "foot(C, A, B)"), "aux": True}],
                       polygons=[{"vertices": ["A", "B", "C"], "shade": False}],
                       segments=[{"from": "C", "to": "H", "aux": True, "length": "sqrt(3)"}],
                       marks=[{"kind": "right_angle", "vertex": "H", "from": "C", "to": "B", "value": ""}])
        checked = check_scene(output, steps=["수선의 발 H, CH=sqrt(3)"], given="삼각형 ABC에서 AB=4, AC=2")
        self.assertEqual([(p["x"], p["y"]) for p in checked["points"]][3], ("1", "0"))

    def test_a_construction_that_fails_is_sent_back_with_its_reason(self):
        output = scene([point("A", "0", "0"), point("B", "1", "0"), point("H", "foot(C, A, B)")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": ""}])
        with self.assertRaises(ContractError) as raised:
            check_scene(output, given="선분 AB")
        self.assertTrue(any("there is no point C" in detail for detail in raised.exception.details),
                        raised.exception.details)


class LiveRunGTests(unittest.TestCase):
    """What live run G (2026-12-05) sent back or let through."""

    ELLIPSE = "타원 x²/25 + y²/9 = 1의 두 초점을 F, F'이라 하자. 타원 위의 점 P에 대하여 PF = 3일 때, PF'의 길이를 구하시오."

    def ellipse(self, near, far):
        curves = [{"expr": "x^2/25+y^2/9=1", "from": "-5", "to": "5", "label": "", "aux": False}]
        return scene([point(near, "focus(0, 1)"), point(far, "focus(0, 2)"), point("P", "on(0, 5/2)")],
                     curves=curves, axes=True)

    def test_a_length_the_problem_states_must_hold_even_when_the_drawing_does_not_print_it(self):
        steps = ["PF + PF' = 10", "PF' = 7"]
        self.assertIsNotNone(check_scene(self.ellipse("F", "F'"), steps=steps, given=self.ELLIPSE))
        with self.assertRaises(ContractError) as raised:
            check_scene(self.ellipse("F'", "F"), steps=steps, given=self.ELLIPSE)
        self.assertTrue(any("states PF=3" in detail for detail in raised.exception.details), raised.exception.details)

    def test_an_untied_origin_on_a_graph_is_left_out_instead_of_sent_back(self):
        output = scene([point("O", "0", "0"), point("C", "2", "2"), point("P", "polar(C, sqrt(13), 0)")], axes=True,
                       circles=[{"center": "C", "radius": "sqrt(13)", "aux": False}],
                       segments=[{"from": "C", "to": "P", "aux": False, "length": "sqrt(13)"}])
        checked = check_scene(output, steps=["중심 C, 반지름 CP = sqrt(13)"], given="구의 중심 C와 점 P")
        self.assertEqual([p["name"] for p in checked["points"]], ["C", "P"])
        kept = check_scene({**output, "segments": [*output["segments"], {"from": "O", "to": "C", "aux": False,
                                                                          "length": ""}]},
                           steps=["중심 C, 반지름 CP = sqrt(13), 원점 O"], given="구의 중심 C와 점 P")
        self.assertIn("O", [p["name"] for p in kept["points"]])

class LiveRunHTests(unittest.TestCase):
    """What live run H (2026-12-06) sent back."""

    def test_directrix_points_built_only_to_drop_a_foot_are_left_out(self):
        curves = [{"expr": "y^2=8*x", "from": "0", "to": "5", "label": "", "aux": False}]
        output = scene([point("P", "on(0, 3)"), {**point("D1", "-2", "-5"), "aux": True},
                        {**point("D2", "-2", "5"), "aux": True}, point("F", "focus(0, 1)"),
                        {**point("H", "foot(P, D1, D2)"), "aux": True}], curves=curves, axes=True,
                       segments=[{"from": "D1", "to": "D2", "aux": True, "length": ""},
                                 {"from": "P", "to": "H", "aux": True, "length": "5"},
                                 {"from": "P", "to": "F", "aux": False, "length": ""}])
        given = "포물선 y² = 8x 위의 점 P에서 준선에 내린 수선의 발을 H라 하자. 점 P의 x좌표가 3일 때, 선분 PH의 길이를 구하시오."
        checked = check_scene(output, steps=["초점 F(2, 0), 준선 x=-2", "PH = PF = 3+2 = 5"], given=given)
        self.assertEqual([p["name"] for p in checked["points"]], ["P", "F", "H"])
        self.assertEqual(next(p for p in checked["points"] if p["name"] == "H")["x"], "-2")
        self.assertEqual([(s["from"], s["to"]) for s in checked["segments"]], [("P", "H"), ("P", "F")])

    def test_a_length_written_as_an_equation_prints_its_value(self):
        output = scene([point("A", "0", "0"), point("B", "6", "0"), point("C", "0", "8")],
                       polygons=[{"vertices": ["A", "B", "C"], "shade": False}],
                       segments=[{"from": "B", "to": "C", "aux": False, "length": "x=10"}])
        checked = check_scene(output, steps=["BC = 10"], given="직각삼각형 ABC에서 AB = 6, AC = 8")
        self.assertEqual(checked["segments"][0]["length"], "10")

class LiveRunITests(unittest.TestCase):
    """What live run I (2026-12-06) sent back."""

    def test_stages_listed_from_the_first_step_get_the_entry_of_the_given_figure(self):
        staged = lambda item, k: {**item, "stage": k}
        output = scene([staged(point("A", "1", "1"), 0), staged(point("B", "5", "2"), 0),
                        staged(point("C", "6", "5"), 0), staged(point("D", "shift(A, B, C)"), 2)],
                       segments=[staged({"from": "A", "to": "B", "aux": False, "length": ""}, 0),
                                 staged({"from": "B", "to": "C", "aux": False, "length": ""}, 0),
                                 staged({"from": "A", "to": "C", "aux": True, "length": ""}, 1),
                                 staged({"from": "B", "to": "D", "aux": True, "length": ""}, 2),
                                 staged({"from": "A", "to": "D", "aux": False, "length": ""}, 3),
                                 staged({"from": "C", "to": "D", "aux": False, "length": ""}, 3)],
                       stages=[{"caption": "대각선 AC", "stepId": "s1"}, {"caption": "대각선 BD", "stepId": "s2"},
                               {"caption": "꼭짓점 D 완성", "stepId": "s3"}], axes=True)
        checked = check_scene(output, steps=["대각선 AC", "대각선 BD", "꼭짓점 D"], step_ids=["s1", "s2", "s3"],
                              given="평행사변형 ABCD에서 A(1, 1), B(5, 2), C(6, 5)", max_frames=5)
        # three frames at most: s3 folds into s2, never s1 into the given figure (its diagonal is auxiliary)
        self.assertEqual([s["stepId"] for s in checked["stages"]], ["", "s1", "s2"])
        self.assertTrue(any("stage 0" in note for note in checked["auto_fixed"]), checked["auto_fixed"])
        self.assertEqual(next(p for p in checked["points"] if p["name"] == "D")["x"], "2")

    def test_a_segment_the_caption_names_is_drawn(self):
        output = scene([{**point("A", "0", "0"), "stage": 0}, {**point("B", "6", "0"), "stage": 0},
                        {**point("C", "3", "9"), "stage": 0}, {**point("G", "centroid(A, B, C)"), "stage": 1}],
                       polygons=[{"vertices": ["A", "B", "C"], "shade": False, "stage": 0}],
                       stages=[{"caption": "삼각형 ABC", "stepId": ""}, {"caption": "무게중심 G", "stepId": "s1"}],
                       caption="삼각형의 무게중심과 선분 AG", axes=True)
        checked = check_scene(output, steps=["무게중심 G(3, 3)", "AG = 3*sqrt(2)"], step_ids=["s1", "s2"],
                              given="세 점 A(0, 0), B(6, 0), C(3, 9)을 꼭짓점으로 하는 삼각형 ABC의 무게중심 G에 대하여 선분 AG의 길이")
        self.assertIn(("A", "G", 1), [(s["from"], s["to"], s.get("stage")) for s in checked["segments"]])


class LiveRunKTests(unittest.TestCase):
    """What live run K (2026-12-06) sent back."""

    def test_a_point_mirrored_in_a_point(self):
        found = coordinates(scene([point("A", "1", "1"), point("C", "6", "5"), point("B", "5", "2"),
                                   point("M", "midpoint(A, C)"), point("D", "reflect(B, M)"), point("E", "reflect(B, M, M)")]))
        self.assertEqual(found["D"], ("2", "4"))
        self.assertEqual(found["E"], ("2", "4"))  # a line through M twice is the point M

    def test_a_point_that_cannot_be_built_is_reported_before_the_drawing_checks(self):
        output = scene([point("A", "0", "0"), point("B", "1", "0"), point("D", "rotate(B, Z, 90)")],
                       segments=[{"from": "A", "to": "B", "aux": False, "length": ""}])
        with self.assertRaises(ContractError) as raised:
            check_scene(output, given="선분 AB")
        self.assertEqual(raised.exception.details, ["point D: rotate(B, Z, 90) cannot be built: there is no point Z"])

    def test_the_length_a_step_computes_is_printed_on_its_one_new_segment(self):
        staged = lambda item, k: {**item, "stage": k}
        output = scene([staged(point("A", "0", "0"), 0), staged(point("B", "polar(A, 4, 0)"), 0),
                        staged(point("C", "polar(A, 2, 60)"), 0), staged({**point("H", "foot(C, A, B)"), "aux": True}, 1)],
                       segments=[staged({"from": "A", "to": "B", "aux": False, "length": "4"}, 0),
                                 staged({"from": "A", "to": "C", "aux": False, "length": "2"}, 0),
                                 staged({"from": "C", "to": "H", "aux": True, "length": ""}, 1)],
                       marks=[staged({"kind": "right_angle", "vertex": "H", "from": "C", "to": "B", "value": ""}, 1)],
                       stages=[{"caption": "", "stepId": ""}, {"caption": "높이 CH", "stepId": "s1"}])
        checked = check_scene(output, steps=["수선의 발 H에서 CH의 길이를 구한다"], step_ids=["s1"],
                              step_math=["CH=sqrt(2^2-1^2)=sqrt(3)"], given="삼각형 ABC에서 AB=4, AC=2")
        self.assertEqual(next(s for s in checked["segments"] if s["from"] == "C")["length"], "sqrt(3)")
        self.assertTrue(any("printed sqrt(3) on segment CH" in note for note in checked["auto_fixed"]))

    def test_stages_listed_past_the_last_drawn_stage_lose_the_empty_one(self):
        # s1, s2 listed for elements staged 0..1: stage 0's entry is added, then s2's stage draws nothing and folds
        staged = lambda item, k: {**item, "stage": k}
        output = scene([staged(point("A", "0", "0"), 0), staged(point("B", "polar(A, 4, 0)"), 0),
                        staged(point("C", "polar(A, 2, 60)"), 0), staged(point("H", "foot(C, A, B)"), 1)],
                       segments=[staged({"from": "A", "to": "B", "aux": False, "length": ""}, 0),
                                 staged({"from": "A", "to": "C", "aux": False, "length": ""}, 0),
                                 staged({"from": "B", "to": "C", "aux": False, "length": ""}, 0),
                                 staged({"from": "C", "to": "H", "aux": False, "length": ""}, 1)],
                       stages=[{"caption": "수선의 발 H", "stepId": "s1"}, {"caption": "높이 CH", "stepId": "s2"}])
        checked = check_scene(output, steps=["수선의 발 H", "높이 CH"], step_ids=["s1", "s2"],
                              given="삼각형 ABC에서 AB=4, AC=2, 각 A=60도")
        self.assertEqual([s["stepId"] for s in checked["stages"]], ["", "s1"])
        self.assertTrue(any("stage 0" in note for note in checked["auto_fixed"]), checked["auto_fixed"])
        self.assertTrue(any("added nothing" in note for note in checked["auto_fixed"]), checked["auto_fixed"])


if __name__ == "__main__":
    unittest.main()
