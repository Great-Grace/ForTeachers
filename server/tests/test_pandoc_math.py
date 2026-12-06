"""Pandoc formula batches and the exporters' fallback when Pandoc is missing."""

import unittest
from unittest.mock import patch

from server.docx_export import build_docx
from server.pandoc_math import _TYPST_CODE, batch_omml, batch_typst, pandoc
from server.pdf_export import build_pdf
from server.tests.test_docx_export import golden_worksheet

FORMULAS = [r"4^{x} - 5 \cdot 2^{x} + 4 = 0", r"x + \left(x - 1\right) = 7", r"x \in \mathbb{R}"]


@unittest.skipIf(pandoc() is None, "pandoc not installed")
class PandocBatchTests(unittest.TestCase):
    def test_typst_keeps_the_written_form(self):
        # When
        typst = batch_typst(FORMULAS)
        # Then: explicit dot and parentheses survive; set notation converts
        self.assertIn("dot", typst[0])
        self.assertIn("(x - 1)", typst[1])
        self.assertIn("bb(R)", typst[2])

    def test_script_on_a_delimited_base_stays_apart_from_the_next_symbol(self):
        # (-1)^n\times once became "^ntimes", an unknown Typst variable that failed the whole PDF.
        typst = batch_typst([r"a_{n+1}+(-1)^n\times a_n=2", r"(a)_n^2\times 3"])
        self.assertNotIn("ntimes", typst[0])
        self.assertIn("times", typst[0])
        self.assertNotIn("2times", typst[1])

    def test_intersection_uses_the_current_typst_name(self):
        self.assertEqual(batch_typst([r"A\cap B"]), ["A inter B"])

    def test_a_single_column_system_becomes_typst_cases(self):
        # A cases block without & came out as a bare "{" that failed a QA sheet's PDF inside display() (11/24 QA)
        typst = batch_typst([r"\begin{cases}0.2x-0.1y=0.9\\ \frac{3}{4}x+\frac{1}{2}y=-1\end{cases}",
                             r"\left\{\begin{array}{l}x+y=3\\x-y=1\end{array}\right.",
                             r"\begin{cases}x^2 & (x\ge 0)\\ -x & (x<0)\end{cases}"])
        self.assertTrue(all(body.startswith('cases(delim: "{"') for body in typst), typst)
        self.assertIn("3 / 4 x", typst[0])
        self.assertIn("gt.eq 0", typst[2])

    def test_a_system_of_equations_in_a_problem_compiles_to_pdf(self):
        # Given: a QA problem's text shape (a system with fractions, inline)
        worksheet = golden_worksheet()
        problem = worksheet.problems[0]
        problem = problem.model_copy(update={"text": "연립방정식 $\\begin{cases}0.2x-0.1y=0.9\\\\ "
                                                     "\\frac{3}{4}x+\\frac{1}{2}y=-1\\end{cases}$ 의 해는?"})
        worksheet = worksheet.model_copy(update={"problems": [problem, *worksheet.problems[1:]]})
        # When / Then: the PDF builds
        self.assertTrue(build_pdf(worksheet, "teacher").startswith(b"%PDF-"))

    def test_omml_is_one_equation_per_formula(self):
        omml = batch_omml(FORMULAS)
        self.assertEqual(len(omml), 3)
        self.assertTrue(all(o and o.startswith("<m:oMath>") for o in omml))
        self.assertIn("⋅", omml[0])

    def test_a_boxed_hangul_blank_becomes_a_typst_box_and_a_word_equation_border(self):
        # Given: the blanks and 보기 labels recognised problems write (QA 2027-09, 2026-11-17)
        latex = [r"\boxed{(가)}", r"x=\boxed{(나)}", r"\text{ㄱ, ㄴ}"]
        # When
        typst, omml = batch_typst(latex), batch_omml(latex)
        # Then: Pandoc's framed box is accepted (it is the one piece of Typst code besides spacing it writes), with
        # the Hangul inside; Word gets a border box
        self.assertTrue(all(body and "#box(stroke: black, inset: 3pt, [$" in body for body in typst[:2]), typst)
        self.assertIn("가", typst[0] or "")
        self.assertEqual(typst[2], 'upright("ㄱ, ㄴ")')
        self.assertTrue(all(o and "borderBox" in o for o in omml[:2]), omml)


class TypstCodeGuardTests(unittest.TestCase):
    def test_only_pandocs_spacing_and_framed_box_pass_as_math(self):
        # Pandoc's own forms pass; any other code call in a converted body means it is not math Pandoc wrote
        self.assertIsNone(_TYPST_CODE.search("a #h(0em) b"))
        self.assertIsNone(_TYPST_CODE.search(r"x = #box(stroke: black, inset: 3pt, [$ \(가\) $])"))
        for code in ('#read("x")', "#box(fill: red)[x]", "#box(stroke: black, inset: 3pt)[x]", "`x`", "#h(0em) #eval(x)"):
            self.assertIsNotNone(_TYPST_CODE.search(code), code)


class FallbackTests(unittest.TestCase):
    def test_exports_build_without_pandoc(self):
        # Given: no pandoc binary on the server
        worksheet = golden_worksheet("mistakes", 2)
        with patch("server.pandoc_math.pandoc", return_value=None):
            # When / Then: the tree-based converters take over
            self.assertTrue(build_docx(worksheet, "teacher").startswith(b"PK"))
            self.assertTrue(build_pdf(worksheet, "teacher").startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
