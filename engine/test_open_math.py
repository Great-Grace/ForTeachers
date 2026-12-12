import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import (
    CheckSpec,
    ContractError,
    ExtractedFacts,
    GeneratedPath,
    GeneratedStep,
)
from open_checks import bounded, check_statement, same_answer
from open_math import OPEN_GRAMMAR, MathSyntaxError, parse_statement, to_latex
from open_stages import OpenStages
from open_verification import (
    LENGTH_LEARNED,
    LENGTH_OPEN,
    normalize_moves,
    point_names,
    unused_conditions,
    verify_open_path,
)


class GrammarTests(unittest.TestCase):
    def test_rejects_names_outside_the_whitelist(self):
        for text in ("__import__('os')", "abcd", "eval(1)", "a.b", "x" * 900):
            with self.assertRaises(MathSyntaxError, msg=text):
                parse_statement(text)

    def test_display_keeps_written_order_and_korean_notation(self):
        self.assertEqual(to_latex("(x+1)/3-(x-2)/4=1"), r"\frac{x + 1}{3} - \frac{x - 2}{4} = 1")
        self.assertEqual(to_latex("C(5,2)"), r"{}_{5}\mathrm{C}_{2}")
        # Natural and common logarithms keep their own names on display (log alone means base 10).
        self.assertEqual(to_latex("ln(x)=0"), r"\ln x = 0")
        self.assertEqual(to_latex("log(x)=2"), r"\log x = 2")
        # Textbook notation: simple arguments lose the sympy wrapper, compound ones keep their parentheses.
        self.assertEqual(to_latex("ln(x+1)"), r"\ln{\left(x + 1 \right)}")
        self.assertEqual(to_latex("sin(x)^2"), r"\sin^{2} {x}")
        self.assertEqual(to_latex("log(8,2)=3"), r"\log_{2}{8} = 3")
        self.assertEqual(to_latex("x^3/3*ln(x) - x^3/9"), r"\frac{x^{3}}{3} \ln x - \frac{x^{3}}{9}")
        self.assertEqual(to_latex("integrate(x^2*ln(x), x, 1, e)"), r"\int_{1}^{e} x^{2} \ln x\, dx")
        self.assertEqual(to_latex("y = (-3)*sqrt(3)/2"), r"y = \frac{-3 \sqrt{3}}{2}")
        self.assertEqual(to_latex("(-3)^2"), r"\left(-3\right)^{2}")
        self.assertEqual(to_latex("x*(-3)"), r"x \left(-3\right)")
        # -1 before a letter or a function is the sign alone; before a dot or a number the 1 stays (QA 2027 수능)
        self.assertEqual(to_latex("(-1)*pi/4"), r"\frac{-\pi}{4}")
        self.assertEqual(to_latex("y=(-1)*(x-5)/6"), r"y = \frac{-\left(x - 5\right)}{6}")
        self.assertEqual(to_latex("(-1)*cos(4*x)/4"), r"\frac{-\cos {4 x}}{4}")
        self.assertEqual(to_latex("(-1)^2"), r"\left(-1\right)^{2}")
        self.assertEqual(to_latex("-1<=x<3"), r"-1 \le x < 3")
        # Point names C and P are plain names unless a parenthesis follows; braces group like parentheses
        self.assertEqual(check_statement("C=P")[0], "open")
        self.assertEqual(check_statement("C(5,2)=10")[0], "pass")
        self.assertEqual(to_latex("2^{x-1}"), "2^{x - 1}")
        self.assertEqual(to_latex("diff(a*x^3+b,x)=3*a*x^2"), r"\frac{d}{d x} \left(a x^{3} + b\right) = 3 a x^{2}")
        # In a name like ax or pir the exponent belongs to the last letter; a/bc keeps bc together
        self.assertEqual(to_latex("y=ax^2+bx+c"), "y = a x^{2} + b x + c")
        self.assertEqual(to_latex("V=pir^2h/3"), r"V = \frac{\pi r^{2} h}{3}")
        self.assertEqual(to_latex("a/bc"), r"\frac{a}{b c}")
        self.assertEqual(parse_statement("ax^2=a*x^2").clauses[0].operands[0], parse_statement("a*x^2").clauses[0].operands[0])
        # An unevaluated exponent such as -1+0 must not break the too-large-exponent guard
        self.assertEqual(to_latex("x^(-1+0)"), "x^{-1 + 0}")
        with self.assertRaises(MathSyntaxError):
            parse_statement("2^2000")
        self.assertEqual(to_latex("log(8,2)=3"), r"\log_{2}{8} = 3")
        self.assertEqual(to_latex("-1<=x<3"), r"-1 \le x < 3")
        self.assertEqual(to_latex("1/n-1/(n+2)"), r"\frac{1}{n} - \frac{1}{n + 2}")
        self.assertEqual(to_latex("y^2=4px"), "y^{2} = 4 p x")
        self.assertEqual(to_latex("5, 6"), "5, 6")
        self.assertEqual(to_latex("sqrt((3-0)^2)"), r"\sqrt{\left(3 - 0\right)^{2}}")


