"""The second round of the 2022 수능 review (2026-12-13): checks and displays the regenerated explanations showed."""
import sys
import unittest

from contracts import CheckSpec, GeneratedPath, GeneratedStep
from doc_narration import TRAP_CATEGORY, step_densities, unfold_reason
from method_levels import move_reports, named_route_reports
from open_checks import check_statement
from open_math import to_latex


def step(step_id, math, move="routine_calculation", claim="claim", kind="identity", standard="PRIOR"):
    return GeneratedStep(step_id, move, claim, math, [], [CheckSpec(kind, {}, ["f1"])], standard=standard)


class FunctionValueTests(unittest.TestCase):
    def test_a_velocity_at_a_time_is_a_value_not_a_product(self):
        # v(0)*v(1)<0 was refused as "0 < 0 is false" in a caution
        self.assertNotEqual(check_statement("v(0)*v(1)<0")[0], "fail")
        self.assertEqual(to_latex("x(1)-x(0)=0"), "x(1) - x(0) = 0")

    def test_a_letter_before_a_longer_parenthesis_stays_a_product(self):
        self.assertEqual(to_latex("x(x-6)=0"), r"x \left(x - 6\right) = 0")
        self.assertEqual(check_statement("x(x-6)=x^2-6*x", "identity")[0], "pass")


class SameLetterProductTests(unittest.TestCase):
    def test_a_letter_times_itself_takes_a_dot(self):
        # f(x+1) = x x + a x + b printed as the word xx
        self.assertEqual(to_latex("f(x+1)=x*x+a*x+b"), r"f(x + 1) = x \cdot x + a x + b")
        self.assertEqual(to_latex("x*y"), "x y")


class DensityTests(unittest.TestCase):
    def path(self, steps):
        return GeneratedPath("p1", "path", ["x"], steps, "11", False, [])

    def test_a_limit_labelled_prior_is_explained_as_its_course(self):
        steps = [step("s1", "a=1", kind="reasoning"),
                 step("s2", "limit(sin(theta)/theta,theta,0)=1", move="trig_limit_derivative")]
        self.assertNotEqual(step_densities(self.path(steps), "h3")["s2"], "fold")

    def test_a_step_that_brings_in_a_letter_keeps_a_sentence(self):
        steps = [step("s1", "f(x+1)=x^2+x+1"), step("s2", "f(t)=(t-1)^2+(t-1)+1")]
        self.assertEqual(unfold_reason(steps, 1), "new_name")
        self.assertIsNone(unfold_reason([step("s1", "x^2-6*x=0"), step("s2", "x*(x-6)=0")], 1))


class OutsideRouteTests(unittest.TestCase):
    def test_a_cross_product_is_refused_with_the_curriculum_route(self):
        path = GeneratedPath("p1", "path", ["x"], [
            step("s1", "(0*4-4*5, 4*3-8*4, 8*5-0*3)=(-20, -20, 40)", move="space_coordinates",
                 claim="두 벡터의 외적으로 평면 PQR의 법선벡터를 구한다.", standard="[12기하03-05]")], "23", False, [])
        reports = named_route_reports(path)
        self.assertEqual([(r.target, r.status) for r in reports], [("p1/s1", "fail")])
        self.assertIn("n·u=0", reports[0].evidence)
        self.assertEqual(len(move_reports(path, "h3")), 1)


class CautionLabelTests(unittest.TestCase):
    def test_a_condition_left_out_is_not_an_inequality_slip(self):
        self.assertEqual(TRAP_CATEGORY["equality_condition"], "condition")


if __name__ == "__main__":
    sys.exit(unittest.main())
