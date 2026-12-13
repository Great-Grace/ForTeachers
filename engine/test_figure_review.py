"""The drawing faults a teacher's review of the 2022 CSAT worksheet found (2026-12-13): every end of a limit graph drawn
closed, corners lettered with names the explanation never used and no tick numbers, two lines captioned 함수의 그래프
with one of them missing, lengths the steps never use, a drawing that only repeated the problem's figure, and graphs
left out where reading the graph was the point. The problems below are written for these tests with their own numbers.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import (
    ContractError,
    ExtractedFacts,
    Fact,
    GeneratedPath,
    GeneratedStep,
    SourceRef,
    decode_wire,
    scene_to_wire,
)
from graph_scene import graph_scene
from jsonschema import validate
from pipeline import _graph_scene, _scene_checks
from scene import check_scene
from scene_piecewise import read_piecewise
from scene_schema import SCENE_SCHEMA
from scene_told import adds_to_figure, length_told

JUMP = (r"함수 $f(x)=\begin{cases} x+2 & (x<-1) \\ 0 & (x=-1) \\ -x & (-1<x \le 1) \\ 3 & (x>1) \end{cases}$에 "
        r"대하여 $\lim_{x \to -1-} f(x) + \lim_{x \to 1+} f(x)$의 값을 구하시오.")
CONTINUOUS = (r"함수 $f(x)=\begin{cases} x^{2}-ax & (x \geq 2) \\ 2x+b & (x<2) \end{cases}$가 실수 전체의 집합에서 "
              r"연속이고 $f(3)=0$일 때, $b$의 값을 구하시오.")
LINES = (r"좌표평면에서 두 직선 $\frac{x-2}{3}=y-1$, $x+1=\frac{y-4}{2}$가 이루는 예각의 크기를 $\theta$라 할 때, "
         r"$\cos\theta$의 값을 구하시오.")
VELOCITY = r"수직선 위를 움직이는 점 P의 시각 $t$에서의 속도 $v(t)=t^{2}-4t$일 때, 점 P가 움직이는 방향을 바꾸는 시각을 구하시오."


def problem(text, facts, steps, answer):
    source = SourceRef("text", 1, text, [0, len(text)])
    extracted = ExtractedFacts("open", "goal", [Fact(f"f{i}", key, value, "explicit_text", evidence, source)
                                                for i, (key, value, evidence) in enumerate(facts, 1)])
    path = GeneratedPath("p1", "풀이", ["routine_calculation"],
                         [GeneratedStep(f"s{i}", "routine_calculation", claim, math, [], [])
                          for i, (claim, math) in enumerate(steps, 1)], answer)
    return path, extracted, [f"{step.claim} {step.math}" for step in path.steps]


def point(name, x, y, **more):
    return {"name": name, "x": x, "y": y, "aux": False, "show_coordinates": False, **more}


def scene(points, segments=(), curves=(), axes=True, **more):
    return {"draw": True, "caption": "그래프", "axes": axes, "stages": [], "points": list(points),
            "segments": [{"from": a, "to": b, "aux": False, "length": length} for a, b, length in segments],
            "polygons": [], "circles": [], "marks": [], "aux": [], "regions": [], "on_curves": [],
            "curves": [{"expr": e, "from": a, "to": b, "label": "", "aux": False} for e, a, b in curves], **more}


def reasons(check, output) -> str:
    try:
        check(output)
    except ContractError as error:
        return " | ".join(error.details)
    return ""


class OpenAndClosedDots(unittest.TestCase):
    """Item 1: an open dot sits at a one-sided limit, a closed dot at the function's value."""

    def setUp(self):
        self.path, self.facts, self.steps = problem(
            JUMP, [("function", (r"f(x)=\begin{cases} x+2 & (x<-1) \\ 0 & (x=-1) \\ -x & (-1<x \le 1) \\ 3 & (x>1)"
                                 r" \end{cases}"), "f(x)")],
            [("왼쪽 극한을 구한다.", "lim_left=1"), ("오른쪽 극한을 구한다.", "lim_right=3"), ("더한다.", "1+3=4")], "4")
        self.check, _ = _scene_checks(self.path, self.facts, JUMP, self.steps, frame="standard", max_frames=3)

    def test_the_piecewise_function_is_read_row_by_row(self):
        (function,) = read_piecewise(JUMP)
        self.assertEqual((function.value(-1), function.limit(-1, -1), function.limit(-1, 1)), (0.0, 1.0, 1.0))
        self.assertEqual((function.value(1), function.limit(1, 1)), (-1.0, 3.0))

    def test_the_graph_path_draws_the_rows_with_open_dots_at_the_limits_and_closed_dots_at_the_values(self):
        drawn = _graph_scene(self.path, self.facts, JUMP, has_image=False)
        scene_ = self.check(drawn)
        dots = {(p["x"], p["y"]): p["open"] for p in scene_["points"]}
        self.assertEqual(dots, {("-1", "0"): False, ("-1", "1"): True, ("1", "-1"): False, ("1", "3"): True})
        self.assertTrue(all(p["named"] is False for p in scene_["points"]))  # no letters of the code's own
        self.assertEqual(len(scene_["curves"]), 3)
        self.assertEqual(scene_["caption"], "구간마다 식이 다른 함수의 그래프")

    def test_an_open_dot_at_the_functions_value_is_refused(self):
        drawn = _graph_scene(self.path, self.facts, JUMP, has_image=False)
        for p in drawn["points"]:
            if (p["x"], p["y"]) == ("-1", "0"):
                p["open"] = True  # f(-1)=0 drawn hollow, the fault the review found the other way round
        self.assertIn("the function takes that value there", reasons(self.check, drawn))

    def test_a_closed_dot_at_a_limit_the_function_does_not_take_is_refused(self):
        drawn = _graph_scene(self.path, self.facts, JUMP, has_image=False)
        for p in drawn["points"]:
            p["open"] = False  # every end closed, as the reviewed worksheet drew it
        self.assertIn("is open", reasons(self.check, drawn))

    def test_an_open_dot_away_from_every_piece_end_is_refused(self):
        lone = scene([point("P", "0", "0"), point("Q", "2", "2"), point("R", "1", "5", open=True, named=False)],
                     [("P", "Q", "")])
        self.assertIn("where a drawn piece of the graph ends", reasons(lambda o: check_scene(o), lone))

    def test_open_and_closed_dots_at_one_place_are_refused(self):
        both = scene([point("P", "0", "0"), point("Q", "2", "2", open=True, named=False), point("R", "2", "2")],
                     [("P", "Q", "")])
        self.assertIn("a closed dot sits at the same place", reasons(lambda o: check_scene(o), both))

    def test_a_continuous_piecewise_function_with_found_letters_is_drawn(self):
        path, facts, steps = problem(
            CONTINUOUS, [("function", r"f(x)=\begin{cases} x^{2}-ax & (x \geq 2) \\ 2x+b & (x<2) \end{cases}",
                          "f(x)")],
            [("f(3)=0에서 a를 구한다.", "9-3*a=0, a=3"), ("x=2에서 연속이므로 b를 구한다.", "4-6=4+b, b=-6")], "-6")
        check, _ = _scene_checks(path, facts, CONTINUOUS, steps, frame="standard", max_frames=3)
        drawn = check(_graph_scene(path, facts, CONTINUOUS, has_image=False))
        self.assertEqual([(p["x"], p["y"], p["open"]) for p in drawn["points"]], [("2", "-2", False)])