class CoordinateListTests(unittest.TestCase):
    def test_a_coordinate_list_is_never_multiplied(self):
        # sympy crashed with AttributeError on these instead of a syntax error (2026 수능 기하 30, 2026-12-08)
        for text in ("AB=2(1,2)", "(1,2)(3,4)", "2A(1, 2, 3)", "(1,2)/2", "(1,2)^2"):
            with self.subTest(text=text), self.assertRaises(MathSyntaxError):
                parse_statement(text)

    def test_a_capital_letter_before_a_coordinate_list_names_a_point(self):
        # 2022 수능 dogfood (2026-12-13): $A(0, 0, 0)$ was refused by the CAS check and only A=(0, 0, 0) passed
        from open_checks import check_statement
        for text in ("A(0, 0, 0)", "M(1/2, 3)", "N(50, 10^2)", "A(1, 2)=B(1, 2)"):
            with self.subTest(text=text):
                self.assertEqual(check_statement(text)[0], "open")
        self.assertEqual(to_latex("C(0, 4, 0)"), "C(0, 4, 0)")
        self.assertEqual(check_statement("C(5, 2)=10")[0], "pass")  # two numbers after C stay a combination


class EventChainTests(unittest.TestCase):
    def test_a_probability_of_a_chained_event_reads_and_prints_as_written(self):
        self.assertEqual(to_latex("P(2<=Y<=5)=0.5"), r"P(2 \leq Y \leq 5) = 0.5")
        self.assertEqual(to_latex("P(X<=8)"), r"P(X \leq 8)")
        from open_checks import check_statement
        self.assertEqual(check_statement("P(0<=Z<=1.5)=0.4332")[0], "open")
        self.assertEqual(check_statement("P(1<X<=3)+P(X>3)=1")[0], "open")


class GreekSubscriptTests(unittest.TestCase):
    def test_a_greek_letter_takes_a_subscript(self):
        self.assertEqual(to_latex("θ_1+theta_2=π"), r"\theta_{1} + \theta_{2} = \pi")
        self.assertEqual(to_latex("cos(alpha_n)"), r"\cos {\alpha_{n}}")

    def test_a_rule_given_by_cases_reads(self):
        text = "a_{n+1}=2*a_n and a_n<7 or a_{n+1}=a_n-7 and a_n>=7"
        self.assertEqual(len(parse_statement(text).clauses), 4)
        self.assertIn(text, OPEN_GRAMMAR)

    def test_a_point_given_its_coordinates_still_reads(self):
        self.assertEqual(str(parse_statement("P=(1,2)").clauses[0].operands[1]), "(1, 2)")


class PrimedNameTests(unittest.TestCase):
    def test_a_primed_point_is_a_name_and_a_primed_function_is_a_derivative(self):
        self.assertEqual(to_latex("PF'=10-PF"), "PF' = 10 - P F")
        self.assertEqual(to_latex("F'=1"), "F' = 1")
        self.assertEqual(str(parse_statement("f'(x)=2*x").clauses[0].operands[0]), "f_prime1(x)")


class DisplayExponentTests(unittest.TestCase):
    def test_a_display_node_inside_an_exponent_does_not_break_the_parse(self):
        """x^(1/ln(2)) once ended in RecursionError inside the exponent size check and lost a verified draft."""
        for formula in ("x^(1/ln(2))", "e^(-4/3*ln(2))", "2^(ln(3)+1)"):
            self.assertEqual(len(parse_statement(formula, evaluate=False).clauses), 1, formula)


class ChoiceAnswerTests(unittest.TestCase):
    def test_a_bare_choice_number_matches_the_labelled_choice_of_a_statement_problem(self):
        from open_checks import same_answer
        self.assertIs(same_answer("5", "⑤ ㄱ, ㄴ, ㄷ"), True)
        self.assertIs(same_answer("⑤ ㄱ, ㄴ, ㄷ", "5번"), True)
        self.assertIs(same_answer("4", "⑤ ㄱ, ㄴ, ㄷ"), False)

    def test_several_correct_choices_compare_as_a_set(self):
        from open_checks import same_answer
        self.assertIs(same_answer("②, ④", "④, ②"), True)
        self.assertIs(same_answer("② ④", "②, ④"), True)
        self.assertIs(same_answer("②, ④", "②"), False)

    def test_a_choice_with_its_value_matches_the_value_alone(self):
        from open_checks import same_answer
        self.assertIs(same_answer("③ x=-2", "x=-2"), True)
        self.assertIs(same_answer("-2", "③ (x=-2)"), True)
        self.assertIs(same_answer("③ x=-2", "x=3"), False)
        self.assertIs(same_answer("③ x=-2", "③"), True)
        self.assertIs(same_answer("③ x=-2", "④ x=-2"), False)

    def test_without_statement_labels_a_bare_number_is_a_value_not_a_choice(self):
        from open_checks import same_answer
        self.assertIsNone(same_answer("5", "⑤"))
        self.assertIs(same_answer("⑤", "⑤"), True)


