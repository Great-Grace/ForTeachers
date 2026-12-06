"""Plan and assembly rules from the 2027-09 judged round: explanation depth follows the solution, cautions are capped
per frame, check steps stay brief, and a formula the page cannot print never stands in for a step's words."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import ContractError, GeneratedPath, GeneratedStep
from doc_narration import (
    density_instructions,
    explanation_plan,
    formula_shown,
    step_densities,
    unfold_reason,
    validate_document,
)
from problem_profile import post_profile

UNKNOWN = "ZZ-not-a-code"  # an unknown curriculum code counts as full density


def step(step_id, math, role="compute", standard="PRIOR", key=False, claim="값을 구한다"):
    return GeneratedStep(id=step_id, move="compute", claim=claim, math=math, depends_on=[], checks=[],
                         standard=standard, key=key, role=role)


def path(*steps, traps=None):
    return GeneratedPath(id="p1", name="풀이", moves=["compute"], steps=list(steps), final_answer="5",
                         traps=list(traps or []))


class FormulaShownTests(unittest.TestCase):
    def test_words_or_unknown_names_in_math_are_not_printed(self):
        self.assertTrue(formula_shown("2*x+1=7, x=3"))
        self.assertFalse(formula_shown(""))
        self.assertFalse(formula_shown("x=0 일 때 y=3"))
        self.assertFalse(formula_shown("Q1: 4 stay, 2 move"))


class FoldAnchorTests(unittest.TestCase):
    def test_a_step_after_an_unprintable_formula_is_not_folded(self):
        steps = [step("s1", "x+1=4, x=3"), step("s2", "y=2 일 때 z=5"), step("s3", "z+1=6"), step("s4", "z*2=10")]
        # Before: s2 had a formula string, so it counted as an anchor and s3 was folded under nothing on the page
        self.assertEqual(unfold_reason(steps, 1), "no_formula")
        self.assertEqual(unfold_reason(steps, 2), "no_anchor")
        self.assertIsNone(unfold_reason(steps, 3))
        densities = step_densities(path(*steps), "h3")
        self.assertEqual(densities, {"s1": "brief", "s2": "brief", "s3": "brief", "s4": "fold"})

    def test_printable_neighbours_still_fold(self):
        steps = [step("s1", "x+1=4, x=3"), step("s2", "y=x+2=5")]
        self.assertIsNone(unfold_reason(steps, 1))


class CheckStepTests(unittest.TestCase):
    def test_a_check_step_is_budgeted_one_sentence(self):
        selected = path(step("s1", "x+1=4, x=3", role="key", standard=UNKNOWN),
                        step("s2", "3+1=4", role="check", standard=UNKNOWN))
        densities = step_densities(selected, "h3", "standard")
        self.assertEqual(densities, {"s1": "full", "s2": "full"})
        plan = explanation_plan(selected, "standard", "deep", densities)
        # The spare goes to the other steps; the check step's hard limit stays the full step's
        self.assertEqual((plan["budget"]["s1"], plan["budget"]["s2"], plan["hard"]["full"]), (3, 1, [1, 4]))

    def test_a_key_check_step_keeps_a_full_budget(self):
        selected = path(step("s1", "3+1=4", role="check", standard=UNKNOWN, key=True))
        plan = explanation_plan(selected, "standard", "deep", {"s1": "full"})
        self.assertEqual(plan["budget"]["s1"], 3)


class ExplanationDepthTests(unittest.TestCase):
    def test_a_short_solution_is_not_explained_deep(self):
        four = path(*(step(f"s{i}", "x=1", role="key" if i == 1 else "compute") for i in range(1, 5)))
        self.assertEqual(post_profile(four, [four], {"depth": "deep"})["depth"], "standard")

    def test_a_long_or_trapped_solution_stays_deep(self):
        five = path(*(step(f"s{i}", "x=1") for i in range(1, 6)))
        self.assertEqual(post_profile(five, [five], {"depth": "deep"})["depth"], "deep")
        traps = [{"step_id": "s1", "kind": "extraneous_root", "note": "", "confirmed": True},
                 {"step_id": "s2", "kind": "extraneous_root", "note": "", "confirmed": True}]
        trapped = path(step("s1", "x=1"), step("s2", "x=2"), traps=traps)
        self.assertEqual(post_profile(trapped, [trapped], {"depth": "deep"})["depth"], "deep")
        three_keys = path(*(step(f"s{i}", "x=1", role="key") for i in range(1, 4)))
        self.assertEqual(post_profile(three_keys, [three_keys], {"depth": "deep"})["depth"], "deep")

    def test_shallower_guesses_are_unchanged(self):
        four = path(*(step(f"s{i}", "x=1") for i in range(1, 5)))
        self.assertEqual(post_profile(four, [four], {"depth": "short"})["depth"], "short")
        self.assertEqual(post_profile(four, [four], {"depth": "standard"})["depth"], "standard")


THREE_TRAPS = ({"step_id": "s1", "kind": "sign_condition", "note": ""},
               {"step_id": "s2", "kind": "extraneous_root", "note": ""},
               {"step_id": "s3", "kind": "case_split", "note": ""})


class CautionLimitTests(unittest.TestCase):

    def plan(self, frame, depth):
        selected = path(step("s1", "x=1"), step("s2", "x=2"), step("s3", "x=3"))
        densities = {"s1": "full", "s2": "full", "s3": "full"}
        return explanation_plan(selected, frame, depth, densities, traps=list(THREE_TRAPS))

    def test_cautions_stop_at_the_frame_limit(self):
        counts = {(frame, depth): len(self.plan(frame, depth)["cautions"])
                  for frame in ("standard", "lesson", "mistakes") for depth in ("short", "standard", "deep")}
        self.assertEqual(counts, {("standard", "short"): 1, ("standard", "standard"): 1, ("standard", "deep"): 2,
                                  ("lesson", "short"): 1, ("lesson", "standard"): 2, ("lesson", "deep"): 2,
                                  ("mistakes", "short"): 3, ("mistakes", "standard"): 3, ("mistakes", "deep"): 3})

    def test_a_trap_beyond_the_limit_still_requires_the_check(self):
        plan = self.plan("standard", "short")
        self.assertEqual([c["step_id"] for c in plan["cautions"]], ["s1"])
        self.assertEqual(plan["check"], "required")


class UnprintedFormulaProseTests(unittest.TestCase):
    SOURCE = "어떤 수에 1을 더하면 4가 된다. 그 수를 구하시오."

    def doc(self, explanation):
        return {"title": "더하기를 되돌리는 풀이", "concept": "", "check": "", "teacher_points": "", "mistakes": [],
                "steps": [{"source_step_id": "s1", "heading": "더한 수를 뺀다.", "explanation": explanation}]}

    def test_an_unprinted_step_may_state_its_formula(self):
        selected = path(step("s1", "x+1=4 이므로 x=3", standard=UNKNOWN, claim="x+1=4에서 x=3이다"))
        plan = explanation_plan(selected, "standard", "short", {"s1": "full"})
        items, _ = validate_document(self.doc("양변에서 1을 빼면 $x=3$이다."), selected, self.SOURCE, "standard",
                                     {"s1": "full"}, plan)
        self.assertIn("$x=3$", items[0]["explanation"])

    def test_a_printed_step_still_may_not_repeat_its_formula(self):
        selected = path(step("s1", "x+1=4, x=3", standard=UNKNOWN, claim="x+1=4에서 x=3이다"))
        plan = explanation_plan(selected, "standard", "short", {"s1": "full"})
        with self.assertRaises(ContractError) as caught:
            validate_document(self.doc("양변에서 1을 빼면 $x+1=4, x=3$이 되므로 답이 나온다."), selected, self.SOURCE,
                              "standard", {"s1": "full"}, plan)
        self.assertTrue(any("the step's own formula" in d for d in getattr(caught.exception, "details", [])), caught.exception)

    def test_the_instructions_name_the_mark(self):
        self.assertIn("formula_shown false", density_instructions({}))


if __name__ == "__main__":
    unittest.main()
