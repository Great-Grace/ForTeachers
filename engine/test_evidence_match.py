import unittest

from evidence_match import canonical, locate, same_content

# Invented source in the shape a page transcription produces: prose with $...$ formulas.
SOURCE = ("그림과 같이 $\\overline{\\mathrm{PQ}}=7$, $\\tan(\\angle \\mathrm{QPR})=\\dfrac{\\sqrt{3}}{5}$인 삼각형 "
          "$\\mathrm{PQR}$가 있다. 수열 $\\{b_n\\}$은 $b_1=6$이고\n\n"
          "$b_{n+1}=\\left(\\dfrac{m^2-9}{4}\\right)^n$\n\n을 만족시킨다. "
          "두 점 $\\mathrm{P}(t,\\,-2,\\,0)$, $\\mathrm{Q}(1,\\,s,\\,3)$에 대하여 $t \\le 3\\pi$이다.\n\n"
          "[표]\n| $u$ | $v$ |\n| $0.5$ | $0.25$ |\n| $1.0$ | $1.00$ |")


class CanonicalTest(unittest.TestCase):
    def test_notation_only_differences_reduce_to_the_same_characters(self):
        pairs = [("$\\overline{\\mathrm{PQ}}=7$", "PQ=7"),
                 ("$\\dfrac{2}{7}$", "2/7"), ("\\frac{2}{7}", "\\tfrac27"),
                 ("$\\dfrac{\\sqrt{3}}{5}$", "√3/5"),
                 ("$\\left(\\dfrac{m^2-9}{4}\\right)^n$", "((m^2-9)/4)^n"),
                 ("$\\mathrm{P}(t,\\,-2,\\,0)$", "P(t, -2, 0)"),
                 ("$\\{b_n\\}$", "{b_n}"), ("$x^{2}$", "x^2"), ("$b_{n+1}$", "b_{n+1}"),
                 ("$t \\le 3\\pi$", "t≤3π"), ("$t \\le 3\\pi$", "t <= 3π"), ("$t \\geq 1$", "t>=1"),
                 ("$\\cos(\\angle \\mathrm{A})$", "cos(∠A)"),
                 ("$3\\times 4$", "3 × 4"), ("$a − b$", "a-b"),
                 ("$f(x)=\\begin{cases}1 & (x\\text{가 짝수})\\\\ 2 & (x\\text{가 홀수})\\end{cases}$",
                  "f(x)=1 (x가 짝수) 2 (x가 홀수)"),
                 ("| $0.5$ | $0.25$ |\n| $1.0$ | $1.00$ |", "| $0.5$ | $0.25$ | | $1.0$ | $1.00$ |")]
        for source, quote in pairs:
            with self.subTest(quote=quote):
                self.assertTrue(same_content(quote, source), (canonical(quote)[0], canonical(source)[0]))

    def test_different_content_stays_different(self):
        pairs = [("$\\overline{\\mathrm{PQ}}=7$", "PQ=8"), ("$\\dfrac{2}{7}$", "7/2"), ("$\\dfrac{2}{7}$", "2/17"),
                 ("$\\dfrac{m^2-9}{4}$", "m^2-9/4"), ("$x^2$", "x^3"), ("$t \\le 2$", "t<2"), ("$t \\le 2$", "t≥2"),
                 ("$a-b$", "a+b"), ("$b_{n+1}$", "b_n+1"), ("$\\sin x$", "cos x"), ("① $3$", "1 3"),
                 ("점 P가 있다", "점 Q가 있다"), ("$ $", ""), ("", "")]
        for source, quote in pairs:
            with self.subTest(quote=quote):
                self.assertFalse(same_content(quote, source))

    def test_each_canonical_character_remembers_its_source_index(self):
        text = "값 $\\dfrac{a}{2}$"
        found, origins = canonical(text)
        self.assertEqual(found, "값a/2")
        self.assertEqual(len(found), len(origins))
        self.assertEqual([text[i] for i in origins], ["값", "a", "\\", "2"])

    def test_broken_latex_is_read_without_error(self):
        for text in ["\\", "{", "}", "\\frac", "\\frac{1", "\\sqrt[3", "$\\mathrm{", "a}b{c", "\\begin", "\\\\", "\\ ",
                     "\\frac{}{}", "x^{", "{{}}", "\\left", "\\sqrt[]{}"]:
            with self.subTest(text=text):
                found, origins = canonical(text)
                self.assertEqual(len(found), len(origins))
                self.assertIsNone(locate(text, "전혀 다른 글"))


class LocateTest(unittest.TestCase):
    def test_a_verbatim_quote_is_its_own_span(self):
        quote = "삼각형 $\\mathrm{PQR}$가 있다."
        start, end = locate(quote, SOURCE)
        self.assertEqual(SOURCE[start:end], quote)

    def test_a_quote_without_latex_is_found_as_the_source_writes_it(self):
        cases = [("PQ=7", "$\\overline{\\mathrm{PQ}}=7$"),
                 ("tan(∠QPR)=√3/5", "$\\tan(\\angle \\mathrm{QPR})=\\dfrac{\\sqrt{3}}{5}$"),
                 ("삼각형 PQR가 있다.", "삼각형 $\\mathrm{PQR}$가 있다."),
                 ("수열 {b_n}은 b_1=6이고", "수열 $\\{b_n\\}$은 $b_1=6$이고"),
                 ("b_{n+1}=((m^2-9)/4)^n 을 만족시킨다.",
                  "$b_{n+1}=\\left(\\dfrac{m^2-9}{4}\\right)^n$\n\n을 만족시킨다."),
                 ("두 점 P(t, -2, 0)", "두 점 $\\mathrm{P}(t,\\,-2,\\,0)$"),
                 ("| $0.5$ | $0.25$ | | $1.0$ | $1.00$ |", "| $0.5$ | $0.25$ |\n| $1.0$ | $1.00$ |")]
        for quote, written in cases:
            with self.subTest(quote=quote):
                span = locate(quote, SOURCE)
                self.assertIsNotNone(span)
                self.assertEqual(SOURCE[span[0]:span[1]], written)

    def test_a_quote_from_inside_a_formula_takes_the_whole_formula(self):
        text = "두 함수 $p(x)=3x,\\ q(x)=-c\\sin x\\ (c>1)$이 있다."
        start, end = locate("$q(x)=-c\\sin x\\ (c>1)$", text)
        self.assertEqual(text[start:end], "$p(x)=3x,\\ q(x)=-c\\sin x\\ (c>1)$")

    def test_latex_outside_dollars_grows_to_its_line_instead_of_cutting_a_command(self):
        text = "첫 줄\n길이 \\overline{\\mathrm{PQ}}=7 이다\n끝 줄"
        start, end = locate("PQ=7", text)
        self.assertEqual(text[start:end], "길이 \\overline{\\mathrm{PQ}}=7 이다")

    def test_what_the_source_does_not_say_is_not_found(self):
        misses = ["PQ=8",  # a changed value
                  "tan(∠QPR)=√3/7",
                  "이 삼각형 PQR가 있다.",  # a word the source does not have
                  "삼각형 PQR가 있다. 두 점 P(t, -2, 0)",  # two real parts joined across what stands between them
                  "b_{n+1}=(m^2-9)/4^n",  # the bracket moved
                  "점 Q는 선분 PR 위에 있음",  # a paraphrase
                  "$$", "\\;", ""]  # nothing left once notation is set aside
        for quote in misses:
            with self.subTest(quote=quote):
                self.assertIsNone(locate(quote, SOURCE))


if __name__ == "__main__":
    unittest.main()
