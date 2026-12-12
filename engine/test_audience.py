"""Tests for curriculum targeted audience resolution, explore context, and audience checks."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audience import (
    audience_reports,
    audience_unit_guide,
    explore_audience_context,
    extraction_direction,
    problem_above_audience,
    resolve_audience,
)
from contracts import (
    CheckSpec,
    ContractError,
    ExtractedFacts,
    Fact,
    GeneratedPath,
    GeneratedStep,
    SourceRef,
)
from curriculum_levels import AUDIENCES, audience_label


class TestAudience(unittest.TestCase):
    def _sample_source(self) -> SourceRef:
        return SourceRef(document_hash="a" * 64, page=1, crop=[0.0, 0.0, 1.0, 1.0], text_span=[0, 10])

    def _sample_facts(self, audience: str = "common1") -> ExtractedFacts:
        fact = Fact(
            id="F1",
            key="expression",
            value="x^2-5*x+6",
            origin="explicit_text",
            evidence="x^2-5x+6=0",
            source=self._sample_source(),
        )
        return ExtractedFacts(
            problem_type="quadratic_equation",
            goal="x",
            facts=[fact],
            unknowns=[],
            multiple_problems=False,
            audience=audience,
        )

    def test_resolve_audience_precedence(self):
        facts = self._sample_facts(audience="common1")

        # 1. Known audience in direction takes precedence over facts.audience
        direction = {"audience": "m1s1"}
        self.assertEqual(resolve_audience(direction, facts), "m1s1")

        direction2 = {"audience": "h3"}
        self.assertEqual(resolve_audience(direction2, facts), "h3")

        # A course id saved before ADR-006 amendment 3 reads as the semester that replaced it
        self.assertEqual(resolve_audience({"audience": "algebra"}, facts), "h2s1")

        # 2. Unknown audience in direction falls back to facts.audience (an old course estimate reads as its stage)
        direction_unknown = {"audience": "beginner"}
        self.assertEqual(resolve_audience(direction_unknown, facts), "h1s1")

        direction_invalid = {"audience": "not_an_id"}
        self.assertEqual(resolve_audience(direction_invalid, facts), "h1s1")

        # 3. Empty or None direction falls back to facts.audience
        self.assertEqual(resolve_audience({}, facts), "h1s1")
        self.assertEqual(resolve_audience(None, facts), "h1s1")

        # 4. Fallback uses facts.audience when different
        facts_m3s1 = self._sample_facts(audience="m3s1")
        self.assertEqual(resolve_audience({}, facts_m3s1), "m3s1")

    def test_explore_audience_context_contains_prior_and_label(self):
        # Look up expected label for m3s1
        expected_label = next(a["label"] for a in AUDIENCES if a["id"] == "m3s1")
        ctx = explore_audience_context("m3s1")

        # Must contain the label
        self.assertEqual(ctx["audience"], expected_label)

        # Must contain PRIOR in standards list
        standards_codes = [s["code"] for s in ctx["standards"]]
        self.assertIn("PRIOR", standards_codes)

        # Must contain rule text
        self.assertIn("audience_rules", ctx)
        self.assertIn("PRIOR", ctx["audience_rules"])
        self.assertIn("standard", ctx["audience_rules"])

    def test_a_focused_class_is_offered_the_class_list_and_told_what_the_focus_is(self):
        # 2022 수능 dogfood (2026-12-13): a 미적분 problem (h3@22) was offered no 대수 or 공통수학2 standard, and
        # the same problem got another list when its estimated semester changed between runs
        whole, focused = explore_audience_context("h3"), explore_audience_context("h3@22")
        self.assertEqual(focused["standards"], whole["standards"])
        self.assertEqual(whole["audience"], "고3·수능")
        self.assertEqual(focused["audience"],
                         "고3·수능 (audience_id h3@22: @22 is this problem's own semester, 고3, explained in full)")
        for code in ("[10공수2-03-03]", "[12대수03-03]", "[12대수02-03]"):
            step = GeneratedStep(id="s1", move="equation", claim="c", math="", depends_on=[], checks=[], standard=code)
            path = GeneratedPath(id="p1", name="풀이", moves=["equation"], steps=[step], final_answer="1")
            self.assertEqual([r for r in audience_reports(path, "h3@22") if r.status == "fail"], [], code)

    def test_audience_rules_name_what_the_class_may_not_use(self):
        middle2 = explore_audience_context("m2")["audience_rules"]
        self.assertIn("never use: the root sign", middle2)
        self.assertIn("never sqrt(16)", middle2)
        middle3 = explore_audience_context("m3s1")["audience_rules"]
        self.assertNotIn("never sqrt(16)", middle3)
        self.assertIn("use only when the problem itself is about it: trigonometric ratios", middle3)

    def test_audience_reports_standard_levels(self):
        # A step with standard "[9수02-20]" and math "x^2-5x+6=0"
        step = GeneratedStep(
            id="s1",
            move="equation",
            claim="이차방정식 풀이",
            math="x^2-5x+6=0",
            depends_on=[],
            checks=[CheckSpec(kind="equation", parameters={}, source_fact_ids=["F1"])],
            standard="[9수02-20]",
        )
        path = GeneratedPath(
            id="p1",
            name="인수분해 풀이",
            moves=["equation"],
            steps=[step],
            final_answer="x=2",
        )

        # Passes for m3s1
        reports_m3s1 = audience_reports(path, "m3s1")
        fail_reports_m3s1 = [r for r in reports_m3s1 if r.status == "fail"]
        self.assertEqual(fail_reports_m3s1, [], f"Expected pass for m3s1, got {fail_reports_m3s1}")

        # Fails ("above") for m2s2
        reports_m2s2 = audience_reports(path, "m2s2")
        fail_reports_m2s2 = [r for r in reports_m2s2 if r.status == "fail"]
        self.assertEqual(len(fail_reports_m2s2), 1)
        self.assertEqual(fail_reports_m2s2[0].target, "p1/s1")
        self.assertEqual(fail_reports_m2s2[0].kind, "audience")
        self.assertIn("above", fail_reports_m2s2[0].evidence)
        label_m2s2 = next(a["label"] for a in AUDIENCES if a["id"] == "m2s2")
        self.assertIn(label_m2s2, fail_reports_m2s2[0].evidence)

    def test_audience_reports_ops_message(self):
        # A step with math "diff(x^3,x)=3x^2"
        step = GeneratedStep(
            id="s1",
            move="equation",
            claim="도함수 계산",
            math="diff(x^3,x)=3x^2",
            depends_on=[],
            checks=[CheckSpec(kind="equation", parameters={}, source_fact_ids=["F1"])],
            standard="PRIOR",
        )
        path = GeneratedPath(
            id="p1",
            name="미분 풀이",
            moves=["equation"],
            steps=[step],
            final_answer="3*x^2",
        )

        reports = audience_reports(path, "common1")
        fail_reports = [r for r in reports if r.status == "fail"]
        self.assertEqual(len(fail_reports), 1)
        self.assertEqual(fail_reports[0].target, "p1/s1")
        self.assertEqual(fail_reports[0].kind, "audience")
        self.assertIn("diff", fail_reports[0].evidence)
        self.assertIn("has not learned", fail_reports[0].evidence)
        self.assertIn(audience_label("common1"), fail_reports[0].evidence)

    def test_audience_reports_unknown_standard(self):
        # An unknown standard "[9수99-99]"
        step = GeneratedStep(
            id="s1",
            move="equation",
            claim="미지수 계산",
            math="x=1",
            depends_on=[],
            checks=[CheckSpec(kind="equation", parameters={}, source_fact_ids=["F1"])],
            standard="[9수99-99]",
        )
        path = GeneratedPath(
            id="p1",
            name="풀이",
            moves=["equation"],
            steps=[step],
            final_answer="x=1",
        )

        reports = audience_reports(path, "m3s1")
        fail_reports = [r for r in reports if r.status == "fail"]
        self.assertEqual(len(fail_reports), 1)
        self.assertEqual(fail_reports[0].target, "p1/s1")
        self.assertEqual(fail_reports[0].kind, "audience_code")
        self.assertEqual(fail_reports[0].evidence, "standard [9수99-99] is not in the offered list; write PRIOR for anything older")

    def test_backward_compatible_parsing(self):
        # ExtractedFacts parses old dict without "audience" and defaults to "common1"
        source_dict = {
            "document_hash": "b" * 64,
            "page": 1,
            "crop": [0.0, 0.0, 1.0, 1.0],
            "text_span": [0, 5],
            "image_ref": None,
        }
        fact_dict = {
            "id": "F1",
            "key": "expression",
            "value": "2*x=4",
            "origin": "explicit_text",
            "evidence": "2x=4",
            "source": source_dict,
        }
        old_facts_dict = {
            "problem_type": "linear_equation",
            "goal": "방정식 풀기",
            "facts": [fact_dict],
            "unknowns": [],
            "multiple_problems": False,
        }
        facts = ExtractedFacts.from_dict(old_facts_dict)
        self.assertEqual(facts.audience, "h1s1")
        # A recorded estimate with a pre-amendment course id parses as its stage
        self.assertEqual(ExtractedFacts.from_dict(dict(old_facts_dict, audience="calculus1")).audience, "h2s2")

        # Unknown audience rejected with ContractError
        bad_facts_dict = dict(old_facts_dict, audience="invalid_audience_level")
        with self.assertRaises(ContractError):
            ExtractedFacts.from_dict(bad_facts_dict)

        # GeneratedPath parses old dict without "standard" on steps, defaulting to "PRIOR"
        old_path_dict = {
            "id": "p1",
            "name": "방정식 풀이",
            "moves": ["equation"],
            "steps": [
                {
                    "id": "s1",
                    "move": "equation",
                    "claim": "2로 나누기",
                    "math": "x=2",
                    "depends_on": [],
                    "checks": [{"kind": "equation", "parameters": {}, "source_fact_ids": ["F1"]}],
                }
            ],
            "final_answer": "x=2",
        }
        path = GeneratedPath.from_dict(old_path_dict)
        self.assertEqual(path.steps[0].standard, "PRIOR")

    def test_audience_unit_guide_covers_units(self):
        guide = {g["id"]: g for g in audience_unit_guide()}
        self.assertEqual(len(guide), 11)
        self.assertIn("이차방정식", guide["m3s1"]["covers"])
        self.assertIn("조합의 개념", guide["h1s1"]["covers"])
        self.assertIn("이차부등식", guide["h1s1"]["covers"])
        self.assertIn("중복조합", guide["h2s2"]["covers"])
        self.assertNotIn("조합의 개념", guide["h2s2"]["covers"])
        # A 2015-curriculum paper finds its course under the semester it is taught in
        self.assertIn("수학Ⅱ", guide["h2s2"]["label"])
        self.assertIn("수학Ⅰ", guide["h2s1"]["label"])

    def test_extraction_direction_drops_audience(self):
        direction = {"audience": "m3s1", "frame": "standard", "granularity": "normal"}
        self.assertEqual(extraction_direction(direction), {"frame": "standard", "granularity": "normal"})
        self.assertIn("audience", direction)

    def test_problem_above_audience(self):
        self.assertEqual(problem_above_audience(self._sample_facts("h2s2"), "m3s1"), "h2s2")
        self.assertIsNone(problem_above_audience(self._sample_facts("m2s1"), "h1s1"))
        # The ceiling is the end of the grade: a 2학기 problem is not above a 1학기 class
        self.assertIsNone(problem_above_audience(self._sample_facts("h2s2"), "h2s1"))
        self.assertEqual(problem_above_audience(self._sample_facts("h3"), "h2"), "h3")


if __name__ == "__main__":
    unittest.main()
