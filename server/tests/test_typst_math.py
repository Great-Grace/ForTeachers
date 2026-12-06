"""Tests for open math formula to Typst markup conversion."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from server.latex_input import latex_to_open
from server.omml import to_omml
from server.typst_math import to_typst


class TestTypstMath(unittest.TestCase):
    """Test suite for open math to Typst conversion."""

    def test_basic_linear_equations_and_brackets(self) -> None:
        """(1) Basic equations, implicit multiplication, and lr brackets."""
        # Given: linear equation expressions
        cases = [
            ("x = 2", "x=2"),
            ("2x + 3 = 7", "2 x+3=7"),
            ("4(x+1) - 3(x-2) = 12", "4 lr((x+1))-3 lr((x-2))=12"),
        ]
        for expr, expected in cases:
            # When: converting to Typst
            typst = to_typst(expr)
            # Then: output matches expected Typst markup
            self.assertEqual(typst, expected)

    def test_fractions_and_radicals(self) -> None:
        """(1) Fractions and root/sqrt expressions."""
        # Given: fraction and radical formula strings
        cases = [
            ("(x+1)/3", "frac(x+1, 3)"),
            ("1/2", "frac(1, 2)"),
            ("sqrt(13)", "sqrt(13)"),
            ("root(8, 3)", "root(3, 8)"),
            ("root(8,3)", "root(3, 8)"),
        ]
        for expr, expected in cases:
            # When: converting to Typst
            typst = to_typst(expr)
            # Then: output matches expected Typst markup
            self.assertEqual(typst, expected)

    def test_powers_and_inequalities(self) -> None:
        """(1) Powers, compound bases with brackets, and chained inequalities."""
        # Given: power expressions and inequalities
        cases = [
            ("x^2", "x^2"),
            ("(x-2)^2 <= 0", "lr((x-2))^2<=0"),
            ("-1 <= x < 3", "-1<=x<3"),
        ]
        for expr, expected in cases:
            # When: converting to Typst
            typst = to_typst(expr)
            # Then: output matches expected Typst markup
            self.assertEqual(typst, expected)

    def test_logarithms_and_constants(self) -> None:
        """(1) Subscript base logs and constant products."""
        # Given: base-2 log equation and pi formula
        cases = [
            ("log(8, 2) = 3", "log_(2) (8)=3"),
            ("log(8,2)=3", "log_(2) (8)=3"),
            ("pi*r^2", "pi r^2"),
        ]
        for expr, expected in cases:
            # When: converting to Typst
            typst = to_typst(expr)
            # Then: output matches expected Typst markup
            self.assertEqual(typst, expected)

    def test_connectors_coordinates_and_abs(self) -> None:
        """(1) Connectors (or, and, comma), ordered pair tuple, and abs."""
        # Given: formula alternatives, tuple, and absolute value
        cases = [
            ("x = 1 or x = 2", 'x=1 quad "또는" quad x=2'),
            ("x = 1 and y = 2", 'x=1 quad "그리고" quad y=2'),
            ("x = 1, y = 2", "x=1, y=2"),
            ("(2, -5)", "lr((2, -5))"),
            ("abs(x-1) = 2", "abs(x-1)=2"),
        ]
        for expr, expected in cases:
            # When: converting to Typst
            typst = to_typst(expr)
            # Then: output matches expected Typst markup
            self.assertEqual(typst, expected)

    def test_greek_identifiers_and_functions(self) -> None:
        """Greek symbols, multichar identifiers, and standard/op functions."""
        # Given: Greek words, multichar identifiers, factorials, and functions
        cases = [
            ("alpha + beta = theta", "alpha+beta=theta"),
            ("lam = 1", "lambda=1"),
            ("sin(x) + cos(x) = 1", "sin(x)+cos(x)=1"),
            ("ln(x) = 0", "ln(x)=0"),
            ("log(x) = 2", "log(x)=2"),
            ("exp(x)", "e^(x)"),
            ("exp(x) = 1", "e^(x)=1"),
            ("n!", "n!"),
            ("(n+1)!", "lr((n+1))!"),
            ("C(5, 2)", 'op("C")(5, 2)'),
            ("asin(x)", 'op("asin")(x)'),
        ]
        for expr, expected in cases:
            # When: converting to Typst
            typst = to_typst(expr)
            # Then: output matches expected Typst markup
            self.assertEqual(typst, expected)

    def test_unsupported_calculus_and_syntax_error(self) -> None:
        """Unsupported calculus and syntax errors safely return None."""
        # Given: calculus constructs (diff, integrate, limit, sum) and invalid syntax
        # When: converting
        # Then: returns None without raising exceptions
        self.assertIsNone(to_typst("diff(x^2, x)"))
        self.assertIsNone(to_typst("integrate(x, x)"))
        self.assertIsNone(to_typst("limit(x, x, 0)"))
        self.assertIsNone(to_typst("sum(k, k, 1, 10)"))
        self.assertIsNone(to_typst(">>> invalid <<<"))
        self.assertIsNone(to_typst(""))
        self.assertIsNone(to_typst("   "))

    def test_fixture_regression_latex_samples(self) -> None:
        """(3) Fixture regression over server/fixtures/latex_samples.json."""
        # Given: fixture samples file
        fixtures_path = Path(__file__).parents[1] / "fixtures" / "latex_samples.json"
        self.assertTrue(fixtures_path.exists(), f"Missing {fixtures_path}")
        with open(fixtures_path, encoding="utf-8") as f:
            data = json.load(f)

        latex_list = data.get("latex", [])
        self.assertGreater(len(latex_list), 0)

        # When: converting LaTeX -> open_math -> typst
        for latex_expr in latex_list:
            open_expr = latex_to_open(latex_expr)
            if open_expr is None:
                continue

            typst_res = to_typst(open_expr)
            # Then: to_typst returns str | None without exception
            self.assertTrue(
                typst_res is None or isinstance(typst_res, str),
                f"to_typst raised error or returned non-str for: {open_expr}",
            )

            omml_res = to_omml(open_expr)
            if omml_res is not None:
                # Then: if to_omml succeeded, to_typst must also succeed
                self.assertIsNotNone(
                    typst_res,
                    f"Mismatch on sample! to_omml succeeded but to_typst returned None.\n"
                    f"LaTeX: {latex_expr}\nopen_math: {open_expr}",
                )

    def test_multiplication_dot_and_fraction_constants(self) -> None:
        """Verify multiplication dot insertion and explicit fraction constant handling."""
        # 3 contract cases
        self.assertEqual(to_typst("4^(x) - 5 * 2^(x) + 4 = 0"), "4^x-5 dot 2^x+4=0")
        self.assertEqual(to_typst("4^(x) = 4 * 2^(x)"), "4^x=4 dot 2^x")
        self.assertEqual(to_typst("V = ((1)/(3)) pi * 3^(2) * 4"), "V=frac(1, 3) pi 3^2 dot 4")

        # Regressions: 2x (no dot), 3(x+1) (no dot), x/2 (single frac)
        self.assertEqual(to_typst("2x"), "2 x")
        self.assertNotIn("dot", to_typst("2x") or "")
        self.assertEqual(to_typst("3(x+1)"), "3 lr((x+1))")
        self.assertNotIn("dot", to_typst("3(x+1)") or "")
        # a number before a radical sign: 2√5 (a length label printed 2 · √5, live run I 2026-12-06)
        self.assertEqual(to_typst("2*sqrt(5)"), "2 sqrt(5)")
        # a primed point and a derivative keep their prime (live run I, 2026-12-06)
        self.assertEqual(to_typst("PF'=7"), "P F'=7")
        self.assertEqual(to_typst("f'(x)=2*x"), "f'(x)=2 x")
        self.assertEqual(to_typst("x/2"), "frac(x, 2)")

    def test_vectors_and_dot_products_keep_their_notation(self) -> None:
        """A vector gets an arrow and a written dot product stays a dot (2026-10-30)."""
        self.assertEqual(to_typst("vec(a)·vec(b)"), "accent(a, arrow) dot accent(b, arrow)")
        self.assertEqual(to_typst("vec(AB)"), "accent(AB, arrow)")
        self.assertEqual(to_typst("a·b"), "a dot b")


if __name__ == "__main__":
    unittest.main()