class UnnamedPointsAndTicks(unittest.TestCase):
    """Item 2: a point no text names is drawn without a letter; the wire says so with dot."""

    def test_points_no_text_names_lose_their_letters_and_the_named_keep_theirs(self):
        # the limit graph of the review: the steps name no points, so every corner the model lettered stays a dot
        given = "함수 y=f(x)의 그래프에서 좌극한과 우극한의 합을 구하시오."
        drawn = scene([point("A", "0", "0"), point("B", "4", "0"), point("L", "2", "3"), point("G", "4", "3")],
                      [("A", "L", ""), ("L", "B", ""), ("B", "G", "")])
        checked = check_scene(drawn, steps=["그래프에서 좌극한과 우극한을 읽는다."], given=given)
        self.assertEqual({p["name"]: p.get("named", True) for p in checked["points"]},
                         {"A": False, "B": False, "L": False, "G": False})
        self.assertIn("left unnamed the points no step or the problem names: A, B, L, G", checked["auto_fixed"])

    def test_a_dot_the_model_leaves_unnamed_needs_no_name_from_the_steps(self):
        given = "두 점 A(0, 0), B(4, 0)을 지나는 그래프가 있다."
        drawn = scene([point("A", "0", "0"), point("B", "4", "0"), point("L", "2", "3")],
                      [("A", "L", ""), ("L", "B", "")])
        steps = ["A에서 B까지의 그래프를 읽는다."]
        with self.assertRaises(ContractError):
            check_scene(drawn, steps=steps, given=given)  # a letter of the model's own is sent back
        drawn["points"][2]["named"] = False
        self.assertIsNotNone(check_scene(drawn, steps=steps, given=given))

    def test_the_dot_enum_travels_the_wire_both_ways(self):
        wire = {**scene([]), "points": [
            {"name": "P", "x": "1", "y": "1", "aux": False, "dot": "open", "stage": 0, "on_curves": []},
            {"name": "Q", "x": "1", "y": "0", "aux": False, "dot": "unnamed", "stage": 0, "on_curves": []},
            {"name": "R", "x": "0", "y": "0", "aux": False, "dot": "coordinates", "stage": 0, "on_curves": [0]}]}
        wire.pop("on_curves")
        decoded = decode_wire("illustrate", wire)
        self.assertEqual([(p["named"], p["open"], p["show_coordinates"]) for p in decoded["points"]],
                         [(False, True, False), (False, False, False), (True, False, True)])
        again = scene_to_wire({**decoded, "points": [dict(p) for p in decoded["points"]]})
        self.assertEqual([p["dot"] for p in again["points"]], ["open", "unnamed", "coordinates"])
        validate(again, SCENE_SCHEMA)

    def test_a_scene_recorded_with_show_coordinates_still_validates(self):
        recorded = {**scene([point("A", "0", "0", show_coordinates=True)]), "on_curves": []}
        wire = scene_to_wire(recorded)
        self.assertEqual(wire["points"][0]["dot"], "coordinates")
        for p in wire["points"]:
            p.setdefault("stage", 0)
        validate({key: value for key, value in wire.items() if key in SCENE_SCHEMA["properties"]}, SCENE_SCHEMA)