class FactorialEqualsTests(unittest.TestCase):
    def test_a_factorial_before_an_equals_sign_is_not_a_not_equal(self):
        from open_checks import check_statement
        self.assertEqual(check_statement("5!/3!=120/6=20", "identity")[0], "pass")
        self.assertEqual(check_statement("4!=24", "identity")[0], "pass")
        self.assertEqual(check_statement("4!=25", "identity")[0], "fail")

    def test_not_equal_keeps_its_meaning_after_a_letter_a_call_or_a_space(self):
        from open_checks import check_statement
        self.assertEqual(check_statement("2+2 != 5", "identity")[0], "pass")
        self.assertEqual(check_statement("2+2 != 4", "identity")[0], "fail")
        for formula in ("x!=2", "x≠2", "f(x)!=0", "x != 2"):
            self.assertEqual([c.ops for c in parse_statement(formula, evaluate=False).clauses], [("!=",)], formula)
        self.assertEqual([c.ops for c in parse_statement("(n-1)!=6", evaluate=False).clauses], [("=",)])


class CheckTests(unittest.TestCase):
    def test_closed_relations_across_the_curriculum(self):
        for text in ("3^2-4*2*(-2)=25", "integrate(x^2,x,0,3)=9", "limit(sin(x)/x,x,0)=1", "sum(k^2,k,1,10)=385",
                     "C(5,2)=10", "P(5,2)=20", "H(3,2)=6", "log(8,2)=3", "i^2=-1", "sqrt(2)<1.5"):
            self.assertEqual(check_statement(text)[0], "pass", text)
        self.assertEqual(check_statement("3^2-4*2*(-2)=24")[0], "fail")
        self.assertEqual(check_statement("2x=8")[0], "open")

    def test_identities(self):
        self.assertEqual(check_statement("diff(x^3,x)=3x^2", "identity")[0], "pass")
        self.assertEqual(check_statement("(x+1)^2=x^2+2x+1", "identity")[0], "pass")
        self.assertEqual(check_statement("diff(x^3,x)=3x", "identity")[0], "fail")

    def test_answers_compare_by_meaning(self):
        self.assertTrue(same_answer("x=2 or x=3", "[3, 2]"))
        self.assertTrue(same_answer("x<-1 or x>3", "x>3 or x<-1"))
        self.assertTrue(same_answer("x=i or x=-i", "x^2=-1"))
        self.assertTrue(same_answer("(3, 7/2)", "[3, 3.5]"))
        # A labelled point is that point (a MiniMax crosscheck wrote M(5/2, 9/2) for mid-H, 2026-10-21)
        self.assertTrue(same_answer("(5/2, 9/2)", "M(5/2, 9/2)"))
        self.assertTrue(same_answer("(5/2, 9/2)", "((5/2, 9/2))"))  # a crosscheck wrote the point in double parentheses
        self.assertTrue(same_answer("P_1(1, 2)", "\\left(1, 2\\right)"))
        self.assertFalse(same_answer("(5/2, 9/2)", "M(9/2, 5/2)"))
        # Systems in several variables: transforms keep the solution set, and a tuple answer reads the variables
        # in alphabetical order
        self.assertTrue(same_answer("x+y=5 and x-y=1", "2x=6 and x-y=1"))
        self.assertFalse(same_answer("x+y=5 and x-y=1", "2x=7 and x-y=1"))
        self.assertTrue(same_answer("x^2+y^2=25 and y=x+1", "x=3 and y=4 or x=-4 and y=-3"))
        self.assertTrue(same_answer("(3, 2)", "x=3 and y=2"))
        self.assertTrue(same_answer("x=3, y=2", "(3, 2)"))
        self.assertFalse(same_answer("(2, 3)", "x=3 and y=2"))
        self.assertTrue(same_answer("[(3, 4), (-4, -3)]", "x=-4 and y=-3 or x=3 and y=4"))

    def test_choice_answers_compare_by_number_or_bogi_labels(self):
        self.assertTrue(same_answer("③", "③"))
        self.assertTrue(same_answer("ㄱ, ㄴ (③)", "③"))
        self.assertFalse(same_answer("ㄱ, ㄴ (③)", "④"))
        self.assertTrue(same_answer("ㄴ, ㄱ", "ㄱ과 ㄴ"))
        self.assertFalse(same_answer("ㄱ, ㄷ", "ㄱ, ㄴ"))
        self.assertIsNone(same_answer("③", "7"))  # a choice number against a value needs the choices
        self.assertTrue(same_answer("x=2", "2"))  # values still compare as math
        # Function answers are equal for every value of the variable, not undecided-so-different
        self.assertTrue(same_answer("5-4*cos(theta)", "-4cos(theta)+5"))
        self.assertFalse(same_answer("x^2", "x^3"))
        self.assertFalse(same_answer("(3, 7/2)", "(7/2, 3)"))
        self.assertFalse(same_answer("14/3", "4.6667"))

    def test_bounded_runs_in_a_child_process(self):
        self.assertEqual(bounded([["check", ["2+2=4"]], ["same_answer", ["x=1", "1"]]]), [["pass", ""], True])


def facts(condition="2x+3=11"):
    source = {"document_hash": "h", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}
    return ExtractedFacts.from_dict({"problem_type": "open", "goal": "solve", "unknowns": [], "multiple_problems": False,
                                     "facts": [{"id": "f1", "key": "condition", "value": condition,
                                                "origin": "explicit_text", "evidence": condition, "source": source}]})


