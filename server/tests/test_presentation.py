"""Mathematical wire values must stay mathematical in student-facing output."""
import unittest

from pydantic import ValidationError

from server.presentation import format_answer, format_math, narration_markup


class PresentationTests(unittest.TestCase):
    def test_roots_when_source_equation_uses_a_named_variable(self):
        answer = format_answer([2, 3], "quadratic_equation", "t")
        self.assertEqual(answer, "$t = 2, 3$")

    def test_coordinates_when_source_goal_is_a_midpoint(self):
        answer = format_answer([4, 3], "midpoint")
        self.assertEqual(answer, "$(4, 3)$")

    def test_interval_when_endpoints_are_closed(self):
        answer = format_answer({"intervals": [{
            "lower": -1, "upper": 5, "lower_closed": True, "upper_closed": True,
        }]}, "quadratic_inequality")
        self.assertEqual(answer, r"$-1 \le x \le 5$")

    def test_root_shape_when_model_returns_an_object(self):
        with self.assertRaises(ValidationError):
            format_answer({"value": 4}, "linear_equation")

    def test_math_when_equation_uses_another_variable(self):
        self.assertEqual(format_math("2*t=8", "t"), "2 t = 8")

    def test_math_when_answer_is_an_interval_object(self):
        wire = '{"intervals":[{"lower":-1,"upper":5,"lower_closed":true,"upper_closed":true}]}'
        self.assertEqual(format_math(wire), r"-1 \le x \le 5")

    def test_math_when_values_are_equation_roots_not_coordinates(self):
        self.assertEqual(format_math("[2,3]", "x", "quadratic_equation"), r"x = 2 \text{ 또는 }x = 3")


    def test_a_point_after_the_word_point_is_not_read_as_a_combination(self):
        # dist-H (2026-10-22): 점 $C(3,1)$ was shown as the combination 3C1
        self.assertEqual(narration_markup("점 $C(3,1)$을 잡으면"), "점 $C\\left(3, 1\\right)$을 잡으면")
        self.assertEqual(narration_markup("경우의 수는 $C(5,2)=10$이다"), "경우의 수는 ${}_{5}\\mathrm{C}_{2} = 10$이다")
        self.assertEqual(narration_markup("점수는 $C(5,2)$"), "점수는 ${}_{5}\\mathrm{C}_{2}$")

    def test_a_double_dollar_block_is_one_formula_and_comes_back_as_inline_math(self):
        # A $$ block in a sentence must not flip the $…$ after it (export_document.MATH_SPAN reads it the same way)
        self.assertEqual(narration_markup("식 $$x=2$$ 이고 $y=3$ 이다"), "식 $x = 2$ 이고 $y = 3$ 이다")
        self.assertEqual(narration_markup("점 $$C(3,1)$$ 을 잡으면"), "점 $C\\left(3, 1\\right)$ 을 잡으면")
        self.assertEqual(narration_markup("값 $$ 없음"), "값 $$ 없음")

    def test_a_point_whose_coordinates_are_not_counts_is_not_a_combination(self):
        # A geometry explanation printed the point C at (8, 0) as the combination ₈C₀ (2026-10-30).
        self.assertEqual(narration_markup("두고 $C(8,0)$으로 놓는다"), "두고 $C\\left(8, 0\\right)$으로 놓는다")
        self.assertEqual(narration_markup("$P(0,3)$"), "$P\\left(0, 3\\right)$")
        self.assertEqual(narration_markup("$H(1/2,-2)$"), "$H\\left(\\frac{1}{2}, -2\\right)$")
        # A pair of counts is still the combination it reads as.
        self.assertEqual(narration_markup("$C(8,2)$"), "${}_{8}\\mathrm{C}_{2}$")

    def test_a_point_listed_with_points_under_other_letters_is_not_a_combination(self):
        # A coordinate setup listed a point D and then C(17, 17); the page printed ₁₇C₁₇ (QA 2027-09 v5, 기하 30).
        self.assertEqual(narration_markup("$D(3, 11)$, $C(11, 11)$이다."),
                         "$D\\left(3, 11\\right)$, $C\\left(11, 11\\right)$이다.")
        self.assertEqual(narration_markup("꼭짓점을 $A(0, 0)$으로 두면 $P(4, 2)$는 변 위에 있다"),
                         "꼭짓점을 $A\\left(0, 0\\right)$으로 두면 $P\\left(4, 2\\right)$는 변 위에 있다")
        # Distributions written with two arguments are no evidence of points: the combination stays one.
        self.assertEqual(narration_markup("$N(50, 100)$을 따를 때 $C(5, 2)$가지"),
                         "$N \\left( 50, \\  100\\right)$을 따를 때 ${}_{5}\\mathrm{C}_{2}$가지")
        self.assertEqual(narration_markup("$B(10, 3)$에서 $C(10, 3)$을 센다"),
                         "$B \\left( 10, \\  3\\right)$에서 ${}_{10}\\mathrm{C}_{3}$을 센다")
        # Nothing else names a point: the combination it reads as, as before.
        self.assertEqual(narration_markup("$C(6, 2) = 15$이고 $C(6, 3)$이다"),
                         "${}_{6}\\mathrm{C}_{2} = 15$이고 ${}_{6}\\mathrm{C}_{3}$이다")
        # A counting text names its end points the same way and still counts with C(7, 3).
        self.assertEqual(
            narration_markup("점 $A(0, 0)$에서 점 $B(4, 3)$까지 가는 최단 경로의 수는 $C(7, 3)$이다."),
            "점 $A\\left(0, 0\\right)$에서 점 $B\\left(4, 3\\right)$까지 가는 최단 경로의 수는 ${}_{7}\\mathrm{C}_{3}$이다.")

    def test_narration_markup_renders_subscripts_primes_and_bars(self):
        self.assertEqual(narration_markup("$b_2=3$"), "$b_{2} = 3$")
        self.assertEqual(narration_markup("$f'(x)=1$"), "$f'(x) = 1$")
        self.assertEqual(narration_markup("$q''(a)=0$"), "$q''(a) = 0$")
        # LaTeX mixed with grammar-only tokens shows its grammar reading; plain LaTeX stays as written
        self.assertEqual(narration_markup(r"$\log(720^15,2)$"), r"$\log_{2}{720^{15}}$")
        self.assertEqual(narration_markup(r"$\log(5,10)~=0.70$"), r"$\log_{10}{5} \approx 0.7$")
        self.assertEqual(narration_markup(r"$\frac{1}{2}x$"), r"$\frac{1}{2}x$")
        self.assertIn(r"\left|", narration_markup("$|x-1|<3$"))
        self.assertNotIn("prime", narration_markup("$f'(x)=1$"))


