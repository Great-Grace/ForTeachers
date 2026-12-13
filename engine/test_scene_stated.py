"""What the illustrate call is told and held to, built the way the pipeline builds it (2022 수능 run, 2026-12-13).

Correct drawings were refused in that run: the functions list held stated constants instead of the problem's
functions, a function the problem's sentence states was called invented, \\overline{OB}=2\\sqrt{2} was read as 2, and
the foci a problem names F_1 and F_2 were refused as names. The problems below are written for these tests.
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
)
from pipeline import _scene_checks, _scene_context
from scene import check_scene
from scene_geometry import confirmed_lengths
from scene_schema import point_names
from scene_stated import formulas_in

HALVED = ("곡선 $y=x^{2}-4x$와 직선 $y=x$로 둘러싸인 부분의 넓이를 직선 $x=k$가 이등분할 때, "
          "상수 $k$의 값을 구하시오.")
DENSITY = ("연속확률변수 $X$의 확률밀도함수 $y=f(x)$의 그래프가 네 점 $(0, 0)$, $(2, \\frac{1}{3})$, "
           "$(4, \\frac{1}{3})$, $(5, 0)$을 이은 꺾은선일 때, $\\mathrm{P}(1 \\le X \\le a)=\\frac{1}{2}$인 $a$의 값을 구하시오.")
TANGENT = "곡선 $y=x^{2}$에 접하고 직선 $y=2x$에 평행한 직선 $y=2x+k$가 있다. 상수 $k$의 값을 구하시오."
CUBIC = ("삼차함수 $f(x)$가 $f(0)=f(1)=f(\\frac{1}{2})=0$을 만족시킨다. 곡선 $y=f(x)$와 직선 $y=-1$이 "
         "만나는 점의 개수를 구하시오.")
FOCI = ("두 초점이 $\\mathrm{F}_{1}$, $\\mathrm{F}_{2}$인 타원 위의 점 $\\mathrm{P}$에 대하여 "
        "$\\overline{\\mathrm{PF}_{1}}=3$, $\\overline{\\mathrm{PF}_{2}}=5$이다.")


def problem(text, facts, steps, answer):
    """The facts and the selected path of one problem, as extract and explore hand them to the illustrate stage."""
    source = SourceRef("text", 1, text, [0, len(text)])
    extracted = ExtractedFacts("open", "goal", [Fact(f"f{i}", key, value, "explicit_text", evidence, source)
                                                for i, (key, value, evidence) in enumerate(facts, 1)])
    path = GeneratedPath("p1", "풀이", ["routine_calculation"],
                         [GeneratedStep(f"s{i}", "routine_calculation", claim, math, [], [])
                          for i, (claim, math) in enumerate(steps, 1)], answer)
    return path, extracted, [f"{step.claim} {step.math}" for step in path.steps]


def point(name, x, y, show=False):
    return {"name": name, "x": x, "y": y, "aux": False, "show_coordinates": show}


def graph(curves, points=(), on_curves=(), regions=()):
    return {"draw": True, "caption": "함수의 그래프", "axes": True, "stages": [], "points": list(points),
            "segments": [], "polygons": [], "circles": [], "marks": [], "aux": [],
            "curves": [{"expr": expr, "from": start, "to": end, "label": "", "aux": False}
                       for expr, start, end in curves],
            "regions": list(regions), "on_curves": [{"point": name, "curve": k} for name, k in on_curves]}


def reasons(check, output) -> str:
    try:
        check(output)
    except ContractError as error:
        return " | ".join(error.details)
    return ""


class HalvedArea(unittest.TestCase):
    """The curve is a bare right-hand side under its key, the line an equation, and the solution finds k."""

    def setUp(self):
        self.path, self.facts, self.steps = problem(
            HALVED, [("curve", "x^2-4*x", "y=x^{2}-4x"), ("line", "y=x", "y=x"), ("bisector", "x=k", "x=k")],
            [("두 그래프의 교점의 x좌표를 구한다.", "x^2-4*x=x, x=0 or x=5"), ("넓이를 이등분하는 k를 구한다.", "k=5/2")],
            "5/2")

    def test_the_functions_list_holds_the_problems_functions_and_no_constant(self):
        context = _scene_context(self.path, self.facts, HALVED, self.steps, with_figure=False)
        self.assertEqual(context["functions"], ["x", "x^2 - 4*x"])

    def test_the_problems_curve_and_line_are_drawn_written_out_or_picked(self):
        check, _ = _scene_checks(self.path, self.facts, HALVED, self.steps, frame="standard", max_frames=3)
        region = [{"upper": "@0", "lower": "x^2-4*x", "from": "0", "to": "5"}]
        scene = check(graph([("x^2-4*x", "-1", "6"), ("@0", "-1", "6"), ("5/2", "-1", "6")], regions=region))
        self.assertEqual([c["expr"] for c in scene["curves"]], ["x^2-4*x", "x", "5/2"])
        self.assertIn("y=x^2-5*x is not a function", reasons(check, graph([("x^2-5*x", "-1", "6")])))


class Density(unittest.TestCase):
    """A graph given only as points: the solution's values are no function to offer."""

    def test_stated_values_alone_list_nothing(self):
        path, facts, steps = problem(
            DENSITY, [("points", ["(0, 0)", "(2, 1/3)", "(4, 1/3)", "(5, 0)"], "(0, 0)"),
                      ("probability", "P(1<=X<=a)=1/2", "\\mathrm{P}(1 \\le X \\le a)=\\frac{1}{2}")],
            [("넓이로 확률을 구한다.", "b=1/3"), ("a를 구한다.", "a=11/4")], "11/4")
        self.assertEqual(_scene_context(path, facts, DENSITY, steps, with_figure=False)["functions"], [])

    def test_the_pieces_a_step_writes_are_listed(self):
        path, facts, steps = problem(DENSITY, [("points", "(0, 0), (2, 1/3)", "(0, 0)")],
                                     [("구간별 식을 쓴다.", "f(x)=x/6, f(x)=1/3, f(x)=(5-x)/3")], "11/4")
        self.assertEqual(_scene_context(path, facts, DENSITY, steps, with_figure=False)["functions"],
                         ["x/6", "5/3 - x/3"])