def path(steps, answer="x=4", cites=("f1",)):
    built = [GeneratedStep(f"s{i}", "solve", "claim", math, [], [CheckSpec(kind, {}, list(cites))])
             for i, (math, kind) in enumerate(steps)]
    return GeneratedPath("p", "path", ["solve"], built, answer)


def several_facts(*conditions):
    source = {"document_hash": "h", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}
    return ExtractedFacts.from_dict({"problem_type": "open", "goal": "pick", "unknowns": [], "multiple_problems": False,
                                     "facts": [{"id": f"f{i}", "key": "condition", "value": condition,
                                                "origin": "explicit_text", "evidence": condition, "source": source}
                                               for i, condition in enumerate(conditions, 1)]})


class OpenPathTests(unittest.TestCase):
    def test_a_problem_giving_several_equations_is_solved_one_equation_at_a_time(self):
        # Which of the given equations has the smallest solution (QA 2026-11-24): the path solves each equation in
        # turn, so a step that starts on the next equation follows from that equation, not from the step before.
        given = several_facts("2x+3=11", "3x-1=5", "x+7=2")
        steps = [("2x=8", "transform"), ("x=4", "transform"), ("3x=6", "transform"), ("x=2", "transform"),
                 ("x=-5", "transform")]
        reports, level = verify_open_path(given, path(steps, "③ x=-5", cites=("f1", "f2", "f3")), "③")
        self.assertEqual(level, "cross_checked", reports)

    def test_a_wrong_step_still_fails_when_several_equations_are_given(self):
        given = several_facts("2x+3=11", "3x-1=5")
        reports, level = verify_open_path(given, path([("2x=8", "transform"), ("x=3", "transform")], "x=3"), "x=3")
        self.assertEqual(level, "contradiction", reports)

    def test_the_given_relations_no_step_cites_are_named(self):
        # Given: a condition joined to the question and read as an identity, so the path never uses the other two
        # conditions, and the independent solution agrees on the same wrong reading (hard-set eval, 2026-11-26)
        given = several_facts("x > 0", "y = 2x", "x + y = x + y")
        wrong = path([("(x+y)-(x+y)=0", "identity")], "0", cites=("f3",))
        # When / Then: both unused relations are named; the verifier itself does not fail the path (the explore
        # stage asks for a re-read, and a release with one goes to the teacher)
        self.assertEqual([fact.id for fact in unused_conditions(given, wrong)], ["f1", "f2"])
        self.assertEqual(unused_conditions(given, path([("(x+y)-(x+y)=0", "identity")], "0",
                                                       cites=("f1", "f2", "f3"))), [])
        self.assertEqual(unused_conditions(given, path([("", "reasoning")], "proof", cites=("f3",))), [])

    def test_background_facts_without_a_relation_may_go_uncited(self):
        # "f(x) is defined on all real numbers" and a bare "=" split from its expression are not conditions to use
        given = several_facts("2x+3=11", "f(x) is defined on all real numbers", "=")
        self.assertEqual(unused_conditions(given, path([("2x=8", "transform"), ("x=4", "transform")])), [])

    def test_cross_checked_when_steps_hold_and_answers_agree(self):
        reports, level = verify_open_path(facts(), path([("2x=8", "transform"), ("x=4", "transform")]), "4")
        self.assertEqual(level, "cross_checked", reports)

    def test_one_slow_check_does_not_time_the_whole_batch_out(self):
        import open_verification
        real = open_verification.bounded

        def slow_batch(jobs, timeout=20.0):
            if len(jobs) > 1:
                return None  # the batch as a whole ran out of time
            if jobs[0][0] == "same_answer":
                return None  # this one check is the slow one
            return real(jobs, timeout)

        with mock.patch.object(open_verification, "bounded", slow_batch):
            reports, level = verify_open_path(facts(), path([("2x=8", "transform"), ("x=4", "transform")]), "4")
        timed_out = [(r.kind, r.status) for r in reports if r.evidence == "Check timed out"]
        self.assertEqual(timed_out, [("independent_answer", "unsupported")], reports)
        self.assertTrue(any(r.kind == "transform" and r.status == "pass" for r in reports), reports)
        self.assertNotEqual(level, "contradiction")

    def test_an_equation_labelled_identity_passes_as_a_transform(self):
        # Models keep labelling the equation of a step as identity; it passes when it keeps the previous step's solutions
        reports, level = verify_open_path(facts(), path([("2x=8", "identity"), ("x=4", "identity")]), "4")
        self.assertEqual(level, "cross_checked", reports)
        self.assertEqual([(r.kind, r.status) for r in reports if r.target == "s0"], [("transform", "pass")])
        # and still fails when it does not
        _, level = verify_open_path(facts(), path([("2x=7", "identity")]), "4")
        self.assertEqual(level, "contradiction")

    def test_a_value_assignment_labelled_identity_is_unsupported_not_false(self):
        reports, level = verify_open_path(facts("r=3"), path([("S=48*pi", "identity")], "48*pi"), "48pi")
        self.assertNotEqual(level, "contradiction", reports)
        self.assertEqual([(r.kind, r.status) for r in reports if r.target == "s0"], [("identity", "unsupported")])
        # an equation that is not an assignment still fails as an identity
        _, level = verify_open_path(facts("r=3"), path([("2*r=7", "identity")], "7"), "7")
        self.assertEqual(level, "contradiction")

    def test_a_named_value_or_an_agreeing_number_chain_labelled_identity_is_unsupported(self):
        # 5 of 9 explore rejections on 2026-10-22 were segment lengths and expectations labelled identity
        for math in ("AB=sqrt(13)", "AB^2=2^2+3^2=13", "E(2X+1)=2*14+1=29", "OM=sqrt(13^2-12^2)=sqrt(25)=5"):
            reports, level = verify_open_path(facts("r=3"), path([(math, "identity")], "13"), "13")
            self.assertEqual([(r.kind, r.status) for r in reports if r.target == "s0"], [("identity", "unsupported")], math)
        # a slip inside the chain still fails
        _, level = verify_open_path(facts("r=3"), path([("AB^2=2^2+3^2=14", "identity")], "14"), "14")
        self.assertEqual(level, "contradiction")

    def test_a_length_worked_out_from_other_lengths_labelled_identity_is_unsupported(self):
        # live run I (2026-12-06): both cost an explore repair as false identities, the second also as a primed name
        for math in ("AB=2*AM=2*4=8", "PF'=10-PF=10-3=7", "AB=2*AM=8"):
            reports, level = verify_open_path(facts("r=3"), path([(math, "identity")], "8"), "8")
            self.assertEqual([(r.kind, r.status) for r in reports if r.target == "s0"], [("identity", "unsupported")], math)
        # the numbers are still compared, and letters other than point names are still algebra
        for math in ("PQ^2=OQ^2-OP^2", "AB/2=24/2=12, CD/2=10/2=5", "CH^2=AC^2-AH^2"):
            reports, _ = verify_open_path(facts("r=3"), path([(math, "identity")], "8"), "8")
            self.assertEqual([(r.kind, r.status) for r in reports if r.target == "s0"], [("identity", "unsupported")], math)
        for math in ("AB=2*AM=2*4=9", "x=2*y=2*3=6", "AB/2=24/2=13", "3*x+4*y=25"):
            _, level = verify_open_path(facts("r=3"), path([(math, "identity")], "9"), "9")
            self.assertEqual(level, "contradiction", math)


    def test_lengths_of_the_figure_are_decided_against_the_lengths_given_and_found(self):
        # ADR-016 B1: AB is one length (AB = BA); the problem's lengths and the steps' found lengths are substituted
        given = several_facts("BA=24", "OA=13", "M은 현 AB의 중점")
        steps = [("AM=AB/2=12", "identity"), ("OM^2=OA^2-AM^2=25", "identity"), ("OM=5", "identity"),
                 ("AB=2*AM", "identity")]
        reports, level = verify_open_path(given, path(steps, "5"), "5")
        self.assertNotEqual(level, "contradiction", reports)
        verdicts = {r.target: (r.status, r.evidence) for r in reports if r.kind == "identity"}
        self.assertEqual(verdicts["s0"], ("unsupported", LENGTH_LEARNED), reports)
        self.assertEqual(verdicts["s1"], ("unsupported", LENGTH_LEARNED))
        self.assertEqual(verdicts["s2"][0], "pass")
        self.assertEqual(verdicts["s3"][0], "pass")
        # a slip fails whatever the step is labelled
        for kind in ("identity", "reasoning"):
            reports, level = verify_open_path(given, path([("AM=AB/2=13", kind)], "13"), "13")
            self.assertEqual(level, "contradiction", (kind, reports))
        # a relation whose lengths are not all fixed stays unchecked
        reports, level = verify_open_path(given, path([("PQ^2=OQ^2-OP^2", "identity")], "5"), "5")
        self.assertEqual([(r.status, r.evidence) for r in reports if r.target == "s0" and r.kind == "identity"],
                         [("unsupported", LENGTH_OPEN)])

    def test_a_length_relation_the_drawn_figure_does_not_bear_out_is_noted_for_review(self):
        from open_verification import figure_length_notes
        coords = {"A": (0.0, 0.0), "B": (4.0, 0.0), "C": (0.0, 3.0)}
        steps = [("BC^2=AB^2+AC^2=25", "identity"), ("BC=5", "identity"), ("AB=5", "identity"), ("x=2", "transform")]
        notes = figure_length_notes(coords, path(steps, "5"))
        self.assertEqual([note["step"] for note in notes], ["s2"])
        self.assertIn("≠", notes[0]["figure"])
        # a length to a point the figure does not draw is not measured
        self.assertEqual(figure_length_notes(coords, path([("AD=7", "identity")], "7")), [])

    def test_point_names_come_from_the_problem(self):
        given = several_facts("삼각형 ABC에서 AB=6, BC=8, 각 B는 직각")
        self.assertEqual(point_names(given), {"A", "B", "C"})
        reports, level = verify_open_path(given, path([("AC^2=AB^2+BC^2=100", "identity"), ("AC=10", "identity")],
                                                      "10"), "10")
        self.assertNotEqual(level, "contradiction", reports)
        self.assertEqual([r.status for r in reports if r.target == "s1" and r.kind == "identity"], ["pass"])

    def test_a_timed_out_check_is_unsupported_for_every_owner_shape(self):
        # identity owners carry the step's math as a third field; the timeout branch must still unpack them
        from unittest import mock
        with mock.patch("open_verification.bounded", return_value=None):
            reports, level = verify_open_path(facts("x=4"), path([("x^2=16", "identity"), ("x=4", "transform")]), "4")
        self.assertEqual({r.evidence for r in reports}, {"Check timed out"})
        self.assertEqual(level, "needs_review")
    def test_an_identity_step_does_not_become_the_relation_being_solved(self):
        condition = "x^2-4x+4<=0"
        steps = [("x^2-4*x+4=(x-2)^2", "identity"), ("(x-2)^2<=0", "transform"), ("x=2", "transform")]
        reports, level = verify_open_path(facts(condition), path(steps, "2"), "2")
        self.assertEqual(level, "cross_checked", reports)

    def test_a_catalog_expression_and_relation_fact_seed_the_first_transform_check(self):
        source = {"document_hash": "h", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}
        split = ExtractedFacts.from_dict({"problem_type": "linear_equation", "goal": "solve", "unknowns": [],
                                          "multiple_problems": False, "facts": [
            {"id": "f1", "key": "expression", "value": "(x+1)/3-(x-2)/4-1", "origin": "explicit_text", "evidence": "e", "source": source},
            {"id": "f2", "key": "relation", "value": "=", "origin": "explicit_text", "evidence": "=", "source": source}]})
        reports, level = verify_open_path(split, path([("4*(x+1)-3*(x-2)=12", "transform"), ("x=2", "transform")], "2"), "2")
        self.assertEqual(level, "cross_checked", reports)
        self.assertEqual([(r.kind, r.status) for r in reports if r.target == "s0"], [("transform", "pass")])

    def test_contradiction_on_a_false_transform(self):
        _, level = verify_open_path(facts(), path([("2x=7", "transform")]), "4")
        self.assertEqual(level, "contradiction")

    def test_contradiction_when_independent_answer_disagrees(self):
        _, level = verify_open_path(facts(), path([("x=4", "reasoning")], "5"), "4")
        self.assertEqual(level, "contradiction")

    def test_contradiction_when_both_solvers_keep_an_extraneous_root(self):
        # Given: x=1 zeroes the denominators of the problem's own equation, though both solvers agree on it
        condition = "x/(x-1)=1/(x-1)+2"
        reports, level = verify_open_path(facts(condition), path([("x=1", "reasoning")], "x=1"), "x=1")
        self.assertEqual(level, "contradiction")
        self.assertTrue(any(r.kind == "domain" and r.status == "fail" for r in reports))
        # The true root passes, and an answer that is not a value of x is not judged
        reports, level = verify_open_path(facts(condition), path([("x=2", "reasoning")], "x=2"), "x=2")
        self.assertTrue(any(r.kind == "domain" and r.status == "pass" for r in reports))
        reports, _ = verify_open_path(facts("1/(x-2)=1"), path([("", "reasoning")], "2"), "2")
        self.assertFalse(any(r.kind == "domain" for r in reports))

    def test_needs_review_without_independent_answer(self):
        _, level = verify_open_path(facts(), path([("", "reasoning")], "proof"), None)
        self.assertEqual(level, "needs_review")

    def test_moves_are_derived_from_steps(self):
        output = normalize_moves({"paths": [{"moves": ["x"], "steps": [{"move": "a"}, {"move": "b"}, {"move": "a"}]}]})
        self.assertEqual(output["paths"][0]["moves"], ["a", "b"])

    def test_open_moves_resolve_to_catalog_ids_and_unknown_ones_become_routine(self):
        from method_names import open_move_vocabulary
        output = normalize_moves({"paths": [{"moves": ["x"], "steps": [
            {"move": "vieta_relations"}, {"move": " 판별식 "}, {"move": "solve_by_inspection"}, {"move": "check"},
            {"move": ""}, {"move": 3}]}]}, open_move_vocabulary())
        steps = [s["move"] for s in output["paths"][0]["steps"]]
        # a catalog id stays, a Korean catalog name is resolved, an invented move is routine_calculation, a math-v1
        # catalog move is known, and a non-string move is left for the contract check to reject
        self.assertEqual(steps, ["vieta_relations", "discriminant", "routine_calculation", "check",
                                 "routine_calculation", 3])
        self.assertEqual(output["paths"][0]["moves"], ["x"])  # a non-string move: bookkeeping stays as sent