class AnswerMathTests(unittest.TestCase):
    """A choice mark in front of an answer once kept the whole answer out of the grammar, so the PDF printed 2*√13
    and e^4/2-3/8 (2022 CSAT review, 2026-12-13)."""

    def test_the_value_after_a_choice_mark_is_math(self):
        from server.presentation import answer_math, open_answer
        self.assertEqual(answer_math("② 2*sqrt(13)"), r"② $2 \sqrt{13}$")
        self.assertEqual(open_answer("① -2*sqrt(10)/5"), answer_math("① -2*sqrt(10)/5"))
        self.assertTrue(answer_math("① e^4/2-3/8").startswith("① $"))
        self.assertEqual(answer_math("11"), "$11$")

    def test_text_answers_and_answers_in_dollars_stay(self):
        from server.presentation import answer_math
        self.assertEqual(answer_math("③ ㄱ, ㄷ"), "③ ㄱ, ㄷ")
        self.assertEqual(answer_math(r"④ $\frac{17}{3}$"), r"④ $\frac{17}{3}$")


class MixedSegmentTests(unittest.TestCase):
    """$\\overline{BO_2}=2*sqrt(2)*k$ mixed a LaTeX segment with grammar and printed as overlineBO_2=2*√2*k
    (2022 CSAT review, 2026-12-13)."""

    def test_a_segment_beside_grammar_prints_as_one_formula(self):
        self.assertEqual(narration_markup("같으므로 $\\overline{BO_2}=2*sqrt(2)*k$이다."),
                         "같으므로 $\\overline{BO_2} = 2 \\sqrt{2} k$이다.")
        self.assertEqual(narration_markup("$\\overline{BO_2}=2*\\sqrt{2}*k$"), "$\\overline{BO_2} = 2 \\sqrt{2} k$")
        self.assertEqual(narration_markup("$\\overline{AB}+\\overline{BC}=2*sqrt(3)$"),
                         "$\\overline{AB} + \\overline{BC} = 2 \\sqrt{3}$")

    def test_an_exponent_is_not_read_as_a_ratio(self):
        self.assertEqual(narration_markup("$g = \\sqrt{3}s^2/4$"), "$g = \\sqrt{3}s^2/4$")

    def test_an_angle_named_by_its_points_beside_grammar(self):
        # printed as 원주각 angle QBA=2*theta (2022 CSAT 미적분 29, second review)
        self.assertEqual(narration_markup("원주각 $\\angle QBA=2*theta$에 대한"), "원주각 $\\angle QBA = 2 \\theta$에 대한")
