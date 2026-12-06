"""Unit tests for LaTeX to open_math ASCII grammar translator."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from open_checks import check_statement, same_answer
from open_math import parse_statement, to_latex

from server.latex_input import latex_to_open


class LatexInputTests(unittest.TestCase):
    def test_handcrafted_cases_when_verified_semantically(self):
        # Given
        cases = [
            ("x=2", "stmt", "x = 2"),
            (r"\dfrac{1}{2}", "ans", "1/2"),
            (r"2\times 3 = 6", "chk", "pass"),
            (r"x\geq 1", "ans", "x >= 1"),
            ("x^2-4x+3=0", "ans", "x = 1 or x = 3"),
            (r"\sqrt[3]{8}=2", "chk", "pass"),
            ("x = 0 또는 x = 2", "ans", "x = 0 or x = 2"),
            (r"$x = 1 + \sqrt{2}\text{ 또는 }x = 1 - \sqrt{2}$", "ans", "x = 1 + sqrt(2) or x = 1 - sqrt(2)"),
            (r"\left( 4, \  3\right)", "ans", "(4, 3)"),
            (r"x \in \left\{1, 2\right\}", "ans", "x = 1 or x = 2"),
            (r"2 \left(x - 2\right)^{2} - 5", "diff", "2*(x - 2)^2 - 5"),
            (r"\frac{\left(\frac{1}{2}\right)^{2} - 1}{2} = - \frac{3}{8}", "chk", "pass"),
            # Rework 1 additions
            (r"\log_{2} 8 = 3", "chk", "pass"),
            (r"\log_2 8 = 3", "chk", "pass"),
            (r"\sin\theta", "diff", "sin(theta)"),
            (r"\sin x", "diff", "sin(x)"),
            (r"\cos 2x", "diff", "cos(2*x)"),
            (r"\{ 1, 2\}", "ans", "1, 2"),
            (r"\left\{1, 2\right\}", "ans", "1, 2"),
            (r"\frac12", "ans", "1/2"),
            (r"\frac1{2}", "ans", "1/2"),
            (r"\sqrt2", "ans", "sqrt(2)"),
        ]

        # When & Then
        for raw, mode, expected in cases:
            converted = latex_to_open(raw)
            self.assertIsNotNone(converted, f"Conversion returned None for: {raw}")
            if mode == "stmt":
                stmt = parse_statement(converted)
                self.assertEqual(str(stmt.clauses[0].operands[0]), "x")
                self.assertEqual(str(stmt.clauses[0].operands[1]), "2")
            elif mode == "diff":
                got = parse_statement(converted).clauses[0].operands[0]
                want = parse_statement(expected).clauses[0].operands[0]
                self.assertEqual(got - want, 0, f"Expression mismatch: {converted} vs {expected}")
            elif mode == "ans":
                self.assertTrue(same_answer(converted, expected), f"Answer mismatch: {converted} vs {expected}")
            elif mode == "chk":
                verdict, reason = check_statement(converted)
                self.assertEqual(verdict, expected, f"Check statement failed for {raw} ({converted}): {reason}")

        # Semantic check for inequality/falsity
        false_conv = latex_to_open(r"2\times 3 = 7")
        self.assertIsNotNone(false_conv)
        self.assertEqual(check_statement(false_conv)[0], "fail")

    def test_unsupported_and_invalid_inputs_when_handled_safely(self):
        # Given / When
        res_int = latex_to_open(r"\int_0^1 x\,dx")
        # Then: integral returns None or valid parseable formula
        if res_int is not None:
            parse_statement(res_int)

        # Given / When / Then: unbalanced braces
        self.assertIsNone(latex_to_open(r"\frac{1}{"))

        # Given / When / Then: over 1000 chars
        long_input = "x + " * 300
        self.assertIsNone(latex_to_open(long_input))

        # Given / When / Then: general subscripts remain None
        self.assertIsNone(latex_to_open("a_1"))
        self.assertIsNone(latex_to_open("a_{1}"))
        self.assertIsNone(latex_to_open("x_i = 0"))

        # Given / When / Then: non-string and empty inputs without exception
        self.assertIsNone(latex_to_open(None))  # type: ignore[arg-type]
        self.assertIsNone(latex_to_open(""))
        self.assertIsNone(latex_to_open(12345))  # type: ignore[arg-type]

    def test_vectors_dot_products_and_combinations_round_trip(self):
        """Teacher edits (and PDF) read back what the display wrote (2026-10-30)."""
        # Given: the grammar formula and the LaTeX the explanation display stores for it
        cases = [
            ("vec(a)·vec(b)", r"\vec{a} \cdot \vec{b}"),
            ("vec(AB)+vec(BC)=vec(AC)", r"\overrightarrow{AB} + \overrightarrow{BC} = \overrightarrow{AC}"),
            ("C(8,2)", r"{}_{8}\mathrm{C}_{2}"),
            ("C(5,2)=10", r"{}_{5}\mathrm{C}_{2} = 10"),
            ("a·b", r"a \cdot b"),
        ]
        for open_formula, latex in cases:
            with self.subTest(latex=latex):
                # Then: the display converts back to the same formula and re-displays the same way
                self.assertEqual(to_latex(open_formula), latex)
                converted = latex_to_open(latex)
                self.assertIsNotNone(converted)
                self.assertEqual(converted.replace(" ", ""), open_formula.replace(" ", ""))
                parse_statement(converted)
        # A LaTeX-written binomial (a teacher edit) reads as the combination too.
        self.assertEqual(latex_to_open(r"\binom{5}{2}=10"), "C(5,2)=10")
        # A written dot product is still checked as the product it was before the display kept its dot.
        self.assertEqual(check_statement(latex_to_open(r"a \cdot b"), "closed")[0], "open")
        self.assertEqual(check_statement(latex_to_open(r"3 \cdot 4 = 12"))[0], "pass")


    def test_fixture_regression_when_parsing_latex_and_final_answers(self):
        # Given
        fixture_path = Path(__file__).parents[1] / "fixtures" / "latex_samples.json"
        data = json.loads(fixture_path.read_text(encoding="utf-8"))
        unsupported_keywords = (r"\int", r"\frac{d}{d", r"\lim", r"\sum")

        # When: check all 'latex' samples
        latex_samples = data["latex"]
        supported_samples = [s for s in latex_samples if not any(k in s for k in unsupported_keywords)]
        converted = []
        failed = []

        for sample in supported_samples:
            res = latex_to_open(sample)
            if res is not None:
                parse_statement(res)
                converted.append(res)
            else:
                failed.append(sample)

        # Then: >= 90% supported must convert successfully
        ratio = len(converted) / len(supported_samples)
        self.assertGreaterEqual(
            ratio, 0.90,
            f"LaTeX samples pass ratio {ratio:.1%} < 90%. Failed ({len(failed)}): {failed}",
        )

        # When: check 'finalAnswer' samples excluding Korean text
        answers = [s for s in data["finalAnswer"] if "모든 실수" not in s]
        ans_supported = [s for s in answers if not any(k in s for k in unsupported_keywords)]
        ans_converted = []
        ans_failed = []

        for sample in ans_supported:
            res = latex_to_open(sample)
            if res is not None:
                parse_statement(res)
                ans_converted.append(res)
            else:
                ans_failed.append(sample)

        # Then: >= 90% final answers must convert successfully
        ans_ratio = len(ans_converted) / len(ans_supported)
        self.assertGreaterEqual(
            ans_ratio, 0.90,
            f"FinalAnswer pass ratio {ans_ratio:.1%} < 90%. Failed ({len(ans_failed)}): {ans_failed}",
        )

    def test_roundtrip_similarity_when_re_rendered_to_latex(self):
        # Given
        fixture_path = Path(__file__).parents[1] / "fixtures" / "latex_samples.json"
        data = json.loads(fixture_path.read_text(encoding="utf-8"))
        latex_samples = data["latex"]

        # When
        def norm(s: str) -> str:
            return "".join(s.split())

        matches, total = 0, 0
        for sample in latex_samples:
            res = latex_to_open(sample)
            if res is None:
                continue
            total += 1
            try:
                rendered = to_latex(res)
                if norm(rendered) == norm(sample):
                    matches += 1
            except ValueError:  # MathSyntaxError subclasses ValueError
                pass

        # Then
        ratio = matches / total if total else 0.0
        self.assertGreaterEqual(
            ratio, 0.70,
            f"Roundtrip ratio {ratio:.1%} ({matches}/{total}) < 70%",
        )
