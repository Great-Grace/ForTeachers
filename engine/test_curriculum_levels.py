"""
Tests for curriculum level mapping, audience density, and formula operation checking (ADR-006).
"""

import json
import unittest
from pathlib import Path

from curriculum_levels import (
    AUDIENCES,
    LEVELS,
    OP_CONCEPTS,
    OP_LEVELS,
    PRIOR,
    STAGES,
    above_audience_ops,
    audience_ceiling,
    audience_label,
    audience_level,
    audience_op_limits,
    audience_spec,
    density,
    focus_audience,
    level_of,
    normalize_audience,
    recent_standards,
)


class TestCurriculumLevels(unittest.TestCase):
    def test_op_levels_integrity(self):
        # Given the OP_LEVELS catalog
        # When inspecting operator baseline levels
        # Then each key maps to its expected minimum level
        self.assertEqual(OP_LEVELS["abs"], 12)
        self.assertEqual(OP_LEVELS["gcd"], 12)
        self.assertEqual(OP_LEVELS["lcm"], 12)
        self.assertEqual(OP_LEVELS["pi"], 13)
        self.assertEqual(OP_LEVELS["sqrt"], 16)
        self.assertEqual(OP_LEVELS["root"], 16)
        self.assertEqual(OP_LEVELS["sin"], 17)
        self.assertEqual(OP_LEVELS["i"], 18)
        self.assertEqual(OP_LEVELS["log"], 20)
        self.assertEqual(OP_LEVELS["diff"], 21)
        self.assertEqual(OP_LEVELS["exp"], 22)
        self.assertEqual(OP_LEVELS["asin"], 99)

    def test_levels_coverage_and_known_codes(self):
        # Given math_2022.json containing curriculum standards
        math_path = Path(__file__).resolve().parent / "curriculum" / "math_2022.json"
        with open(math_path, "r", encoding="utf-8") as f:
            math_data = json.load(f)
        standards = math_data.get("standards", [])

        # When verifying that every code has an entry in LEVELS
        # Then all standard codes have a valid integer level
        self.assertGreater(len(standards), 0)
        for std in standards:
            code = std["code"]
            self.assertIn(code, LEVELS)
            lvl = level_of(code)
            self.assertIsInstance(lvl, int)

        # And known anchor codes match their expected levels exactly
        self.assertEqual(level_of("[9수02-20]"), 16)
        self.assertEqual(level_of("[9수03-15]"), 15)
        self.assertEqual(level_of("[10공수1-02-03]"), 18)
        self.assertEqual(level_of("[12미적Ⅰ-02-04]"), 21)
        self.assertEqual(level_of("[6수01-05]"), 11)

        # And an unknown code raises KeyError
        with self.assertRaises(KeyError):
            level_of("[unknown-code]")

    def test_audiences_integrity(self):
        # Given the AUDIENCES catalog
        # When checking audience IDs and levels
        # Then all IDs are unique, each audience starts no later than its ceiling, starts are non-decreasing,
        # and every stage a problem can be estimated at is itself an audience
        audience_ids = [a["id"] for a in AUDIENCES]
        self.assertEqual(len(audience_ids), len(set(audience_ids)))
        for audience in AUDIENCES:
            self.assertLessEqual(audience["lo"], audience["hi"], audience["id"])
        ceilings = [a["hi"] for a in AUDIENCES]
        self.assertEqual(ceilings, sorted(ceilings))
        self.assertLessEqual({s["id"] for s in STAGES}, set(audience_ids))
        self.assertEqual([s["level"] for s in STAGES], sorted({s["level"] for s in STAGES}))

        # And audience_level returns expected levels for known IDs
        self.assertEqual(audience_level("m1s1"), 12)
        self.assertEqual(audience_level("m3s1"), 16)
        self.assertEqual(audience_level("common1"), 18)
        self.assertEqual(audience_level("algebra"), 20)
        self.assertEqual(audience_level("calculus1"), 21)
        # 고3·수능 (the successor of 기하 and 미적분Ⅱ) explains from 고2-1 on, since a 수능 paper starts at 수학Ⅰ
        self.assertEqual(audience_level("geometry"), 20)
        self.assertEqual(audience_level("h3@22"), 22)

        # And unknown audience raises KeyError
        with self.assertRaises(KeyError):
            audience_level("unknown_audience")

    def test_grade_audiences_and_problem_focus(self):
        # Given the semester and whole-grade audiences of ADR-006 amendment 3
        # Then the ceiling is the end of the grade, whatever semester is picked
        self.assertEqual([audience_ceiling(a) for a in ("h2s1", "h2s2", "h2", "h3", "m1s1")], [21, 21, 21, 22, 13])
        # And a problem's own semester is explained in full, clamped into the audience
        self.assertEqual(focus_audience("h3", "h2s1"), "h3")        # 수학Ⅰ problem in a 수능 paper: lo is already 20
        self.assertEqual(focus_audience("h3", "h2s2"), "h3@21")     # 수학Ⅱ problem
        self.assertEqual(focus_audience("h3", "h1s2"), "h3")        # 고1 content folds as review below 고2-1
        self.assertEqual(focus_audience("h2s1", "h3"), "h2s1@21")   # an estimate above the grade stops at its end
        self.assertEqual(focus_audience("m2s1", None), "m2s1")
        self.assertEqual(focus_audience("calculus2", "calculus1"), "h3@21")  # legacy ids on both sides
        # So a 수학Ⅱ step is full and a 수학Ⅰ step brief in a 수능 explanation of a 수학Ⅱ problem
        self.assertEqual(density("[12미적Ⅰ-02-01]", "h3@21"), "full")
        self.assertEqual(density("[12대수01-01]", "h3@21"), "brief")
        self.assertEqual(density("[12대수01-01]", "h3"), "full")
        # And content from the second semester of the grade is allowed for a first-semester class
        self.assertEqual(density("[12미적Ⅰ-02-01]", "h2s1"), "full")
        self.assertEqual(density("[12미적Ⅱ-01-01]", "h2s1"), "above")
        # A focus outside the audience is not an audience
        with self.assertRaises(KeyError):
            audience_spec("h2s1@19")
        self.assertEqual(audience_label("calculus1"), "고2-2")
        self.assertEqual(normalize_audience("m2s1"), "m2s1")

    def test_density_calculations(self):
        # Given standard codes and audience IDs
        # When evaluating density for various audience-standard pairings
        # Then density matches "full", "brief", "fold", and "above" rules
        self.assertEqual(density("[9수02-20]", "m3s1"), "full")
        self.assertEqual(density("[9수02-20]", "common1"), "fold")
        self.assertEqual(density("[9수02-20]", "m2s2"), "above")
        self.assertEqual(density("[10공수1-02-03]", "common2"), "brief")
        self.assertEqual(density(PRIOR, "m3s1"), "fold")
        self.assertEqual(density(PRIOR, "common1"), "fold")

        # And unknown code or audience raises KeyError
        with self.assertRaises(KeyError):
            density("[unknown-code]", "m3s1")
        with self.assertRaises(KeyError):
            density("[9수02-20]", "unknown_audience")
        with self.assertRaises(KeyError):
            density(PRIOR, "unknown_audience")

    def test_recent_standards_m3s1(self):
        # Given audience "m3s1" (level 16)
        # When retrieving recent standards
        recent = recent_standards("m3s1")
        codes = [item["code"] for item in recent]

        # Then it includes level 16 and level 15 standards, but excludes level 14 and elementary
        self.assertIn("[9수02-20]", codes)  # level 16
        self.assertIn("[9수03-15]", codes)  # level 15
        self.assertNotIn("[9수02-13]", codes)  # level 14
        self.assertTrue(all(not c.startswith("[6수") for c in codes))
        self.assertTrue(all(not c.startswith("[2수") for c in codes))
        self.assertTrue(all(not c.startswith("[4수") for c in codes))

        # And returned items only have "code" and "text"
        for item in recent:
            self.assertEqual(set(item.keys()), {"code", "text"})

        # And standards are ordered by level ascending, then code ascending
        for i in range(len(recent) - 1):
            lvl_a = level_of(recent[i]["code"])
            lvl_b = level_of(recent[i + 1]["code"])
            code_a = recent[i]["code"]
            code_b = recent[i + 1]["code"]
            self.assertTrue(
                (lvl_a < lvl_b) or (lvl_a == lvl_b and code_a <= code_b),
                f"Order violation: ({lvl_a}, {code_a}) > ({lvl_b}, {code_b})",
            )

        # And unknown audience raises KeyError
        with self.assertRaises(KeyError):
            recent_standards("unknown_audience")

    def test_recent_standards_do_not_follow_the_focus(self):
        # The list is the class's: the problem's own semester (after @) changes the density, not what is offered
        self.assertEqual(recent_standards("h3@22"), recent_standards("h3"))
        self.assertEqual(recent_standards("h3@21"), recent_standards("h3"))
        self.assertEqual(recent_standards("h2s1@21"), recent_standards("h2s1"))
        codes = {item["code"] for item in recent_standards("h3@22")}
        self.assertTrue({"[12대수03-03]", "[12대수02-03]", "[10공수2-03-03]"} <= codes)
        self.assertEqual(density("[12대수03-03]", "h3@22"), "fold")  # the focus still decides the density
        with self.assertRaises(KeyError):
            recent_standards("h3@19")  # a focus outside the class

    def test_above_audience_ops_spec_cases(self):
        # Given test formulas from specification
        # When checking above-audience operations
        # Then the returned sorted lists match expected outputs
        self.assertEqual(
            above_audience_ops("diff(x^3,x)=3x^2", "m3s1"),
            ["diff"],
        )
        self.assertEqual(
            above_audience_ops("sqrt(2)*x", "m3s1"),
            [],
        )
        self.assertEqual(
            above_audience_ops("sin(pi/6)=1/2", "m3s2"),
            ["sin"],
        )
        self.assertEqual(
            above_audience_ops("sin(A)=3/5", "m3s2"),
            [],
        )
        self.assertEqual(
            above_audience_ops("x^2+2x+i", "m3s1"),
            ["i"],
        )
        self.assertEqual(
            above_audience_ops("C(5,2)", "m3s1"),
            ["C"],
        )
        self.assertEqual(
            above_audience_ops("2C+1", "m3s1"),
            [],
        )
        self.assertEqual(
            above_audience_ops("exp(x)", "calculus1"),
            ["exp"],
        )

    def test_above_audience_ops_additional_rules(self):
        # Given formulas with root, combinations, permutations, homogeneous products, and pi
        # When evaluating above_audience_ops across different audience levels
        # Then effective levels and syntax constraints are properly enforced
        # root(x, n) with literal n != 2 -> level 20
        self.assertEqual(above_audience_ops("root(x, 3)", "m3s1"), ["root"])
        self.assertEqual(above_audience_ops("root(x, 2)", "m3s1"), [])
        self.assertEqual(above_audience_ops("root(x)", "m3s1"), [])
        self.assertEqual(above_audience_ops("root(x, 3)", "algebra"), [])

        # Permutations P and Homogeneous products H directly followed by "("
        self.assertEqual(above_audience_ops("P(5,2)", "m3s1"), ["P"])
        self.assertEqual(above_audience_ops("2P+1", "m3s1"), [])
        self.assertEqual(above_audience_ops("H(3,2)", "common1"), ["H"])
        self.assertEqual(above_audience_ops("2H+1", "common1"), [])
        self.assertEqual(above_audience_ops("H(3,2)", "probability"), [])

        # asin/acos/atan level 99
        self.assertEqual(above_audience_ops("asin(x)", "geometry"), ["asin"])
        self.assertEqual(above_audience_ops("atan(x)", "geometry"), ["atan"])

        # pi standalone level 13: a 중1-1 class may use what the rest of 중1 teaches (ADR-006 amendment 3)
        self.assertEqual(above_audience_ops("pi + 1", "m1s1"), [])
        self.assertEqual(above_audience_ops("pi + 1", "m1s2"), [])

        # Unknown audience raises KeyError
        with self.assertRaises(KeyError):
            above_audience_ops("x + 1", "unknown_audience")



