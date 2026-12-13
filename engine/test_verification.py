"""Source-backed math checks and adversarial fail-closed regressions."""
import json
import unittest
from unittest.mock import patch

from contracts import (
    CheckSpec,
    ExtractedFacts,
    Fact,
    GeneratedPath,
    GeneratedStep,
    SourceRef,
)
from verification import (
    DOMAIN_METHODS,
    METHODS,
    InvalidMath,
    UnsupportedMath,
    parse_expression,
    verify_path,
)

SOURCE = SourceRef("authored-test")


def facts(kind, **values):
    return ExtractedFacts(kind, "Compute the requested quantity", [
        Fact(f"f-{key}", key, value, "explicit_text", key, SOURCE) for key, value in values.items()
    ])


def path(source, answer, move, *checks):
    steps = []
    for i, (kind, math, parameters) in enumerate(checks or [("answer", json.dumps(answer), {})]):
        if kind == "answer" and isinstance(answer, str) and not checks:
            math = answer
        steps.append(GeneratedStep(f"s{i}", move, "계산 결과를 확인한다.", math, [] if i == 0 else [f"s{i-1}"], [
            CheckSpec(kind, parameters, [f.id for f in source.facts])
        ]))
    return GeneratedPath("p", "Test path", [move], steps, answer)


