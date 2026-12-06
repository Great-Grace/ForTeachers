"""Tests for Word OMML generation from open math formula strings."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from xml.dom import minidom

from server.latex_input import latex_to_open
from server.omml import to_omml


def _parse_omml(omml_str: str) -> minidom.Document:
    """Parse OMML inside a namespace-declaring root element."""
    xml_doc = (
        '<root xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        f"{omml_str}</root>"
    )
    return minidom.parseString(xml_doc)


def _extract_text_with_brackets(node: minidom.Node) -> str:
    """Extract formula text including delimiter brackets (m:d) and m:t contents."""
    if node.nodeType == node.TEXT_NODE:
        return node.nodeValue or ""
    if node.nodeName == "m:t":
        return "".join(c.nodeValue for c in node.childNodes if c.nodeType == c.TEXT_NODE)
    if node.nodeName == "m:d":
        beg, end = "(", ")"
        for child in node.childNodes:
            if child.nodeName == "m:dPr":
                for prop in child.childNodes:
                    if prop.nodeName == "m:begChr" and prop.hasAttribute("m:val"):
                        beg = prop.getAttribute("m:val")
                    elif prop.nodeName == "m:endChr" and prop.hasAttribute("m:val"):
                        end = prop.getAttribute("m:val")
        e_nodes = [c for c in node.childNodes if c.nodeName == "m:e"]
        inner = "".join(_extract_text_with_brackets(e) for e in e_nodes)
        return f"{beg}{inner}{end}"
    return "".join(_extract_text_with_brackets(c) for c in node.childNodes)


def _extract_t_nodes(node: minidom.Node) -> str:
    """Concatenate all m:t text values directly."""
    if hasattr(node, "getElementsByTagName"):
        elements = node.getElementsByTagName("m:t")
        return "".join(
            t.firstChild.nodeValue
            for t in elements
            if t.firstChild and t.firstChild.nodeValue
        )
    return ""


class TestOMML(unittest.TestCase):
    """Test suite for open math to OMML conversion."""

    # Implementation rule: minus sign is unified to ASCII '-' (not U+2212).

    def test_text_and_parsing_basic_equations(self) -> None:
        """(1) Well-formed XML and (2) text contents with unified ASCII '-' minus sign."""
        # Given: simple linear equations
        cases = [
            ("x = 2", "x=2"),
            ("2x + 3 = 7", "2x+3=7"),
            ("4(x+1) - 3(x-2) = 12", "4(x+1)-3(x-2)=12"),
        ]
        for expr, expected in cases:
            # When: converting to OMML
            omml = to_omml(expr)
            # Then: output is valid XML wrapped in <m:oMath>
            self.assertIsNotNone(omml)
            assert omml is not None
            self.assertTrue(omml.startswith("<m:oMath>") and omml.endswith("</m:oMath>"))
            dom = _parse_omml(omml)
            text = _extract_text_with_brackets(dom)
            self.assertEqual(text, expected)

    def test_structures_fractions_and_roots(self) -> None:
        """(3) Structural verification: fractions and radicals."""
        # Given: fraction and radical expressions
        # When: converting 1/2 and (x+1)/3
        omml_half = to_omml("1/2")
        omml_frac = to_omml("(x+1)/3")
        # Then: both contain <m:f> elements
        self.assertIsNotNone(omml_half)
        self.assertIsNotNone(omml_frac)
        assert omml_half is not None
        assert omml_frac is not None
        dom_half = _parse_omml(omml_half)
        dom_frac = _parse_omml(omml_frac)
        self.assertGreater(len(dom_half.getElementsByTagName("m:f")), 0)
        self.assertGreater(len(dom_frac.getElementsByTagName("m:f")), 0)

        # Given: sqrt(13) and root(8, 3)
        # When: converting
        omml_sqrt = to_omml("sqrt(13)")
        omml_root = to_omml("root(8, 3)")
        # Then: sqrt(13) has m:rad with degHide; root(8,3) has deg with 3
        self.assertIsNotNone(omml_sqrt)
        self.assertIsNotNone(omml_root)
        assert omml_sqrt is not None
        assert omml_root is not None
        dom_sqrt = _parse_omml(omml_sqrt)
        dom_root = _parse_omml(omml_root)
        deg_hides = dom_sqrt.getElementsByTagName("m:degHide")
        self.assertEqual(len(deg_hides), 1)
        self.assertEqual(deg_hides[0].getAttribute("m:val"), "1")
        degs = dom_root.getElementsByTagName("m:deg")
        self.assertEqual(len(degs), 1)
        self.assertEqual(_extract_t_nodes(degs[0]), "3")

    def test_structures_powers_log_relations_and_connectors(self) -> None:
        """(3) Structural verification: powers, logs, relations, and connectors."""
        # Given: power expression x^2
        # When: converting x^2
        omml_pow = to_omml("x^2")
        # Then: contains <m:sSup>
        self.assertIsNotNone(omml_pow)
        assert omml_pow is not None
        dom_pow = _parse_omml(omml_pow)
        self.assertGreater(len(dom_pow.getElementsByTagName("m:sSup")), 0)

        # Given: log with base log(8, 2) = 3
        # When: converting log(8, 2) = 3
        omml_log = to_omml("log(8, 2) = 3")
        # Then: contains <m:sSub> with sub tag containing 2
        self.assertIsNotNone(omml_log)
        assert omml_log is not None
        dom_log = _parse_omml(omml_log)
        self.assertGreater(len(dom_log.getElementsByTagName("m:sSub")), 0)
        subs = dom_log.getElementsByTagName("m:sub")
        self.assertEqual(len(subs), 1)
        self.assertEqual(_extract_t_nodes(subs[0]), "2")

        # Given: chained inequality -1 <= x < 3
        # When: converting
        omml_ineq = to_omml("-1 <= x < 3")
        # Then: contains ≤ and <
        self.assertIsNotNone(omml_ineq)
        assert omml_ineq is not None
        dom_ineq = _parse_omml(omml_ineq)
        raw_text = _extract_t_nodes(dom_ineq)
        self.assertIn("≤", raw_text)
        self.assertIn("<", raw_text)

        # Given: disjunction x = 1 or x = 2
        # When: converting
        omml_or = to_omml("x = 1 or x = 2")
        # Then: contains Korean connector ' 또는 '
        self.assertIsNotNone(omml_or)
        assert omml_or is not None
        dom_or = _parse_omml(omml_or)
        self.assertIn(" 또는 ", _extract_t_nodes(dom_or))

    def test_coordinates_and_abs(self) -> None:
        """Verify tuple/coordinates (2, -5) and abs(x)."""
        # Given: coordinates and abs
        # When: converting (2, -5) and abs(x)
        omml_coord = to_omml("(2, -5)")
        omml_abs = to_omml("abs(x)")
        # Then: both parse cleanly with expected delimiter attributes
        self.assertIsNotNone(omml_coord)
        self.assertIsNotNone(omml_abs)
        assert omml_coord is not None
        assert omml_abs is not None
        dom_coord = _parse_omml(omml_coord)
        dom_abs = _parse_omml(omml_abs)
        self.assertEqual(_extract_text_with_brackets(dom_coord), "(2, -5)")
        self.assertEqual(_extract_text_with_brackets(dom_abs), "|x|")

    def test_unsupported_calculus_and_syntax_error(self) -> None:
        """Verify NotImplementedError and MathSyntaxError return None safely."""
        # Given: calculus constructs (diff, integrate, limit, sum) and invalid syntax
        # When: converting
        # Then: returns None without raising exceptions
        self.assertIsNone(to_omml("diff(x^2, x)"))
        self.assertIsNone(to_omml("integrate(x, x)"))
        self.assertIsNone(to_omml("limit(x, x, 0)"))
        self.assertIsNone(to_omml("sum(k, k, 1, 10)"))
        self.assertIsNone(to_omml(">>> invalid <<<"))
        self.assertIsNone(to_omml(""))
        self.assertIsNone(to_omml("   "))

    def test_fixture_regression_latex_samples(self) -> None:
        """(4) Regression over server/fixtures/latex_samples.json (>=95% success)."""
        # Given: fixture samples file
        fixtures_path = Path(__file__).parents[1] / "fixtures" / "latex_samples.json"
        self.assertTrue(fixtures_path.exists(), f"Missing {fixtures_path}")
        with open(fixtures_path, encoding="utf-8") as f:
            data = json.load(f)

        latex_list = data.get("latex", [])
        self.assertGreater(len(latex_list), 0)

        # When: converting LaTeX -> open_math -> OMML
        calculus_keywords = (
            r"\int", r"\lim", r"\sum", r"\frac{d}{d}",
            r"\mathbb{R}", r"\varnothing", "∅",
        )
        eligible_count = 0
        success_count = 0
        failures: list[tuple[str, str]] = []

        for latex_expr in latex_list:
            if any(k in latex_expr for k in calculus_keywords):
                continue
            open_expr = latex_to_open(latex_expr)
            if open_expr is None:
                continue

            eligible_count += 1
            omml = to_omml(open_expr)
            if omml is not None:
                try:
                    _parse_omml(omml)
                    success_count += 1
                except Exception as exc:  # noqa: BLE001
                    failures.append((latex_expr, f"XML Parse error: {exc}"))
            else:
                failures.append((latex_expr, f"Returned None for open_math: {open_expr}"))

        # Then: at least 95% of non-calculus samples succeed
        self.assertGreater(eligible_count, 0)
        success_ratio = success_count / eligible_count
        msg = (
            f"Success ratio {success_ratio:.2%} ({success_count}/{eligible_count}) < 95%. "
            f"Sample failures: {failures[:5]}"
        )
        self.assertGreaterEqual(success_ratio, 0.95, msg)

    def test_multiplication_dot_and_fraction_constants(self) -> None:
        """Verify multiplication dot insertion and explicit fraction constant handling."""
        def t_list(dom: minidom.Document) -> list[str]:
            return [
                t.firstChild.nodeValue
                for t in dom.getElementsByTagName("m:t")
                if t.firstChild and t.firstChild.nodeValue
            ]

        # Case 1: 4^(x) - 5 * 2^(x) + 4 = 0
        dom1 = _parse_omml(to_omml("4^(x) - 5 * 2^(x) + 4 = 0") or "")
        t1 = t_list(dom1)
        self.assertIn("⋅", t1)
        self.assertEqual(t1, ["4", "x", "-", "5", "⋅", "2", "x", "+", "4", "=", "0"])

        # Case 2: 4^(x) = 4 * 2^(x)
        dom2 = _parse_omml(to_omml("4^(x) = 4 * 2^(x)") or "")
        t2 = t_list(dom2)
        self.assertIn("⋅", t2)
        self.assertEqual(t2, ["4", "x", "=", "4", "⋅", "2", "x"])

        # Case 3: V = ((1)/(3)) pi * 3^(2) * 4
        dom3 = _parse_omml(to_omml("V = ((1)/(3)) pi * 3^(2) * 4") or "")
        t3 = t_list(dom3)
        self.assertIn("⋅", t3)
        fracs3 = dom3.getElementsByTagName("m:f")
        self.assertEqual(len(fracs3), 1)
        self.assertEqual(_extract_t_nodes(fracs3[0].getElementsByTagName("m:num")[0]), "1")
        self.assertEqual(t3, ["V", "=", "1", "3", "π", "3", "2", "⋅", "4"])

        # Regressions: 2x (no dot), 3(x+1) (no dot), x/2 (single frac)
        self.assertNotIn("⋅", _extract_t_nodes(_parse_omml(to_omml("2x") or "")))
        dom_paren = _parse_omml(to_omml("3(x+1)") or "")
        self.assertNotIn("⋅", _extract_t_nodes(dom_paren))
        self.assertEqual(_extract_text_with_brackets(dom_paren), "3(x+1)")

        dom_half = _parse_omml(to_omml("x/2") or "")
        fracs_half = dom_half.getElementsByTagName("m:f")
        self.assertEqual(len(fracs_half), 1)
        self.assertEqual(_extract_t_nodes(fracs_half[0].getElementsByTagName("m:num")[0]), "x")
        self.assertEqual(_extract_t_nodes(fracs_half[0].getElementsByTagName("m:den")[0]), "2")


if __name__ == "__main__":
    unittest.main()