class NotationTests(unittest.TestCase):
    def test_open_outcomes(self):
        for text in ("b_2=3", "x_1+x_2=4", "a_n=2*n+1", "S_10=55", "f'(1)=5", "f'(x)=4*x^3+2*b*x", "q''(a)=0",
                     "g'(0)=a", "|x-1|<3", "2f'(1)=4"):
            with self.subTest(text=text):
                self.assertEqual(check_statement(text, "closed")[0], "open")

    def test_absolute_value_closed(self):
        self.assertEqual(check_statement("|-3|=3")[0], "pass")
        self.assertEqual(check_statement("|-3|=2")[0], "fail")
        self.assertEqual(check_statement("2|-3|=6")[0], "pass")

    def test_malformed_notation_is_syntax(self):
        for text in ("x'", "a_", "x'+1", "a_nx=1", "||x||=1", "|x"):
            with self.subTest(text=text):
                self.assertEqual(check_statement(text)[0], "syntax")

    def test_latex(self):
        self.assertEqual(to_latex("b_2=3"), "b_{2} = 3")
        self.assertEqual(to_latex("a_n=2n+1"), "a_{n} = 2 n + 1")
        self.assertEqual(to_latex("f'(x)=1"), "f'(x) = 1")
        self.assertEqual(to_latex("f''(a)=0"), "f''(a) = 0")
        self.assertNotIn("prime", to_latex("f'(x)=4*x^3"))
        self.assertIn(r"\left|", to_latex("|x-1|<3"))

    def test_function_values_are_functions_not_products(self):
        # f(0)=c once parsed as f*0=c, i.e. 0=c, and displayed as "f 0 = c".
        self.assertEqual(to_latex("f(0)=c"), "f(0) = c")
        self.assertEqual(to_latex("g(x)=f(x)+1"), "g(x) = f(x) + 1")
        self.assertEqual(to_latex("P(1)=3"), "P(1) = 3")
        self.assertEqual(to_latex("P(5,2)=20"), r"{}_{5}\mathrm{P}_{2} = 20")
        self.assertEqual(to_latex("x(2x+b)"), r"x \left(2 x + b\right)")
        # A power of a function value once raised TypeError in the printer and discarded a verified draft.
        self.assertEqual(to_latex("f(x)^2+1"), r"\left\{f(x)\right\}^{2} + 1")
        self.assertIn(r"\ln", to_latex("e^ln(3)=3"))
        for text in ("f(0)=c", "f(x)=2x^2-x", "P(1)=3", "h(2)=f(2)+g(2)"):
            with self.subTest(text=text):
                self.assertEqual(check_statement(text, "closed")[0], "open")
        self.assertEqual(check_statement("C(5,2)=10")[0], "pass")
        self.assertEqual(check_statement("C(5)=10")[0], "syntax")

    def test_a_fraction_times_a_factor_reads_left_to_right(self):
        self.assertEqual(to_latex("1/3*pi*3^2*4=12pi"), r"\frac{1}{3} \pi \cdot 3^{2} \cdot 4 = 12 \pi")
        self.assertEqual(check_statement("1/3*pi*3^2*4=12pi")[0], "pass")
        self.assertEqual(check_statement("6/2*3=9")[0], "pass")
        self.assertEqual(to_latex("x/2"), r"\frac{x}{2}")

    def test_written_products_show_a_dot_before_numbers(self):
        self.assertEqual(to_latex("2*0^2+b*0+c=0"), r"2 \cdot 0^{2} + b \cdot 0 + c = 0")
        self.assertEqual(to_latex("x^2*3"), r"x^{2} \cdot 3")
        self.assertEqual(to_latex("2x+3(x+1)"), r"2 x + 3 \left(x + 1\right)")
        self.assertEqual(to_latex("a*b"), "a b")

    def test_an_english_sentence_word_between_formulas_is_a_separator(self):
        # A right-triangle explanation wrote "x>0, so x=12"; the word printed as the product s*o, "s o x = 12".
        self.assertEqual(to_latex("x^2=144, 12^2=144, x>0, so x=12"),
                         "x^{2} = 144, 12^{2} = 144, x > 0, x = 12")
        self.assertEqual(to_latex("c^2=13, c>0, so c=sqrt(13)"), r"c^{2} = 13, c > 0, c = \sqrt{13}")
        self.assertEqual(to_latex("x^2=144, so x=12, so x>0"), "x^{2} = 144, x = 12, x > 0")
        self.assertNotIn(" s o ", to_latex("x^2=144, so x=12"))
        # The reading does not change what is checked.
        self.assertEqual(len(parse_statement("x^2=144, so x=12").clauses), 2)

    def test_a_written_dot_product_keeps_its_dot(self):
        # A vector explanation wrote a·p - a·b, printed as "a p - a b": the dot product was lost (2026-10-30).
        self.assertEqual(to_latex("a·p - a·b = 6"), r"a \cdot p - a \cdot b = 6")
        self.assertEqual(to_latex("2·(x+1)"), r"2 \cdot \left(x + 1\right)")
        # Display-only: the check reads the same product it read before.
        self.assertEqual(str(parse_statement("a·b").clauses[0].operands[0]), "a*b")
        self.assertEqual(check_statement("a·b=3", "closed")[0], "open")

    def test_vectors_have_arrows_and_a_dot_product(self):
        self.assertEqual(to_latex("vec(a)·vec(b)"), r"\vec{a} \cdot \vec{b}")
        self.assertEqual(to_latex("dot(vec(a),vec(b))=0"), r"\vec{a} \cdot \vec{b} = 0")
        self.assertEqual(to_latex("vec(AB)+vec(BC)=vec(AC)"),
                         r"\overrightarrow{AB} + \overrightarrow{BC} = \overrightarrow{AC}")
        self.assertEqual(to_latex("a·b"), r"a \cdot b")  # a plain dot is still a dot
        # vec() is display only: the check sees the letters it saw before, so the level of checking is unchanged.
        self.assertEqual(check_statement("vec(a)·vec(b)=0", "closed")[0], "open")
        self.assertEqual(str(parse_statement("vec(a)·vec(b)").clauses[0].operands[0]), "a*b")

    def test_ratios_bare_functions_and_expression_subscripts(self):
        self.assertEqual(to_latex("x:7=2:3"), "x : 7 = 2 : 3")
        self.assertEqual(check_statement("x:7=2:3", "closed")[0], "open")
        self.assertEqual(check_statement("ln e=1")[0], "pass")
        self.assertEqual(check_statement("log 100=3")[0], "fail")
        self.assertEqual(check_statement("u=ln x", "closed")[0], "open")
        for ambiguous in ("sin 2x", "ln x^2", "ln(x) + sin 2x"):
            with self.subTest(text=ambiguous):
                self.assertEqual(check_statement(ambiguous)[0], "syntax")
        self.assertEqual(to_latex("b_n=b_{n-1}+a_n"), "b_{n} = b_{n-1} + a_{n}")
        self.assertEqual(check_statement("a_{n+1}=2a_n", "closed")[0], "open")

    def test_narration_latex_is_checked_through_conversion(self):
        from open_stages import checkable
        self.assertEqual(checkable("x=2"), "x=2")
        self.assertEqual(check_statement(checkable(r"\frac{1}{2}+\frac{1}{3}=\frac{5}{6}"))[0], "pass")
        self.assertEqual(check_statement(checkable(r"\frac{1}{2}+\frac{1}{3}=1"))[0], "fail")
        self.assertEqual(check_statement(checkable(r"-3\cdot(-1)=3"))[0], "pass")
        self.assertEqual(check_statement(checkable(r"x\ge 0"), "closed")[0], "open")
        self.assertEqual(check_statement(checkable(r"x\to\infty"))[0], "syntax")
        self.assertEqual(checkable(r"t\ge0"), "t>=0")  # a command followed directly by a digit
        self.assertEqual(check_statement(checkable(r"\sqrt{2}\approx1.41"))[0], "pass")

    def test_approximate_values_and_probability_events(self):
        self.assertEqual(check_statement("log(3,2)~=0.48/0.30~=8/5")[0], "pass")
        self.assertEqual(check_statement("log(3,2)~=2.5")[0], "fail")
        self.assertEqual(check_statement("log(3,2)=0.48/0.30")[0], "fail")  # = stays exact
        self.assertEqual(check_statement("pi≈3.14")[0], "pass")
        self.assertEqual(to_latex("x~=3"), r"x \approx 3")
        self.assertEqual(to_latex("P(X<=8)=P(X>=20)"), r"P(X \leq 8) = P(X \geq 20)")
        self.assertEqual(check_statement("P(X=2)=1/4", "closed")[0], "open")

    def test_grammar_mentions_new_forms(self):
        from open_stages import NARRATION_MATH
        self.assertIn("f'(x)", NARRATION_MATH)
        self.assertIn("a_n", NARRATION_MATH)