class DerivedCurves(unittest.TestCase):
    def test_a_line_with_the_letter_the_solution_solved_is_stated(self):
        # the steps never write k alone on the left: 4+4*k=0 fixes it, and it is the answer
        for math, answer in (("x^2-2*x-k=0, 4+4*k=0", "-1"), ("x^2=2*x+k", "-1")):
            path, facts, steps = problem(TANGENT, [("curve", "y=x^2", "y=x^{2}"), ("parallel", "y=2*x", "y=2x")],
                                         [("접하므로 판별식이 0이다.", math)], answer)
            check, _ = _scene_checks(path, facts, TANGENT, steps, frame="standard", max_frames=3)
            self.assertIsNotNone(check(graph([("x^2", "-2", "3"), ("2*x", "-2", "3"), ("2*x-1", "-2", "3")])))
            self.assertIn("y=2*x+3 is not a function", reasons(check, graph([("2*x+3", "-2", "3")])))

    def test_a_function_a_later_clause_or_a_sentence_states_is_stated(self):
        steps = [("세 근이 0, 1/2, 1이다.", "f(1/2)=0 so f(x)=a*x*(x-1)*(2*x-1)"),
                 ("극솟값이 $-1$이므로 $a=3\\sqrt{3}$이다.", "")]
        path, facts, text = problem(CUBIC, [("roots", "f(0)=0", "f(0)=f(1)=f(\\frac{1}{2})=0")], steps, "3")
        check, _ = _scene_checks(path, facts, CUBIC, text, frame="standard", max_frames=3)
        cubic = "3*sqrt(3)*x*(x-1)*(2x-1)"
        self.assertIsNotNone(check(graph([(cubic, "-0.2", "1.2"), ("-1", "-0.2", "1.2")])))
        self.assertIsNotNone(check(graph([("6*sqrt(3)*x^3-9*sqrt(3)*x^2+3*sqrt(3)*x", "-0.2", "1.2")])))
        self.assertIn("is not a function", reasons(check, graph([("3*x*(x-1)*(2*x-1)", "-0.2", "1.2")])))
        self.assertIn("is not a function", reasons(check, graph([("-2", "-0.2", "1.2")])))

    def test_a_case_split_in_a_sentence_fills_nothing_in(self):
        path, facts, steps = problem("함수 $f(x)=x^{2}+ax$", [("function", "f(x)=x^2+a*x", "f(x)=x^{2}+ax")],
                                     [("$a=1$ 또는 $a=-2$인 경우로 나눈다.", "")], "0")
        check, _ = _scene_checks(path, facts, "함수 $f(x)=x^{2}+ax$", steps, frame="standard", max_frames=3)
        self.assertIn("is not a function", reasons(check, graph([("x^2+x", "-2", "2")])))

    def test_a_formula_with_a_comma_inside_is_read_whole_and_listed_in_the_grammar(self):
        text = "두 곡선 $y=\\log_{2}(x+1)$, $y=|x-1|$"
        path, facts, steps = problem(text, [("curves", "y=log(x+1,2), y=abs(x-1)", "y=\\log_{2}(x+1)")],
                                     [("넓이를 적분으로 구한다.", "integrate(abs(x-1), x, 0, 2)=1")], "1")
        listed = _scene_context(path, facts, text, steps, with_figure=False)["functions"]
        self.assertEqual(listed, ["ln(x + 1)/ln(2)", "abs(x - 1)"])
        check, _ = _scene_checks(path, facts, text, steps, frame="standard", max_frames=3)
        scene = check(graph([("@0", "0", "4"), ("@1", "-1", "4")]))
        self.assertEqual([c["expr"] for c in scene["curves"]], listed)

    def test_formulas_are_read_out_of_a_sentence(self):
        self.assertEqual(formulas_in(HALVED), ["y=x^(2)-4x", "y=x", "x=k"])
        self.assertEqual(formulas_in("곡선 y=x^2-2x와 직선 y=x로 둘러싸인 부분"), ["y=x^2-2x", "y=x"])
        self.assertEqual(formulas_in("넓이를 구하시오. (단, 0 < k < 5)"), [])