class CaptionsAndLines(unittest.TestCase):
    """Item 3: two lines written in LaTeX are both drawn, with their angle, and the caption says so."""

    def test_two_lines_and_their_acute_angle(self):
        facts = [r"\frac{x-2}{3}=y-1", r"x+1=\frac{y-4}{2}"]
        drawn = graph_scene(facts, [], LINES)
        self.assertEqual([c["expr"] for c in drawn["curves"]], ["x/3 + 1/3", "2*x + 6"])
        self.assertEqual(drawn["caption"], "두 직선이 이루는 각")
        (mark,) = drawn["marks"]
        self.assertEqual(mark["kind"], "angle")
        checked = check_scene(drawn, functions=None, steps=["두 방향벡터의 내적으로 cos θ를 구한다."], given=LINES)
        self.assertEqual(len(checked["curves"]), 2)

    def test_a_line_stated_only_in_the_problems_sentence_is_drawn(self):
        drawn = graph_scene([r"\frac{x-2}{3}=y-1"], [], LINES)
        self.assertEqual(len(drawn["curves"]), 2)

    def test_captions_name_what_is_drawn(self):
        self.assertEqual(graph_scene(["y=x^3-3*x"], [], "곡선 y=x^3-3x의 극값을 구하시오.")["caption"], "삼차함수의 그래프")
        self.assertEqual(graph_scene(["y=x^3-3*x", "y=2"], [], "곡선 y=x^3-3x와 직선 y=2의 교점")["caption"],
                         "곡선과 직선이 만나는 점")

    def test_a_velocity_graph_is_drawn_against_t(self):
        drawn = graph_scene(["v(t)=t^2-4*t"], ["t^2-4*t=0, t=0 or t=4"], VELOCITY)
        self.assertEqual(drawn["curves"][0]["expr"], "x^2 - 4*x")
        self.assertEqual(drawn["axis_names"], ["t", "v"])
        self.assertEqual(drawn["curves"][0]["label"], "v=t^2-4t")
        self.assertEqual(drawn["caption"], "시각에 따른 속도의 그래프")

    def test_a_graph_caption_needs_axes_and_a_kind(self):
        from scene_repair import _auto_fix
        triangle = {"draw": True, "caption": "삼각형의 그래프", "axes": False, "stages": []}
        self.assertEqual(_auto_fix(triangle, 5)[0]["caption"], "")
        bare = {"draw": True, "caption": "그래프", "axes": True, "stages": []}
        self.assertEqual(_auto_fix(bare, 5)[0]["caption"], "")
        kept = {"draw": True, "caption": "구간마다 식이 다른 함수의 그래프", "axes": True, "stages": []}
        self.assertEqual(_auto_fix(kept, 5)[0]["caption"], kept["caption"])


