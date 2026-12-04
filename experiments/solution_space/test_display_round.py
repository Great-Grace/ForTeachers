"""Display round: a formula as the engine stores it, as the page and the screen print it.

The rules under test live in server.presentation (display_latex, display_text) and server.export_document
(display_lines). Each case is a form the 2027-09 round printed wrong (QA 2027-09 v5 judge notes) next to the
neighbour that was already right and must stay as it was: a list, a combination in a counting problem, a short
alternative that fits its line.

    cd experiments/solution_space && ../../server/.venv/bin/python -m unittest test_display_round
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "experiments/solution_space", ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from open_math import to_latex

from server.export_document import display_lines
from server.presentation import (
    counting_context,
    display_latex,
    display_text,
    narration_markup,
    point_names,
    triangles_named,
)

# A figure problem: it names its points, so a product of two of them is a segment (no exam text is used here).
FIGURE = r"삼각형 $\mathrm{ABC}$의 외접원 위에 점 $\mathrm{D}$가 있고 선분 $\mathrm{BD}$의 길이를 구한다."
# A counting problem names points the same way and still means C(n,k).
COUNTING = r"주머니에서 공을 꺼내는 경우의 수를 구한다."


class FractionTests(unittest.TestCase):
    def setUp(self):
        self.points = point_names(FIGURE)
        self.triangles = triangles_named(FIGURE)

    def shown(self, latex: str) -> str:
        return display_latex(latex, self.points, self.triangles, counting_context(FIGURE))

    def test_unit_fraction_in_a_product_is_one_fraction(self):
        self.assertEqual(self.shown(r"2 R = \frac{B C}{\sin {A}} = \frac{6}{3 \sqrt{7} \cdot \frac{1}{8}}"),
                         r"2 R = \frac{\overline{BC}}{\sin A} = \frac{6 \cdot 8}{3 \sqrt{7}}")

    def test_unit_fraction_after_a_whole_number(self):
        self.assertEqual(self.shown(r"17 \cdot \frac{1}{13}"), r"\frac{17}{13}")

    def test_fraction_over_fraction_is_read_as_one_quotient(self):
        self.assertEqual(self.shown(r"\frac{\frac{17}{13}}{2}"), r"\frac{17}{26}")

    def test_a_written_product_of_numbers_stays_a_product(self):
        # 5·1/8 folds, but the written products 2·4 and 4·5 keep their form: nothing is multiplied out.
        self.assertEqual(self.shown(r"- 2 \cdot 4 \cdot 5 \cdot \frac{1}{8}"), r"- 2 \cdot 4 \cdot \frac{5}{8}")

    def test_a_plain_fraction_is_untouched(self):
        for latex in (r"\frac{1}{8}", r"\frac{3 \sqrt{7}}{8}", r"\frac{5}{14} \cdot 2 a \sin {a}",
                      r"2^{2 t - \frac{\cos {\pi t}}{2}}"):
            self.assertEqual(self.shown(latex), latex)

    def test_a_unit_negative_coefficient_is_the_sign_alone(self):
        # Stored drafts printed \frac{-1 \pi}{4} (QA 2027 수능, 미적분 24): the page shows -π/4, the value unchanged
        self.assertEqual(self.shown(r"\frac{-1 \pi}{4} + 0, \frac{-1 \pi}{4}"), r"\frac{-\pi}{4} + 0, \frac{-\pi}{4}")
        self.assertEqual(self.shown(r"y = \frac{-1 \left(x - 5\right)}{6}"), r"y = \frac{-\left(x - 5\right)}{6}")
        for latex in (r"-1 \le x < 3", r"-1 \cdot 3", r"\frac{-1}{4}", r"x^{-1} y", r"2 - 1 x"):
            self.assertEqual(self.shown(latex), latex)

    def test_a_slash_ratio_inside_a_formula_is_a_fraction(self):
        self.assertEqual(display_text(r"경계가 $\sqrt{d}=3/2$여야 한다."), r"경계가 $\sqrt{d}=\frac{3}{2}$여야 한다.")

    def test_engine_output_rounds_to_the_same_page(self):
        # The stored form of 6/(3√7/8) is what the page printed as 3√7·1/8; the round shows one fraction, with
        # nothing divided out: the step's next value 16/√7 printed twice when the fold reduced it (QA 2027-09 v6).
        self.assertEqual(self.shown(to_latex("6/(3sqrt(7)/8)")), r"\frac{6 \cdot 8}{3 \sqrt{7}}")
        self.assertEqual(self.shown(to_latex("2*R=6/(3*sqrt(7)/8)=16/sqrt(7)")),
                         r"2 R = \frac{6 \cdot 8}{3 \sqrt{7}} = \frac{16}{\sqrt{7}}")


class NotationTests(unittest.TestCase):
    def setUp(self):
        self.points = point_names(FIGURE)
        self.triangles = triangles_named(FIGURE)

    def shown(self, latex: str, counting: bool = False) -> str:
        return display_latex(latex, self.points, self.triangles, counting)

    def test_two_point_names_are_a_segment(self):
        self.assertEqual(self.shown(r"B C^{2} = 36, B C = 6"), r"\overline{BC}^{2} = 36, \overline{BC} = 6")

    def test_a_segment_inside_a_fraction_is_a_segment(self):
        self.assertEqual(self.shown(r"\frac{B C}{\sin {A}}"), r"\frac{\overline{BC}}{\sin A}")

    def test_one_point_name_in_parentheses_loses_them(self):
        self.assertEqual(self.shown(r"\cos(A) + \sin {A}"), r"\cos A + \sin A")

    def test_three_point_names_in_parentheses_are_an_angle(self):
        self.assertEqual(self.shown(r"\sin{\left(BCD \right)}"), r"\sin \angle BCD")

    def test_a_named_triangle_is_not_a_segment(self):
        text = r"삼각형 $\mathrm{BCD}$에 사인법칙을 적용한다."
        points, triangles = point_names(text), triangles_named(text)
        self.assertEqual(display_latex(r"B C D = \frac{1}{2} a h", points, triangles, False), r"\triangle BCD = \frac{1}{2} a h")

    def test_a_product_of_names_the_problem_never_gives_stays(self):
        # E(S^2) is a name with its argument, not the segment between points E and S.
        self.assertEqual(display_latex(r"E S^{2}", frozenset({"A", "B"}), frozenset(), False), r"E S^{2}")

    def test_a_point_beside_its_coordinates_is_not_a_combination(self):
        self.assertEqual(self.shown(r"\mathrm{C}\left(17, 17\right)"), r"\mathrm{C}\left(17, 17\right)")
        self.assertEqual(self.shown(r"{}_{17}\mathrm{C}_{17}"), r"\mathrm{C}\left(17, 17\right)")

    def test_a_counting_problem_keeps_its_combinations(self):
        self.assertEqual(self.shown(r"{}_{17}\mathrm{C}_{17}", counting=True), r"{}_{17}\mathrm{C}_{17}")
        self.assertEqual(narration_markup(r"경우의 수는 $C(17,17)$이다."), r"경우의 수는 ${}_{17}\mathrm{C}_{17}$이다.")

    def test_a_point_written_with_its_coordinates_in_a_sentence_stays_a_point(self):
        self.assertEqual(narration_markup(r"이때 $D \left( 7, \  17\right)$, $C(17,17)$이다."),
                         r"이때 $D\left(7, \  17\right)$, $C\left(17, 17\right)$이다.")

    def test_names_under_an_angle_triangle_or_vector_sign_are_not_segments(self):
        # Parent check (2026-11-19): the segment rule turned these into ∠△ABC, a vector of a length and S_{AB̄C}.
        self.assertEqual(self.shown(r"\angle A B C = 90^\circ"), r"\angle ABC = 90^\circ")
        self.assertEqual(self.shown(r"\triangle A B C"), r"\triangle ABC")
        self.assertEqual(self.shown(r"\overrightarrow{A B} \cdot \vec{A C}"), r"\overrightarrow{A B} \cdot \vec{A C}")
        self.assertEqual(self.shown(r"S_{A B C} = A B \cdot A C"), r"S_{A B C} = \overline{AB} \cdot \overline{AC}")
        self.assertEqual(self.shown(r"\sin(\angle B C D)"), r"\sin(\angle BCD)")
        self.assertEqual(self.shown(r"x_A B"), r"x_A B")


class WholeQuotientTests(unittest.TestCase):
    def test_a_whole_number_times_its_own_unit_fraction_stays_a_product(self):
        # 2 · 1/2 is a step computing 1; printing it as \frac{2}{2} would hide the computation.
        self.assertEqual(display_latex(r"2 \cdot \frac{1}{2} = 1"), r"2 \cdot \frac{1}{2} = 1")
        self.assertEqual(display_latex(r"17 \cdot \frac{1}{13}"), r"\frac{17}{13}")

    def test_a_factor_of_one_is_a_substitution_and_stays(self):
        # Paid A/B render (2026-11-19): f'(1) printed as 6^{2} + 2a - 4a after `\cdot 1` was dropped.
        shown = display_latex(to_latex("6*1^2+2*a*1-4*a=0"))
        self.assertEqual(shown, r"6 \cdot 1^{2} + 2 a \cdot 1 - 4 a = 0")


class FoldGuardTests(unittest.TestCase):
    """Parent line-diff of the rules over the recorded pages (2026-11-19): each of these changed the number shown."""

    def test_a_part_that_is_a_sum_keeps_the_nested_fraction(self):
        for latex, shown in (
                (r"\frac{27 \cdot \frac{1}{2}}{1 + \frac{2}{3}}", r"\frac{\frac{27}{2}}{1 + \frac{2}{3}}"),  # was 27/(2·1+2/3)
                (r"\frac{\frac{10}{7} - 1}{2 \cdot \frac{1}{7}}", r"\frac{\frac{10}{7} - 1}{\frac{2}{7}}"),  # was (10/7-1·7)/2
                (r"\frac{a^{2} \cdot \frac{1}{16}}{1 - \frac{1}{4}}", r"\frac{\frac{a^{2}}{16}}{1 - \frac{1}{4}}")):
            self.assertEqual(display_latex(latex), shown)

    def test_a_whole_quotient_shows_the_computation_not_a_fraction_over_one(self):
        self.assertEqual(display_latex(r"\frac{28}{7 \cdot \frac{1}{16}} = 64"), r"\frac{28 \cdot 16}{7} = 64")
        self.assertEqual(display_latex(r"\frac{1}{\frac{1}{10}}"), r"\frac{1}{\frac{1}{10}}")

    def test_the_tail_of_a_command_or_a_function_argument_is_no_factor(self):
        for latex in (r"\pi \cdot \frac{1}{2}", r"\theta \cdot \frac{1}{4}", r"2 \pi \cdot \frac{1}{6}",
                      r"\sin x \cdot \frac{1}{2}"):
            self.assertEqual(display_latex(latex), latex)

    def test_three_point_names_in_a_row_are_one_figure_not_a_segment_and_a_letter(self):
        points = frozenset("ABCDGP")
        self.assertEqual(display_latex(r"\sin {B C D}", points), r"\sin {BCD}")
        self.assertEqual(display_text(r"삼각형 $A P G$에서 $A P = 2$", points), r"삼각형 $APG$에서 $\overline{AP} = 2$")
        self.assertEqual(display_latex(r"A B X", points), r"A B X")  # X is no point: as written

    def test_a_segment_or_line_word_already_names_the_figure(self):
        points = frozenset("PQ")
        self.assertEqual(display_text(r"점 $F$가 선분 $P Q$ 위에 있고 직선 $Q P$와 $P Q = 3$", points),
                         r"점 $F$가 선분 $PQ$ 위에 있고 직선 $QP$와 $\overline{PQ} = 3$")

    def test_an_angle_named_beside_its_triangle_is_no_triangle(self):
        # Judges a and b (2026-11-19): 각 $BCD$ printed as 각 △BCD because the sentence also named triangle BCD.
        sentence = "삼각형 $BCD$의 외접원에서 $BD$는 각 $BCD$의 대변이다."
        self.assertEqual(narration_markup(sentence), r"삼각형 $BCD$의 외접원에서 $\overline{BD}$는 각 $BCD$의 대변이다.")
        self.assertEqual(display_text(r"$\sin(\angle BCD)$와 생각 $B C$", frozenset("BCD")),
                         r"$\sin(\angle BCD)$와 생각 $\overline{BC}$")

    def test_a_primed_point_is_printed_as_a_formula(self):
        # QA 2027-09 v6: an ellipse's foci F, F' left the grammar, so the page printed FF'=2c=6*sqrt(3) as text.
        self.assertEqual(narration_markup("선분 FF'의 길이는 $FF'=2c=6*sqrt(3)$이다."),
                         r"선분 FF'의 길이는 $FF' = 2 c = 6 \sqrt{3}$이다.")
        self.assertEqual(narration_markup("$A'B'=3*sqrt(2)$"), r"$A'B' = 3 \sqrt{2}$")
        self.assertEqual(narration_markup("$f'(x)=3*x^2$"), r"$f'(x) = 3 x^{2}$")  # a derivative, as before


class LineTests(unittest.TestCase):
    def test_a_case_analysis_breaks_between_cases(self):
        latex = (r"a = 1 : k = \left(x - 1\right)^{2} \left(x - 3\right), q = 3\text{ 또는 }"
                 r"a = 2 : k = \left(x - 1\right) \left(x - 2\right)^{2}, q = 1")
        self.assertEqual(display_lines(latex), [r"a = 1 : k = \left(x - 1\right)^{2} \left(x - 3\right), q = 3",
                                                r"\text{또는 } a = 2 : k = \left(x - 1\right) \left(x - 2\right)^{2}, q = 1"])

    def test_equations_still_break_between_themselves(self):
        latex = r"\left(26 - 8 + 1\right) + \left(124 - 64 + 1\right) = 19 + 61, x = 1, y = 2, z = 3, w = 4, v = 5"
        self.assertGreater(len(display_lines(latex)), 1)

    def test_a_short_alternative_stays_one_line(self):
        self.assertEqual(display_lines(r"p = 2\text{ 또는 }p = 4"), [r"p = 2\text{ 또는 }p = 4"])

    def test_an_environment_is_left_whole(self):
        latex = r"\begin{cases} 1 & (x > 0) \\ 0 & (x \le 0) \end{cases} : a = 1, b = 2, c = 3, d = 4, e = 5, f = 6"
        self.assertEqual(display_lines(latex), [latex])


class SentenceTests(unittest.TestCase):
    def test_a_closing_parenthesis_that_pairs_with_nothing_is_dropped(self):
        self.assertEqual(display_text("이 적분을 $J$로 둔다.)"), "이 적분을 $J$로 둔다.")

    def test_a_paired_parenthesis_stays(self):
        text = "그 값은 (삼각형 $ABC$의 넓이)와 같다."
        self.assertEqual(display_text(text), text)

    def test_a_count_appended_to_a_case_is_dropped(self):
        latex = r"\left( a, \  b, \  c, \  d\right) = \left( 1, \  1, \  1, \  11\right), 1"
        self.assertEqual(display_latex(latex), r"\left( a, \  b, \  c, \  d\right) = \left( 1, \  1, \  1, \  11\right)")

    def test_a_list_of_values_keeps_its_last_value(self):
        self.assertEqual(display_latex(r"x = 1, 2, 3"), r"x = 1, 2, 3")

    def test_the_rules_are_idempotent(self):
        points, triangles = point_names(FIGURE), triangles_named(FIGURE)
        for latex in (r"\frac{6}{3 \sqrt{7} \cdot \frac{1}{8}}", r"B C^{2} = 36, B C = 6", r"{}_{17}\mathrm{C}_{17}",
                      r"\frac{\frac{17}{13}}{2}"):
            once = display_latex(latex, points, triangles, False)
            self.assertEqual(display_latex(once, points, triangles, False), once)


if __name__ == "__main__":
    unittest.main()