class NarrationMathTests(unittest.TestCase):
    PATH = GeneratedPath("p", "path", ["solve"], [GeneratedStep("s1", "solve", "claim", "2x=8", [], [])], "x=4")

    def narrate(self, text):
        return OpenStages._narration({"steps": [{"source_step_id": "s1", "explanation": text}]}, self.PATH,
                                     "2x+3=11")

    def test_true_formulas_in_dollars_pass(self):
        self.assertEqual(len(self.narrate("양변에서 3을 빼면 $11-3=8$이므로 $2x=8$입니다.")), 1)

    def test_false_formula_is_rejected_with_detail(self):
        with self.assertRaises(ContractError) as caught:
            self.narrate("양변에서 3을 빼면 $11-3=9$입니다.")
        self.assertIn("false formula", caught.exception.details[0])

    def test_formula_symbols_outside_dollars_are_rejected(self):
        with self.assertRaises(ContractError):
            self.narrate("2x = 8 이 됩니다.")


class NegatedTermTests(unittest.TestCase):
    """(a-b)-(-b) printed as (a - b) - - b (2022 CSAT review, 2026-12-13)."""

    def test_a_negative_term_after_a_minus_keeps_its_parentheses(self):
        self.assertEqual(to_latex("(a-b)-(-b)=a"), r"\left(a - b\right) - \left(- b\right) = a")
        self.assertEqual(to_latex("h-(-h)=sqrt(3)/2*a"), r"h - \left(- h\right) = \frac{\sqrt{3}}{2} a")
        self.assertEqual(to_latex("x-(-2*y)+1"), r"x - \left(- 2 y\right) + 1")
        self.assertEqual(to_latex("a-b"), "a - b")


if __name__ == "__main__":
    unittest.main()
