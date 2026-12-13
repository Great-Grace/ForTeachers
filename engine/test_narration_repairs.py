"""Narration repairs and notation: formulas left without dollars, LaTeX the checks read, notation shown as written."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from latex_input import latex_to_open
from open_checks import check_statement
from open_math import to_latex
from open_stages import (
    NARRATION_MATH,
    checkable,
    normalize_prose,
    notation_jobs,
    shown_as_written,
    text_problems,
)


def problems_of(text: str, seen: str = "", source: str = "") -> list[str]:
    repaired: list[str] = []
    return text_problems("s1", normalize_prose(text, repaired), seen, source, repaired)[0]


class BareFormulaTests(unittest.TestCase):
    def test_a_formula_in_a_sentence_gets_its_dollars_and_nothing_else_changes(self):
        cases = {
            "k=3이 되어 m>0이므로 버린다.": "$k=3$이 되어 $m>0$이므로 버린다.",
            "두 값 2/3과 5/6을 더한다.": "두 값 $2/3$과 $5/6$을 더한다.",
            "합은 4 + 5 = 9이다.": "합은 $4 + 5 = 9$이다.",
            "QR=RS이고 기울기가 같다.": "$QR=RS$이고 기울기가 같다.",
            "조건 (단, n>2)를 확인한다.": "조건 (단, $n>2$)를 확인한다.",
            "g(x)=x^2+1(단, x>0)이다.": "$g(x)=x^2+1$(단, $x>0$)이다.",
            "b=1, b=4의 경우": "$b=1$, $b=4$의 경우",
            "ln x=t로 놓는다.": "$ln x=t$로 놓는다.",
            "여기에 cosφ=2/3를 넣는다.": "여기에 $cosφ=2/3$를 넣는다.",
            "곱은 2·3=6이다.": "곱은 $2·3=6$이다.",
        }
        for written, stored in cases.items():
            self.assertEqual(normalize_prose(written), stored)
            self.assertEqual(normalize_prose(stored), stored)  # already regular: unchanged

    def test_a_formula_touching_a_dollar_segment_is_joined_with_it(self):
        self.assertEqual(normalize_prose("r=$2\\sqrt{5}$이므로"), "$r=2\\sqrt{5}$이므로")
        self.assertEqual(normalize_prose("$x$=7이고"), "$x=7$이고")

    def test_plain_words_numbers_points_and_units_are_left_alone(self):
        for text in ("점 A(1, 2)와 B(3, 4)를 잇는다.", "근은 3 또는 -3이다.", "사각형 ABCD는 평행사변형이다.",
                     "x좌표의 차는 5이다.", "(i), (ii)로 나눈다.", "넓이는 12cm^2이다.", "속력은 60km/h이다."):
            self.assertEqual(normalize_prose(text), text)

    def test_the_repaired_formula_is_checked_like_any_other(self):
        self.assertEqual(problems_of("대입하면 3+4=7이다."), [])
        repaired: list[str] = []
        text = normalize_prose("대입하면 3+4=8이다.", repaired)
        _, jobs, owners = text_problems("s1", text, "", "", repaired)
        self.assertEqual(jobs, [["check", ["3+4=8", "closed"]]])
        self.assertEqual(check_statement("3+4=8")[0], "fail")
        self.assertEqual(owners, [("s1", "3+4=8")])

    def test_numbers_of_a_repaired_formula_stay_under_the_prose_rule(self):
        self.assertTrue(any("prose numbers ['41']" in p for p in problems_of("이때 t=41이다.")))
        self.assertEqual(problems_of("이때 t=41이다.", seen="t = 41"), [])

    def test_a_fragment_or_a_word_left_in_a_sentence_is_still_rejected(self):
        self.assertTrue(any("fragment" in p for p in problems_of("값은 x= 이다.")))
        self.assertTrue(any("outside the formula grammar" in p for p in problems_of("결과는 total=5이다.")))
        self.assertTrue(any("markup" in p for p in problems_of("정리한다.【식】 $x=1$【/식】")))


class NotationTests(unittest.TestCase):
    def test_common_latex_is_read_into_the_grammar_and_checked(self):
        self.assertEqual(latex_to_open(r"k=\pm3"), "k=+3 or k=-3")
        self.assertEqual(checkable(r"|b_n|\geq 7"), "abs(b_n)>= 7")
        self.assertEqual(checkable(r"x_1x+y_1y=r^2"), "x_1*x+y_1*y=r^2")
        self.assertEqual(checkable(r"b_{n+1}=3\sqrt{b_n}"), "b_{n+1}=3sqrt(b_n)")
        self.assertIsNone(latex_to_open(r"|b_n|\geq 7"))  # the export converters have no subscript form
        self.assertEqual(check_statement(checkable(r"\sqrt{49}\ge 7"))[0], "pass")
        self.assertEqual(check_statement(checkable(r"2\sqrt{9}=5"))[0], "fail")
        self.assertEqual(check_statement(checkable(r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}"))[0], "open")
        self.assertIsNotNone(latex_to_open(r"3\theta-\frac{d\theta}{2}"))

    def test_greek_letters_are_names_of_their_own(self):
        self.assertEqual(to_latex("tanθ=3/7"), r"\tan {\theta} = \frac{3}{7}")
        self.assertEqual(to_latex("5sinφ-2φ"), r"5 \sin {\phi} - 2 \phi")
        self.assertEqual(check_statement("cosφ=4/5")[0], "open")

    def test_notation_without_a_reading_is_shown_as_written(self):
        for segment in (r"P(A\cap B)", "P(B|A)", r"P(B\mid A)", "QRST", r"\sin^2 + \cos^2=1", r"1^3, 2^3, \dots, n^3",
                        r"\sec^2(\theta)=1+\tan^2(\theta)", r"2\ln", "C(2,0,5)"):
            self.assertTrue(shown_as_written(segment), segment)
            self.assertEqual(problems_of(f"이때 ${segment}$를 쓴다."), [], segment)

    def test_upright_names_sums_and_limits_copied_from_a_paper_are_notation(self):
        for shown in (r"\mathrm{P}(A\cap B)", r"\sum_{k=1}^{n} a_k", r"\lim_{x\to 2} f(x)", r"\overline{X}"):
            self.assertTrue(shown_as_written(shown), shown)
            self.assertEqual(problems_of(f"여기서 ${shown}$를 본다.", seen="1 2"), [], shown)
        self.assertEqual(checkable(r"\mathrm{C}(5,2)=10"), checkable("C(5,2)=10"))
        self.assertFalse(shown_as_written(r"\text{값은 }3"))

    def test_what_a_display_would_print_raw_is_not_notation(self):
        for segment in ("정리", "f(sqrt(k,3))", "x->y", "total", "a*b|c", "x^12|y", r"\foo{x}", "tan", "a<=b|c", "(a|b"):
            self.assertFalse(shown_as_written(segment), segment)
        self.assertTrue(any("outside the formula grammar" in p for p in problems_of("이때 $f(sqrt(k,3))$를 쓴다.")))

    def test_an_angle_left_by_a_right_angle_or_a_triangle_may_be_said(self):
        # live run K (2026-12-06): "나머지 각 C는 30°" beside ∠A = 60° and ∠H = 90° cost a narration call
        seen = "삼각형 AHC는 ∠H=90°, ∠A=60°인 직각삼각형"
        self.assertEqual(problems_of("각 A가 60°이므로 나머지 각 C는 30°이다.", seen=seen), [])
        self.assertTrue(any("prose numbers ['45']" in p for p in problems_of("나머지 각은 45°이다.", seen=seen)))

    def test_notation_may_hold_only_numbers_the_sentence_could_say(self):
        text = r"따라서 $P(A\cap B)=\frac{5}{12}$이다."
        self.assertTrue(any("numbers ['12']" in p for p in problems_of(text)))
        self.assertEqual(problems_of(text, seen="5/12"), [])

    def test_arithmetic_inside_notation_is_still_checked(self):
        self.assertEqual(notation_jobs(r"P(A\cap B)=\frac{1}{2}\times\frac{1}{3}=\frac{1}{6}"),
                         ["(((1)/(2))*((1)/(3))) = (((1)/(6)))"])
        false = notation_jobs(r"P(A\cap B)=\frac{1}{2}\times\frac{1}{3}=\frac{1}{5}")
        self.assertEqual([check_statement(statement)[0] for statement in false], ["fail"])
        self.assertEqual(notation_jobs(r"P(A\cap B)"), [])

    def test_grammar_names_in_unreadable_notation_become_latex(self):
        self.assertEqual(normalize_prose("$sec^2(theta)=1+tan^2(theta)$"), r"$\sec^2(\theta)=1+\tan^2(\theta)$")
        self.assertEqual(normalize_prose("$tan^2$의 계수"), r"$\tan^2$의 계수")
        self.assertEqual(normalize_prose("$sin(theta)=1/2$"), "$sin(theta)=1/2$")  # in the grammar: unchanged

    def test_a_quotient_of_differentials_is_written_as_its_fraction(self):
        self.assertEqual(normalize_prose("$dy/dx=2x$"), r"$\frac{dy}{dx}=2x$")
        self.assertEqual(normalize_prose("$dalpha/dbeta$를 구한다."), r"$\frac{d\alpha}{d\beta}$를 구한다.")
        self.assertEqual(normalize_prose("du/dφ와 dv/dφ의 비"), r"$\frac{du}{d\phi}$와 $\frac{dv}{d\phi}$의 비")
        self.assertEqual(normalize_prose("$ad/dc$"), "$ad/dc$")
        self.assertEqual(problems_of("$dalpha/dbeta$를 구한다."), [])

    def test_the_instructions_say_what_the_checks_accept(self):
        for phrase in ("has its dollars too", r"P(A\cap B)", r"P(B\mid A)", "must come from problem_text or the steps so far",
                       r"$95\%$", "$[t, t+2]$", r"$\bar{X}$", r"$x\to 0+$", r"$\mathrm{P}(1, 2)$", "never a mix"):
            self.assertIn(phrase, NARRATION_MATH)

    def test_notation_the_2022_dogfood_run_was_refused_for(self):
        # 2026-12-13: each of these cost a narration repair although the instructions never ruled it out
        seen = "신뢰도 95 구간 2 5 0.5 1.5 0.4332"
        for written in (r"신뢰도 $95\%$", "신뢰도 $95%$", r"구간 $[t,\,t+2]$", "$[0, 2π]$", "$A(0, 0, 0)$",
                        r"$\mathrm{B}(n, 1/3)$", r"$\mathrm{V}(X)=4$", "$P(2<=Y<=5)=0.5$", "$P(0<=Z<=1.5)=0.4332$",
                        r"$\bar{X}$", r"$E(\bar{X})=m$", "$θ→0+$", r"$x\to 0-$", "$θ∈(0, π/2)$", "$θ_1+θ_2=π$",
                        "$sinθ/θ→1$", r"$\lim_{θ\to 0+}\frac{f(θ)}{θ}=sqrt(3)/2$", "$sqrt(3)cosθ-sinθ=2cos(θ+π/6)$"):
            with self.subTest(written=written):
                self.assertEqual(problems_of(written, seen=seen), [])
        self.assertEqual(normalize_prose("$95%$"), r"$95\%$")  # a bare % would start a comment on screen
        self.assertEqual(normalize_prose(r"$[t,\,t+2]$"), "$[t, t+2]$")
        self.assertEqual(normalize_prose("$θ∈(0, π/2)$"), r"$\theta\in(0, \pi/2)$")

    def test_a_formula_still_unreadable_is_reported_as_it_was_written(self):
        # θ had become \theta before the refusal, which then named a character the writer never typed
        self.assertEqual(normalize_prose("$θ = π/3 일 때$"), "$θ = π/3 일 때$")
        found = problems_of("$θ = π/3 일 때$")
        self.assertTrue(found and "\\theta" not in found[0], found)
        self.assertTrue(any("fragment" in p for p in problems_of("$x+$")))  # an unfinished sum is still a fragment
        # A percent is shown, not computed: its number must be one the sentence could say
        self.assertTrue(any("['37']" in p for p in problems_of(r"$37\%$", seen="")))


class WrittenFormDisplayTests(unittest.TestCase):
    def test_a_parenthesis_written_after_a_name_stays(self):
        self.assertEqual(to_latex("E(T^2)=V(T)+E(T)^2"),
                         r"E \left(T^{2}\right) = V \left(T\right) + E \left(T\right)^{2}")
        self.assertNotEqual(to_latex("E(Y^2)"), to_latex("E(Y)^2"))
        self.assertEqual(to_latex("sigma(X)"), r"\sigma \left(X\right)")
        # products keep the form they had
        self.assertEqual(to_latex("x(x+1)^2"), r"x \left(x + 1\right)^{2}")
        self.assertEqual(to_latex("2(x+1)"), r"2 \left(x + 1\right)")
        self.assertEqual(to_latex("P(X=k)"), "P(X = k)")

    def test_checks_still_read_the_product(self):
        self.assertEqual(check_statement("3(2+1)=9")[0], "pass")
        self.assertEqual(check_statement("x(x+1)=x^2+x", "identity")[0], "pass")

    def test_a_function_value_after_a_factor_keeps_its_argument(self):
        self.assertEqual(to_latex("xf(x)"), "x f(x)")
        self.assertEqual(to_latex("xf(x)^2"), r"x \left\{f(x)\right\}^{2}")
        self.assertEqual(to_latex("2pif(x)"), r"2 \pi f(x)")

    def test_an_angle_named_by_its_points_keeps_its_parentheses(self):
        self.assertEqual(to_latex("sin(PQR)"), r"\sin{\left(PQR \right)}")
        self.assertEqual(to_latex("sin(2x)"), r"\sin {2 x}")

    def test_a_number_times_a_fraction_shows_its_dot(self):
        self.assertEqual(to_latex("6(a/b)"), r"6 \cdot \frac{a}{b}")
        self.assertEqual(to_latex("x/2+3"), r"\frac{x}{2} + 3")


if __name__ == "__main__":
    unittest.main()
