"""The extract-stage semantic check against made-up facts in the shapes a transcribed exam produces.

No exam text: every relation and evidence string here is invented. The evidence is written the way a page
transcription writes the source (LaTeX inside `$`), the value the way the fact grammar writes it (`q/p`, `<=`).
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import IngestedProblem, SourceRef
from pipeline import HarnessPipeline, PipelineStop
from source_semantics import check_source_semantics


def status(evidence, key, value):
    return check_source_semantics(evidence, key, value)[0]


class RelationStatementTest(unittest.TestCase):
    """An open problem keys its facts freely; `relation` may carry the whole statement, not a sign (2026-11-17 miss)."""

    def test_a_statement_that_restates_the_evidence_in_the_fact_grammar_is_a_match(self):
        cases = [("k^3=u/v", "k^3=\\frac{u}{v}"),                       # fraction written as \frac in the source
                 ("k^3=u/v", "$k^3=\\dfrac{u}{v}$"),                     # display fraction, `$` kept in the quote
                 ("k^3 = u/v", "$k^3=\\frac{u}{v}$"),                    # spaces around `=`
                 ("k^{3}=u/v", "k^3=\\frac{u}{v}"),                      # braces around a one-character exponent
                 ("m^2-4m+1=0", "m^{2}-4m+1=0"),                         # same statement, braces only
                 ("w <= 3π", "$w \\le 3\\pi$"),                          # `<=` for \le, π for \pi
                 ("PQ=7", "$\\overline{\\mathrm{PQ}}=7$")]               # font and decoration wrappers
        for value, evidence in cases:
            with self.subTest(value=value):
                self.assertEqual(check_source_semantics(evidence, "relation", value),
                                 ("match", None, "notation_equivalence"))

    def test_a_statement_whose_sides_differ_by_more_than_notation_is_not_assessed(self):
        # The evidence check (pipeline._quoted) has already placed the quote in the source; only the sign can be held
        # against it here. None of these is a mismatch.
        cases = [("k^3=u/v", "$k^3=\\frac{u}{v}$일 때"),                # Korean particle glued to the formula
                 ("k^3=u/v", "$k^3=\\frac{u}{v}$이고 $u+v$는"),
                 ("5*w^2-9/4*w+1=0", "5w^2-\\frac{9}{4}w+1=0"),         # explicit `*` for implicit multiplication
                 ("2*k=10", "$2k=10$"),
                 ("w<=3", "$w \\le 3$이다")]
        for value, evidence in cases:
            with self.subTest(value=value):
                self.assertEqual(check_source_semantics(evidence, "relation", value),
                                 ("unsupported", None, "relation_statement_unassessed"))

    def test_a_statement_written_with_another_sign_than_the_evidence_is_a_mismatch(self):
        cases = [("w<3", "$w \\le 3$"), ("w=3", "$w < 3$"), ("k^3<u/v", "$k^3=\\frac{u}{v}$"),
                 ("k^3=u/v", "$k^3 \\ne \\frac{u}{v}$"), ("k != 0", "$k = 0$")]
        for value, evidence in cases:
            with self.subTest(value=value):
                result = check_source_semantics(evidence, "relation", value)
                self.assertEqual(result[:2], ("mismatch", "source_semantic_mismatch"), result)

    def test_the_catalog_convention_of_a_bare_sign_still_holds(self):
        self.assertEqual(status("k^3=\\frac{u}{v}", "relation", "="), "match")
        self.assertEqual(status("$w \\le 3$", "relation", "<="), "match")
        self.assertEqual(status("$w \\leq 3$", "relation", "≤"), "match")
        self.assertEqual(status("$w \\geq 3$", "relation", ">="), "match")
        self.assertEqual(status("$k \\ne 0$", "relation", "!="), "match")
        self.assertEqual(status("k^3=\\frac{u}{v}", "relation", "<"), "mismatch")
        self.assertEqual(status("$w \\le 3$", "relation", "="), "mismatch")
        self.assertEqual(status("$w \\le 3$", "relation", "<"), "mismatch")
        self.assertEqual(status("두 점을 지난다", "relation", "="), "unsupported")  # no sign in the evidence

    def test_the_sign_is_read_from_any_spelling(self):
        # Imported here, not at the top: added with the fix, so the tests above still run (and fail) on HEAD.
        from source_semantics import relation_sign

        for text, sign in [("a=b", "="), ("a<=b", "≤"), ("a \\le b", "≤"), ("a≦b", "≤"), ("a \\geqslant b", "≥"),
                           ("a != b", "≠"), ("a \\neq b", "≠"), ("0<x<1", "<"), ("5!=120", "="), ("n!/3!=20", "="),
                           ("u+v", None), ("", None)]:
            with self.subTest(text=text):
                self.assertEqual(relation_sign(text), sign)


class OtherKeysTest(unittest.TestCase):
    def test_any_key_matches_when_the_value_restates_the_evidence_in_other_notation(self):
        for key in ("condition", "equation", "given", "function", "expression"):
            with self.subTest(key=key):
                self.assertEqual(check_source_semantics("$k^3=\\dfrac{u}{v}$", key, "k^3=u/v"),
                                 ("match", None, "notation_equivalence"))

    def test_expression_rules_are_unchanged(self):
        self.assertEqual(status("2w+3=11", "expression", "2*w-8"), "match")       # left minus right
        self.assertEqual(status("w-2=0", "expression", "w-9"), "mismatch")        # a changed value
        self.assertEqual(status("w^2-4w-5<0", "expression", "w^2-4w-5"), "match")
        self.assertEqual(status("w^2-4w-5<=0", "expression", "w^2-4w-5"), "unsupported")  # as before: "=" in "<="
        self.assertEqual(status("5w^2-\\frac{9}{4}w+1=0", "expression", "5w^2-9/4w+1"), "unsupported")
        self.assertEqual(status("", "expression", "w"), "unsupported")
        self.assertEqual(status("w=1", "goal", 3), "unsupported")                  # a non-string value


class PipelineTest(unittest.TestCase):
    def test_an_open_problem_relation_fact_in_the_fact_grammar_passes_the_extract_check(self):
        # Given: an invented source line with a \frac fraction and a fact that restates it as q/p under key relation
        text = "상수 $k$에 대하여 $k^3=\\frac{u}{v}$일 때, $u+v$의 값을 구하시오."
        evidence = "$k^3=\\frac{u}{v}$"
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", None, output_dir=Path(temporary) / "artifacts")
            self.addCleanup(pipeline.store.close)
            ingested = IngestedProblem(text, SourceRef("document", text_span=[0, len(text)]))
            fact = {"id": "f1", "key": "relation", "value": "k^3=u/v", "origin": "explicit_text", "evidence": evidence,
                    "source": {"document_hash": "document", "page": 1, "crop": [0, 0, 1, 1], "text_span": None,
                               "image_ref": None}}
            output = {"problem_type": "open", "goal": "u+v", "unknowns": [], "multiple_problems": False, "facts": [fact]}
            # When
            facts = pipeline._check_facts(output, ingested)
            # Then: kept, with the source's own characters as evidence
            self.assertEqual((facts.facts[0].value, facts.facts[0].evidence), ("k^3=u/v", evidence))
            # And a statement with another sign is still refused
            wrong = {**output, "facts": [{**fact, "value": "k^3<u/v"}]}
            with self.assertRaises(PipelineStop) as caught:
                pipeline._check_facts(wrong, ingested)
            self.assertEqual(caught.exception.failure_code, "source_semantic_mismatch")


if __name__ == "__main__":
    unittest.main()