class ConfirmedLengths(unittest.TestCase):
    def test_a_length_is_read_whole(self):
        read = lambda text: [(a, b, round(value, 6)) for a, b, _, value in confirmed_lengths(text)]
        self.assertEqual(read("$\\overline{\\mathrm{OB}}=2\\sqrt{2}$이고"), [("O", "B", 2.828427)])
        self.assertEqual(read("\\overline{AB}=\\frac{3}{2}, \\overline{CD} = 2 \\times 3 \\mathrm{cm}"),
                         [("A", "B", 1.5), ("C", "D", 6.0)])
        self.assertEqual(read("\\overline{PF_1}=\\frac{\\sqrt{3}}{2}"), [("P", "F1", 0.866025)])
        self.assertEqual(read("\\( \\overline{AB}=14 \\) 이고 \\overline{\\mathrm{A}\\mathrm{C}}=\\sqrt{5}"),
                         [("A", "B", 14.0), ("A", "C", 2.236068)])
        # not one closed length: a letter, another length, a chain, a ratio
        for text in ("\\overline{AB}=2a", "\\overline{AB}=3\\overline{CD}", "\\overline{AB}=\\overline{CD}=3",
                     "\\overline{AB}=2:3", "\\overline{AB} : \\overline{BC} = 2 : 3"):
            self.assertEqual(read(text), [], text)

    def test_a_drawing_that_holds_the_length_is_kept_and_one_that_does_not_is_told_the_value(self):
        figure = {"draw": True, "caption": "정사각형의 대각선", "axes": False,
                  "points": [point("O", "0", "0"), point("B", "2", "2")],
                  "segments": [{"from": "O", "to": "B", "aux": False, "length": "2*sqrt(2)"}], "polygons": [],
                  "circles": [], "curves": [], "regions": [], "marks": [], "on_curves": []}
        fact = ["선분 OB의 길이는 $\\overline{\\mathrm{OB}}=2\\sqrt{2}$이다."]
        self.assertIsNotNone(check_scene(figure, facts=fact))
        short = {**figure, "points": [point("O", "0", "0"), point("B", "2", "0")],
                 "segments": [{"from": "O", "to": "B", "aux": False, "length": ""}]}
        with self.assertRaises(ContractError) as raised:
            check_scene(short, facts=fact)
        self.assertIn("OB=2\\sqrt{2} does not hold", " ".join(raised.exception.details))