class OpConceptTests(unittest.TestCase):
    """The explore instruction's allow/forbid lists come from the checker's own table (ADR-016 B2)."""

    def test_every_operation_from_middle_school_3_on_is_named_in_a_group(self):
        named = {op for _, ops, _ in OP_CONCEPTS for op in ops}
        self.assertEqual({op for op, level in OP_LEVELS.items() if level >= 16} - named, set())

    def test_a_group_is_at_the_level_the_checker_rejects(self):
        for name, ops, level in OP_CONCEPTS:
            with self.subTest(name=name):
                formula = f"{ops[0]}(pi/6)" if level == 20 and ops[0] == "sin" else f"{ops[0]}(x)"
                if ops[0] in ("i", "e", "oo"):
                    formula = f"x+{ops[0]}"
                below = next(a["id"] for a in reversed(AUDIENCES) if a["hi"] < level) if level > 13 else None
                if below:
                    self.assertIn(ops[0], above_audience_ops(formula, below))
                at = next((a["id"] for a in AUDIENCES if a["hi"] >= level), None)
                if at:
                    self.assertNotIn(ops[0], above_audience_ops(formula, at))

    def test_a_middle_school_3_1_problem_meets_trigonometric_ratios_only_as_a_later_unit(self):
        forbidden, later = audience_op_limits("m3s1")
        self.assertTrue(any("삼각비" in item for item in later))
        self.assertFalse(any("삼각비" in item or "제곱근" in item for item in forbidden))
        forbidden, later = audience_op_limits("m2")
        self.assertTrue(any("제곱근" in item for item in forbidden))
        self.assertTrue(any("삼각비" in item for item in forbidden))


if __name__ == "__main__":
    unittest.main()