class PrintedLengths(unittest.TestCase):
    """Item 4: a length is printed only when the problem or the steps write it."""

    def test_lengths_the_steps_do_not_use_are_left_out(self):
        given = "삼각형 ABC에서 선분 AB 위의 점 D에 대하여 BD의 길이를 구하시오."
        drawn = scene([point("A", "0", "0"), point("B", "4", "4"), point("C", "2", "0"), point("D", "2", "2")],
                      [("A", "C", "2"), ("A", "B", "4*sqrt(2)"), ("B", "D", "")], axes=False)
        checked = check_scene(drawn, steps=["BD의 길이를 k라 하면 k^2=8이다."], given=given)
        self.assertEqual([s["length"] for s in checked["segments"]], ["", "", ""])
        kept = check_scene(drawn, steps=[r"AB=4\sqrt{2}이고 AC=2이다."], given=given)
        self.assertEqual([s["length"] for s in kept["segments"]], ["2", "4*sqrt(2)", ""])

    def test_a_length_is_told_in_any_of_its_spellings(self):
        self.assertTrue(length_told("4*sqrt(2)", ["길이는 4√2이다."]))
        self.assertTrue(length_told("3/2", [r"$\overline{AB}=\frac{3}{2}$"]))
        self.assertTrue(length_told("13", ["AB의 길이는 13이다."]))
        self.assertFalse(length_told("2", ["x^{2}+2k=0"]))


class ProblemFigurePolicy(unittest.TestCase):
    """Item 5: beside the problem's own figure, a drawing must add something a step uses."""

    def test_a_drawing_that_repeats_the_figure_adds_nothing(self):
        given = "그림과 같이 AB=5인 직각삼각형 ABC가 있다."
        plain = scene([point("A", "0", "4"), point("B", "3", "0"), point("C", "0", "0")], [("A", "B", "5")],
                      axes=False)
        self.assertFalse(adds_to_figure(plain, given))
        self.assertTrue(adds_to_figure({**plain, "segments": [*plain["segments"],
                                                              {"from": "C", "to": "A", "aux": True, "length": ""}]},
                                       given))
        self.assertTrue(adds_to_figure({**plain, "regions": [{"upper": "1", "lower": "0", "from": "0", "to": "1"}]},
                                       given))
        self.assertTrue(adds_to_figure({**plain, "segments": [{"from": "A", "to": "C", "aux": False,
                                                               "length": "4"}]}, given))


if __name__ == "__main__":
    unittest.main()