class SubscriptNames(unittest.TestCase):
    def setUp(self):
        self.path, self.facts, self.steps = problem(
            FOCI, [("lengths", "PF_1=3, PF_2=5", "\\overline{\\mathrm{PF}_{1}}=3")],
            [("타원의 정의에서 장축의 길이는 $\\overline{PF_1}+\\overline{PF_2}=8$이다.", "3+5=8")], "8")

    def test_point_names_list_the_subscripted_names(self):
        context = _scene_context(self.path, self.facts, FOCI, self.steps, with_figure=False)
        self.assertEqual(context["point_names"], ["F1", "F2", "P"])
        self.assertEqual(point_names(["점 O_{2}, F^{\\prime}, A₁과 a_1, x_2"]), ["O2", "F'", "A1"])

    def test_a_scene_written_with_subscripts_is_the_scene_with_plain_names(self):
        check, _ = _scene_checks(self.path, self.facts, FOCI, self.steps, frame="standard", max_frames=3)

        def figure(first, second, p_x="0", p_y="3"):
            return {"draw": True, "caption": "타원의 두 초점", "axes": False, "stages": [],
                    "points": [point(first, "-4", "0"), point(second, "4", "0"), point("P", p_x, p_y)],
                    "segments": [{"from": "P", "to": first, "aux": False, "length": ""},
                                 {"from": "P", "to": second, "aux": False, "length": ""}],
                    "polygons": [{"vertices": ["P", first, second], "shade": False}], "circles": [], "curves": [],
                    "regions": [], "marks": [], "aux": [], "on_curves": []}

        # P is where PF1 = 3 and PF2 = 5 hold for foci 8 apart... the triangle 3, 5, 8 is flat, so use 4 apart
        for first, second in (("F_1", "F_2"), ("F_{1}", "F_{2}"), ("F1", "F2")):
            output = figure(first, second, "-2", "3")
            output["points"][0]["x"], output["points"][1]["x"] = "-2", "2"
            scene = check(output)
            self.assertEqual([p["name"] for p in scene["points"]], ["F1", "F2", "P"])
            self.assertEqual(scene["polygons"][0]["vertices"], ["P", "F1", "F2"])
            self.assertEqual((scene["segments"][0]["to"], scene["segments"][1]["to"]), ("F1", "F2"))
        # the lengths the problem states for those names are still held
        self.assertIn("PF1=3 does not hold", reasons(check, figure("F_1", "F_2")))

    def test_a_construction_names_its_points_the_same_way(self):
        output = {"draw": True, "caption": "두 초점의 중점", "axes": False,
                  "points": [point("F_1", "-2", "0"), point("F_2", "2", "0"), point("M", "midpoint(F_1, F_{2})", "")],
                  "segments": [{"from": "F_1", "to": "F_2", "aux": False, "length": "4"}], "polygons": [],
                  "circles": [], "curves": [], "regions": [], "marks": [], "on_curves": []}
        scene = check_scene(output)
        self.assertEqual([(p["name"], p["x"], p["y"]) for p in scene["points"]],
                         [("F1", "-2", "0"), ("F2", "2", "0"), ("M", "0", "0")])

    def test_a_name_that_is_not_a_point_name_is_still_refused(self):
        output = {"draw": True, "caption": "두 점", "axes": False, "points": [point("f_1", "0", "0"), point("B", "1", "0")],
                  "segments": [], "polygons": [], "circles": [], "curves": [], "regions": [], "marks": [],
                  "on_curves": []}
        with self.assertRaises(ContractError):
            check_scene(output)


if __name__ == "__main__":
    unittest.main()