class MathVerificationTests(unittest.TestCase):
    def assert_verified(self, source, candidate):
        reports = verify_path(source, candidate)
        self.assertTrue(candidate.verified, reports)
        self.assertTrue(all(r.status == "pass" for r in reports))

    def assert_rejected(self, source, candidate, status="fail"):
        reports = verify_path(source, candidate)
        self.assertFalse(candidate.verified, reports)
        self.assertIn(status, [r.status for r in reports], reports)
        return reports

    def test_safe_grammar_and_precedence(self):
        self.assertEqual(parse_expression("sqrt(3^2 + 4^2)"), 5)
        self.assertEqual(parse_expression("-2^2"), -4)
        self.assertEqual(parse_expression("1/2 + 0.5"), 1)
        for unsafe in ["__import__('os')", "sin(0)", "x.__class__", "[1]", "2**3", "1/0", "sqrt(-1)", "x(1)", "1e999", "2^999", "abs(1)"]:
            with self.subTest(unsafe=unsafe), self.assertRaises(InvalidMath):
                parse_expression(unsafe, ("x",))

    def test_linear_equation_transformations(self):
        source = facts("linear_equation", expression="2*x-8", relation="=")
        candidate = path(source, ["4"], "equation", ("equation", "2*x=8", {}), ("equation", "x=4", {}), ("answer", '["4"]', {}))
        self.assert_verified(source, candidate)

    def test_fact_expression_not_model_oracle_defines_answer(self):
        source = facts("linear_equation", expression="2*x-8", relation="=")
        candidate = path(source, ["5"], "equation", ("equation", "x=5", {"expression": "x-5", "expected": 5}))
        self.assert_rejected(source, candidate)

    def test_false_intermediate_cannot_hide_behind_correct_final_answer(self):
        source = facts("quadratic_equation", expression="x^2-4*x-5", relation="=")
        candidate = path(source, ["-1", "5"], "factorization", ("identity", "x^2-4*x-5=(x-2)^2-8", {}), ("answer", '["-1","5"]', {}))
        reports = self.assert_rejected(source, candidate)
        self.assertEqual(next(r.status for r in reports if r.target == "s0"), "fail")
        self.assertEqual(next(r.status for r in reports if r.kind == "final_answer"), "pass")

    def test_factorization_discriminant_and_roots(self):
        source = facts("quadratic_equation", expression="x^2-4*x-5", relation="=")
        self.assert_verified(source, path(source, ["5", "-1"], "factorization", ("identity", "x^2-4*x-5=(x-5)*(x+1)", {}), ("answer", '["-1","5"]', {})))
        self.assert_verified(source, path(source, ["-1", "5"], "quadratic_formula", ("discriminant", "(-4)^2-4*1*(-5)=36", {}), ("answer", '["-1","5"]', {})))
        self.assert_rejected(source, path(source, ["-1", "5"], "quadratic_formula", ("discriminant", "16-20=-4", {})))

    def test_inequality_closed_and_open_boundaries_and_negative_coefficient(self):
        source = facts("quadratic_inequality", expression="x^2-4*x-5", relation="<=")
        answer = {"intervals": [{"lower": "-1", "upper": "5", "lower_closed": True, "upper_closed": True}]}
        self.assert_verified(source, path(source, answer, "sign_chart", ("inequality", "(x-5)*(x+1)<=0", {}), ("answer", json.dumps(answer), {})))
        wrong = {"intervals": [{"lower": "-1", "upper": "5", "lower_closed": False, "upper_closed": False}]}
        self.assert_rejected(source, path(source, wrong, "sign_chart"))
        self.assert_rejected(source, path(source, answer, "sign_chart", ("inequality", "(x-5)*(x+1)<0", {})))
        negative = facts("quadratic_inequality", expression="-x^2+4*x+5", relation=">")
        self.assert_verified(negative, path(negative, wrong, "sign_chart"))

    def test_inequality_union_and_missing_roots(self):
        source = facts("quadratic_inequality", expression="x^2-1", relation=">")
        answer = {"intervals": [
            {"lower": None, "upper": "-1", "lower_closed": False, "upper_closed": False},
            {"lower": "1", "upper": None, "lower_closed": False, "upper_closed": False},
        ]}
        self.assert_verified(source, path(source, answer, "sign_chart"))
        source2 = facts("quadratic_equation", expression="x^2-1", relation="=")
        self.assert_rejected(source2, path(source2, ["1"], "quadratic_formula"))

    def test_vertex_and_coordinate_formulas(self):
        for source, answer, move in [
            (facts("vertex", expression="x^2-4*x-5"), ["2", "-9"], "vertex_formula"),
            (facts("distance", points=[[0, 0], [3, 4]]), "5", "distance_formula"),
            (facts("midpoint", points=[[1, 2], [5, 8]]), ["3", "5"], "midpoint_formula"),
            (facts("slope", points=[[1, 2], [5, 8]]), "3/2", "slope_formula"),
        ]:
            with self.subTest(kind=source.problem_type):
                self.assert_verified(source, path(source, answer, move))
        vertical = facts("slope", points=[[1, 2], [1, 8]])
        self.assert_rejected(vertical, path(vertical, "0", "slope_formula"), "unsupported")

    def test_closed_arithmetic_value_steps_for_set_and_point_answers(self):
        midpoint = facts("midpoint", points=[[-3, 5], [5, -1]])
        self.assert_verified(midpoint, path(midpoint, ["1", "2"], "midpoint_formula",
                                            ("value", "(-3+5)/2=1", {}), ("value", "(5+(-1))/2=2", {}), ("answer", '["1","2"]', {})))
        self.assert_rejected(midpoint, path(midpoint, ["1", "2"], "midpoint_formula", ("value", "(-3+5)/2=2", {})))
        linear = facts("linear_equation", expression="3*x+4-19", relation="=")
        self.assert_verified(linear, path(linear, ["5"], "equation", ("equation", "3*x=15", {}), ("value", "3*5+4=19", {})))
        # A variable or a bare number is still not a checkable value step for a solution-set answer.
        self.assert_rejected(linear, path(linear, ["5"], "equation", ("value", "x=5", {})), "unsupported")
        self.assert_rejected(linear, path(linear, ["5"], "equation", ("value", "5", {})), "unsupported")

    def test_explicit_geometry_premises_and_positive_sizes(self):
        source = facts("pythagorean", a=3, b=4, right_angle=True)
        self.assert_verified(source, path(source, "5", "pythagorean", ("premise", "right_angle", {}), ("value", "sqrt(3^2+4^2)=5", {})))
        for a, premise in [(3, False), (-3, True), (0, True)]:
            bad = facts("pythagorean", a=a, b=4, right_angle=premise)
            self.assert_rejected(bad, path(bad, "5", "pythagorean"))
        derived = source.facts[-1]
        source.facts[-1] = Fact(derived.id, derived.key, True, "derived", "looks right", SOURCE)
        self.assert_rejected(source, path(source, "5", "pythagorean"), "unsupported")
        similar = facts("similarity", known_length=4, scale_factor="3/2", similar=True)
        self.assert_verified(similar, path(similar, "6", "similarity"))
        false_similar = facts("similarity", known_length=4, scale_factor="3/2", similar=False)
        self.assert_rejected(false_similar, path(false_similar, "6", "similarity"))

    def test_all_solid_formulas_and_cone_consistency(self):
        cases = [
            ("prism_volume", {"base_area": 6, "height": 4}, "24"),
            ("cylinder_volume", {"radius": 3, "height": 4}, "36*pi"),
            ("cylinder_surface", {"radius": 3, "height": 4}, "42*pi"),
            ("cone_volume", {"radius": 3, "height": 4}, "12*pi"),
            ("cone_surface", {"radius": 3, "height": 4, "slant_height": 5}, "24*pi"),
            ("sphere_volume", {"radius": 3}, "36*pi"),
            ("sphere_surface", {"radius": 3}, "36*pi"),
        ]
        for kind, values, answer in cases:
            with self.subTest(kind=kind):
                source = facts(kind, **values)
                self.assert_verified(source, path(source, answer, kind))
        source = facts("cone_surface", radius=3, height=4, slant_height=6)
        self.assert_rejected(source, path(source, "27*pi", "cone_surface"))
        source = facts("sphere_volume", radius=-3)
        self.assert_rejected(source, path(source, "-36*pi", "sphere_volume"))

    def test_parameters_a_check_does_not_read_are_ignored_and_a_wrong_answer_parameter_still_fails(self):
        # live run I (2026-12-06): {"math": "right_angle"} on a premise check refused a correct path
        source = facts("pythagorean", a=3, b=4, right_angle=True)
        self.assert_verified(source, path(source, "5", "pythagorean", ("premise", "right_angle", {"math": "right_angle"}),
                                          ("value", "sqrt(3^2+4^2)=5", {"math": "3^2+4^2=25"})))
        self.assert_rejected(source, path(source, "5", "pythagorean", ("answer", "5", {"answer": "6"})))
        # the premise a check names in its parameters is checked against the facts like one written in the math
        self.assert_verified(source, path(source, "5", "pythagorean", ("premise", "c^2=3^2+4^2", {"right_angle": True}),
                                          ("value", "sqrt(3^2+4^2)=5", {})))
        false_premise = facts("pythagorean", a=3, b=4, right_angle=False)
        self.assert_rejected(false_premise, path(false_premise, "5", "pythagorean",
                                                 ("premise", "c^2=3^2+4^2", {"math": "right_angle"})))
        similar = facts("similarity", known_length=4, scale_factor="3/2", similar=True)
        self.assert_rejected(similar, path(similar, "6", "similarity", ("premise", "x:4=3:2", {"right_angle": True})))

    def test_a_premise_named_under_any_key_or_the_only_premise_of_the_problem(self):
        # live run K (2026-12-06): {"statement": "right_angle"} and a premise check naming nothing on a similarity
        # problem each cost an explore repair
        source = facts("pythagorean", a=2, b=3, right_angle=True)
        self.assert_verified(source, path(source, "sqrt(13)", "pythagorean",
                                          ("premise", "c^2=2^2+3^2", {"statement": "right_angle"}),
                                          ("value", "sqrt(2^2+3^2)=sqrt(13)", {})))
        similar = facts("similarity", known_length=7, scale_factor="2/3", similar=True)
        self.assert_verified(similar, path(similar, "14/3", "similarity", ("premise", "x/7=2/3", {}),
                                           ("value", "7*2/3=14/3", {})))
        not_similar = facts("similarity", known_length=7, scale_factor="2/3", similar=False)
        self.assert_rejected(not_similar, path(not_similar, "14/3", "similarity", ("premise", "x/7=2/3", {})))
        self.assert_rejected(source, path(source, "sqrt(13)", "pythagorean",
                                          ("premise", "c^2=2^2+3^2", {"statement": "similar"})))

    def test_unrelated_or_invented_check_sources_fail(self):
        source = facts("linear_equation", expression="2*x-8", relation="=", unrelated="42")
        candidate = path(source, ["4"], "equation")
        step = candidate.steps[0]
        for ids in [["f-unrelated"], ["invented"], []]:
            candidate.steps[0] = GeneratedStep(step.id, step.move, step.claim, step.math, [], [CheckSpec("answer", {}, ids)])
            self.assert_rejected(source, candidate)
        candidate = path(source, ["4"], "equation", ("identity", "1=1", {}))
        self.assert_rejected(source, candidate)

    def test_each_check_cites_what_it_uses_and_the_path_cites_every_required_fact(self):
        # live run L (2026-12-06): a value check citing the two legs alone cost an explore repair on a correct path
        source = facts("pythagorean", a=2, b=3, right_angle=True)
        legs, every = ["f-a", "f-b"], [f.id for f in source.facts]
        steps = [GeneratedStep("s1", "pythagorean", "식을 세운다.", "c^2=2^2+3^2", [],
                               [CheckSpec("premise", {"statement": "right_angle"}, every)]),
                 GeneratedStep("s2", "pythagorean", "계산한다.", "sqrt(2^2+3^2)=sqrt(13)", ["s1"],
                               [CheckSpec("value", {}, legs)])]
        self.assert_verified(source, GeneratedPath("p", "Test path", ["pythagorean"], steps, "sqrt(13)"))
        # a required fact no check cites still fails the path
        steps[0] = GeneratedStep("s1", "pythagorean", "식을 세운다.", "c^2=2^2+3^2", [], [CheckSpec("premise", {}, legs)])
        reports = self.assert_rejected(source, GeneratedPath("p", "Test path", ["pythagorean"], steps, "sqrt(13)"))
        self.assertIn("f-right_angle", next(r.evidence for r in reports if r.kind == "sources"))

    def test_unsupported_proof_and_missing_step_checks_never_pass(self):
        source = facts("pythagorean", a=3, b=4, right_angle=True)
        self.assert_rejected(source, path(source, "5", "pythagorean", ("proof", "By inspection triangles are congruent", {})), "unsupported")
        candidate = path(source, "5", "pythagorean")
        step = candidate.steps[0]
        candidate.steps[0] = GeneratedStep(step.id, step.move, step.claim, step.math, [], [])
        self.assert_rejected(source, candidate, "unsupported")
        source = facts("arbitrary_proof", expression="x")
        self.assert_rejected(source, path(source, "5", "check"), "unsupported")

    def test_wrong_step_claim_and_unsafe_step_are_rejected(self):
        source = facts("linear_equation", expression="x-4", relation="=")
        candidate = path(source, ["4"], "equation", ("equation", "x=4", {}))
        step = candidate.steps[0]
        candidate.steps[0] = GeneratedStep(step.id, step.move, "x=5", step.math, [], step.checks)
        self.assert_rejected(source, candidate)
        self.assert_rejected(source, path(source, ["4"], "equation", ("equation", "__import__('os')=4", {})))

    def test_variable_domain_restrictions_cannot_cancel_into_a_false_equation(self):
        source = facts("linear_equation", expression="x-4", relation="=")
        for math in ["1/(x-4)=1/(x-4)+x-4", "(x-4)^(-1)=(x-4)^(-1)+x-4", "sqrt(x-5)^2=-1"]:
            with self.subTest(math=math):
                self.assert_rejected(source, path(source, ["4"], "equation", ("equation", math, {})), "unsupported")

    def test_numerical_prose_cannot_hide_a_false_claim(self):
        source = facts("pythagorean", a=3, b=4, right_angle=True)
        candidate = path(source, "5", "pythagorean")
        step = candidate.steps[0]
        candidate.steps[0] = GeneratedStep(step.id, step.move, "The hypotenuse is 100", step.math, [], step.checks)
        self.assert_rejected(source, candidate, "unsupported")

    def test_a_digit_in_a_subscripted_name_is_no_numerical_claim(self):
        # 2022 수능 dogfood (2026-12-13): F_1, O_2 in a claim had to be paraphrased
        source = facts("pythagorean", a=3, b=4, right_angle=True)
        candidate = path(source, "5", "pythagorean")
        step = candidate.steps[0]
        candidate.steps[0] = GeneratedStep(step.id, step.move, "선분 F_1F_{2}의 길이를 구한다.", step.math, [], step.checks)
        self.assert_verified(source, candidate)

    def test_unknown_method_path_mismatch_and_dependency(self):
        source = facts("linear_equation", expression="x-4", relation="=")
        self.assert_rejected(source, path(source, ["4"], "invented"))
        candidate = path(source, ["4"], "equation")
        candidate.moves = ["check"]
        self.assert_rejected(source, candidate)
        candidate = path(source, ["4"], "equation")
        step = candidate.steps[0]
        candidate.steps[0] = GeneratedStep(step.id, step.move, step.claim, step.math, ["future"], step.checks)
        self.assert_rejected(source, candidate)
        self.assertTrue(all(set(moves) <= METHODS for moves in DOMAIN_METHODS.values()))

    def test_dependency_failure_is_explicit_and_clears_verified(self):
        source = facts("linear_equation", expression="x-4", relation="=")
        candidate = path(source, ["4"], "equation")
        candidate.verified = True
        unavailable = UnsupportedMath("SymPy dependency is unavailable")
        # Each catalog module binds _sympy by name, so the dependency is replaced where it is used.
        with patch("catalog_problem._sympy", side_effect=unavailable), \
                patch("catalog_checks._sympy", side_effect=unavailable):
            reports = self.assert_rejected(source, candidate, "unsupported")
        self.assertIn("SymPy", reports[0].evidence)


if __name__ == "__main__":
    unittest.main()
