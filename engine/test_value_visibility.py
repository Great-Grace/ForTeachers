"""What a verified path must put on the page (rubric review of exam explanations, 2026-11-15): the value a step
finds, the reason a root or a case is dropped, and the explore-stage plumbing around both (one more try after a
cut-off answer, a longer deadline, square brackets that group). Every formula here is made up for the test."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import (
    EXPLORE_SCHEMA,
    CheckSpec,
    ExtractedFacts,
    GeneratedPath,
    GeneratedStep,
    GenerationRequest,
    GenerationResult,
    ProviderResult,
)
from ledger import BudgetLedger
from open_checks import check_statement, consistent, path_notes
from open_math import OPEN_GRAMMAR, MathSyntaxError, parse_statement, to_latex
from open_verification import OPEN_CONTRACT, verify_open_path
from pipeline import HarnessPipeline, PipelineStop
from problem_profile import supported_traps
from stage_execution import REVISE_TIMEOUT, THINKING_TIMEOUT, TRANSCRIBE_TIMEOUT
from stage_replay import StageReplayProvider


def facts(condition="legs 2 and 3"):
    source = {"document_hash": "h", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}
    return ExtractedFacts.from_dict({"problem_type": "open", "goal": "solve", "unknowns": [], "multiple_problems": False,
                                     "facts": [{"id": "f1", "key": "condition", "value": condition,
                                                "origin": "explicit_text", "evidence": condition, "source": source}]})


def path(steps, answer, traps=()):
    built = [GeneratedStep(f"s{i}", "solve", "claim", math, [], [CheckSpec(kind, {}, ["f1"])])
             for i, (math, kind) in enumerate(steps)]
    return GeneratedPath("p", "path", ["solve"], built, answer, False, [dict(trap) for trap in traps])


def of_step(reports, step):
    return [(r.kind, r.status) for r in reports if r.target == step]


class SquareBracketTests(unittest.TestCase):
    def test_brackets_around_parentheses_group_in_checks_and_display(self):
        self.assertEqual(parse_statement("2[(x+1)^2-3]").clauses[0].operands[0],
                         parse_statement("2((x+1)^2-3)").clauses[0].operands[0])
        self.assertEqual(to_latex("2[(x+1)^2-3]"), to_latex("2((x+1)^2-3)"))
        self.assertEqual(check_statement("3[(2+1)*2-1]=15")[0], "pass")
        self.assertEqual(check_statement("3[(2+1)*2-1]=16")[0], "fail")  # grouping never makes a false sum pass

    def test_an_interval_a_list_a_greatest_integer_and_a_mismatch_stay_outside_the_grammar(self):
        # [1, 3] is an interval or a list and [x] the greatest integer: read as parentheses each would be shown and
        # checked as something else, so they are refused exactly as before
        for text in ("[1, 3]", "[x]", "[2.5]*2=5", "[(x+1)", "(x+1]", "{(x+1)]", "x]", "[(1),(2)]", "[m=1]"):
            with self.assertRaises(MathSyntaxError, msg=text):
                parse_statement(text)
        self.assertEqual(to_latex("2^{x-1}"), "2^{x - 1}")  # braces group as they did

    def test_an_evaluation_bracket_is_refused_with_what_to_write_instead(self):
        with self.assertRaises(MathSyntaxError) as caught:
            parse_statement("[(2x+1)*x]_0^1")
        self.assertIn("F(b)-F(a)", str(caught.exception))
        self.assertIn("F(b)-F(a)", OPEN_GRAMMAR)


class StatedValueTests(unittest.TestCase):
    def test_the_stated_value_must_satisfy_the_relations_written_beside_it(self):
        self.assertEqual(consistent("2*a+1=7, a=3")[0], "pass")
        self.assertEqual(consistent("2*a+1=7, a=4")[0], "fail")
        self.assertEqual(consistent("x^2-5*x+6=0, x=3")[0], "pass")       # one of two roots is still a root
        self.assertEqual(consistent("p=4, h=sqrt(9+16)=5")[0], "pass")
        self.assertEqual(consistent("p=4, h=sqrt(9+16)=6")[0], "fail")    # a slip in the chain of numbers
        self.assertEqual(consistent("a+b=5, a=2, b=3")[0], "pass")
        self.assertEqual(consistent("a+b=6, a=2, b=3")[0], "fail")
        # Nothing to say: no value, alternatives, one name with two values, a relation that keeps a letter,
        # and e used as a name (it would read as Euler's number against a number)
        for text in ("2*a+1=7", "a=3", "x=1 or x=2", "x=1, x=2", "a=2, a+b=5", "d=4, e=7", "f(x)=x^2, x=2", "((("):
            self.assertEqual(consistent(text)[0], "open", text)

    def test_a_reasoning_step_that_states_a_wrong_value_is_a_contradiction(self):
        # "reasoning" is not auto-checked, but the form steps are asked to end in is: equation, comma, value
        reports, level = verify_open_path(facts(), path([("2*a+1=7, a=3", "reasoning")], "3"), "3")
        self.assertEqual(level, "cross_checked", reports)
        self.assertEqual(of_step(reports, "s0"), [("reasoning", "unsupported"), ("value", "pass")])
        reports, level = verify_open_path(facts(), path([("2*a+1=7, a=4", "reasoning")], "4"), "4")
        self.assertEqual(level, "contradiction")
        self.assertIn(("value", "fail"), of_step(reports, "s0"))

    def test_the_value_stating_form_passes_under_every_label_and_a_wrong_value_under_none(self):
        for kind in ("reasoning", "identity", "transform"):
            reports, level = verify_open_path(facts("2*a+1=7"), path([("2*a+1=7, a=3", kind)], "3"), "3")
            self.assertEqual(level, "cross_checked", (kind, reports))
            _, level = verify_open_path(facts("2*a+1=7"), path([("2*a+1=7, a=4", kind)], "4"), "4")
            self.assertEqual(level, "contradiction", kind)
        # Labelled identity with no earlier relation to compare with: checked by its own stated value
        reports, level = verify_open_path(facts(), path([("2*a+1=7, a=3", "identity")], "3"), "3")
        self.assertEqual((level, of_step(reports, "s0")), ("cross_checked", [("value", "pass")]))
        # ... which never excuses an equation without its value, a false number beside it, or a wrong value
        for math in ("2*a+1=7", "2*a+1=7, a=3, 2+2=5", "2*a+1=7, a=4", "(a+1)^2=a^2+1"):
            _, level = verify_open_path(facts(), path([(math, "identity")], "3"), "3")
            self.assertEqual(level, "contradiction", math)

    def test_a_chain_that_ends_in_the_value_is_checked_number_by_number(self):
        reports, level = verify_open_path(facts(), path([("a=(7-1)/2=3", "identity")], "3"), "3")
        self.assertEqual(level, "cross_checked", reports)
        _, level = verify_open_path(facts(), path([("a=(7-1)/2=4", "identity")], "4"), "4")
        self.assertEqual(level, "contradiction")
        _, level = verify_open_path(facts(), path([("a=(7-1)/2=4", "reasoning")], "4"), "4")
        self.assertEqual(level, "contradiction")

    def test_the_contract_asks_for_the_value_and_sorts_equations_from_identities(self):
        self.assertIn("2*a+1=7, a=3", OPEN_CONTRACT["step_math"])
        self.assertIn("never identity for an equation", OPEN_CONTRACT["check_kinds"]["identity"])
        self.assertIn("equation set up from a condition", OPEN_CONTRACT["check_kinds"]["reasoning"])
        # Every example the contract gives as a value-stating step passes the checks it describes
        for math in ("2*a+1=7, a=3", "a=(7-1)/2=3", "x^2-5*x+6=0, x=3"):
            self.assertEqual(consistent(math)[0], "pass", math)


class UnshownValueTests(unittest.TestCase):
    def unshown(self, steps, answer):
        found: list[str] = []
        _, level = verify_open_path(facts(), path(steps, answer), None, found)
        self.assertNotEqual(level, "contradiction")  # advice never fails a path
        return found

    def test_a_value_used_later_and_never_written_is_named(self):
        found = self.unshown([("2*k=6", "reasoning"), ("2*3+7=13", "identity")], "13")
        self.assertEqual(len(found), 1, found)
        self.assertIn("p/s0", found[0])
        self.assertIn("k = 3", found[0])

    def test_a_written_value_is_not_named(self):
        for steps in ([("2*k=6, k=3", "reasoning"), ("2*3+7=13", "identity")],
                      [("2*k=6", "reasoning"), ("k=3", "reasoning"), ("2*3+7=13", "identity")],
                      [("2*k=6", "reasoning"), ("k=6/2=3", "identity"), ("2*3+7=13", "identity")]):
            self.assertEqual(self.unshown(steps, "13"), [], steps)

    def test_only_clear_cases_are_named(self):
        # two roots (the choice is another matter), a name still in use later, a number no later step uses, a last step
        for steps in ([("k^2=9", "reasoning"), ("2*3+7=13", "identity")],
                      [("2*k=6", "reasoning"), ("k+10=13", "reasoning")],
                      [("2*k=6", "reasoning"), ("5+8=13", "identity")],
                      [("5+8=13", "identity"), ("2*k=26", "reasoning")]):
            self.assertEqual(self.unshown(steps, "13"), [], steps)

    def test_a_final_answer_no_step_shows_is_named(self):
        found = self.unshown([("2+3=5", "identity")], "12")
        self.assertEqual(len(found), 1)
        self.assertIn("final answer 12", found[0])
        # shown as a side of a relation, inside a formula, or said in a claim
        self.assertEqual(self.unshown([("5+7=12", "identity")], "12"), [])
        self.assertEqual(self.unshown([("(2*sqrt(3))^2=12", "identity")], "2*sqrt(3)"), [])
        self.assertEqual(self.unshown([("24/2=12", "identity")], "x=12"), [])  # a statement, not a bare number
        counted = path([("2+3=5", "identity")], "12")
        counted.steps[0] = GeneratedStep("s0", "solve", "모두 12개이다.", "2+3=5", [], [CheckSpec("identity", {}, ["f1"])])
        found = []
        verify_open_path(facts(), counted, None, found)
        self.assertEqual(found, [])

    def test_notes_that_time_out_say_nothing_and_change_no_report(self):
        steps = [("2*k=6", "reasoning"), ("2*3+7=13", "identity")]
        plain, level = verify_open_path(facts(), path(steps, "13"), "13", [])
        import open_verification
        real = open_verification.bounded
        with mock.patch("open_verification.bounded",
                        side_effect=lambda jobs, *a: None if jobs[0][0] == "path_notes" else real(jobs, *a)):
            found: list[str] = []
            late, late_level = verify_open_path(facts(), path(steps, "13"), "13", found)
        self.assertEqual((late, late_level, found), (plain, level, []))


class DroppedRootTests(unittest.TestCase):
    SOURCE = "x^2-5*x+6=0"

    def test_a_dropped_root_puts_a_confirmed_trap_on_the_path(self):
        solved = path([("(x-2)*(x-3)=0", "transform"), ("x=3", "reasoning")], "x=3")
        reports, level = verify_open_path(facts(self.SOURCE), solved, "x=3")
        self.assertEqual(level, "cross_checked", reports)
        self.assertEqual(solved.traps, [{"step_id": "s1", "kind": "extraneous_root", "note": "", "confirmed": True}])
        # grading the same path again (a second opinion on the answer) neither doubles nor loses it
        verify_open_path(facts(self.SOURCE), solved, "x=3")
        self.assertEqual(len(solved.traps), 1)

    def test_the_models_own_trap_at_that_step_is_confirmed_and_others_are_not(self):
        listed = [{"step_id": "s1", "kind": "sign_condition", "note": "길이는 양수이다."},
                  {"step_id": "s0", "kind": "case_split", "note": "경우를 나눈다.", "confirmed": True}]
        solved = path([("(x-2)*(x-3)=0", "transform"), ("x=3", "reasoning")], "x=3", listed)
        verify_open_path(facts(self.SOURCE), solved, "x=3")
        self.assertEqual(solved.traps, [{"step_id": "s1", "kind": "sign_condition", "note": "길이는 양수이다.", "confirmed": True},
                                        {"step_id": "s0", "kind": "case_split", "note": "경우를 나눈다."}])

    def test_the_value_stating_form_and_alternatives_are_seen_too(self):
        inside = path([("x^2-5*x+6=0, x=3", "transform")], "x=3")
        _, level = verify_open_path(facts(self.SOURCE), inside, "x=3")
        self.assertEqual((level, [(t["step_id"], t["kind"]) for t in inside.traps]),
                         ("cross_checked", [("s0", "extraneous_root")]))
        cases = path([("a=1 or a=2 or a=4", "reasoning"), ("a=2", "reasoning")], "a=2")
        verify_open_path(facts(), cases, "a=2")
        self.assertEqual([(t["step_id"], t["kind"], t["confirmed"]) for t in cases.traps], [("s1", "case_split", True)])

    def test_nothing_is_recorded_when_no_root_is_dropped(self):
        for steps in ([("(x-2)*(x-3)=0", "transform"), ("x=2 or x=3", "transform")],          # both kept
                      [("(x-2)*(x-3)=0", "transform"), ("x=2", "reasoning"), ("x=3", "reasoning")],  # each case worked
                      [("2*x=6", "reasoning"), ("x=3", "transform")],                          # one root all along
                      [("x>1", "reasoning"), ("x=3", "reasoning")]):                           # a range, not roots
            solved = path(steps, "3")
            verify_open_path(facts(), solved, None)
            self.assertEqual(solved.traps, [], steps)

    def test_a_root_dropped_under_a_transform_label_still_fails_and_says_what_to_do(self):
        solved = path([("(x-2)*(x-3)=0", "transform"), ("x=3", "transform")], "x=3")
        reports, level = verify_open_path(facts(self.SOURCE), solved, "x=3")
        self.assertEqual(level, "contradiction")
        evidence = next(r.evidence for r in reports if r.target == "s1" and r.status == "fail")
        self.assertTrue(evidence.startswith("Solutions differ from the previous step's math"), evidence)
        self.assertIn("2 is missing here", evidence)

    def test_a_path_from_a_model_cannot_confirm_its_own_trap(self):
        loaded = GeneratedPath.from_dict({"id": "p1", "name": "풀이", "moves": ["m"], "final_answer": "1", "steps": [
            {"id": "s1", "move": "m", "claim": "주장", "math": "", "depends_on": [], "checks": []}],
            "traps": [{"step_id": "s1", "kind": "case_split", "note": "", "confirmed": True}]})
        self.assertEqual(loaded.traps, [{"step_id": "s1", "kind": "case_split", "note": ""}])

    def test_a_confirmed_trap_is_kept_whatever_the_wording_and_comes_first(self):
        solved = path([("", "reasoning")], "1", [
            {"step_id": "s0", "kind": "sign_condition", "note": "부호"},
            {"step_id": "s0", "kind": "extraneous_root", "note": "", "confirmed": True},
            {"step_id": "s0", "kind": "rounding", "note": "어림"}])
        plain = {"depth": "short", "signals": []}
        self.assertEqual([t["kind"] for t in supported_traps(solved, plain, "넓이를 구하시오.")], ["extraneous_root"])
        self.assertEqual([t["kind"] for t in supported_traps(solved, plain, "x>0일 때 넓이를 구하시오.")],
                         ["extraneous_root", "sign_condition"])
        # a path recorded before the flag reads as before
        old = path([("", "reasoning")], "1", [{"step_id": "s0", "kind": "extraneous_root", "note": ""}])
        self.assertEqual(supported_traps(old, plain, "넓이를 구하시오."), [])

    def test_path_notes_reads_each_comma_part_in_its_own_name(self):
        notes = path_notes([["s0", "(p-1)*(p-4)=0", ""], ["s1", "p=4, h=sqrt(9+16)=5", ""]], "5", [])
        self.assertEqual(notes["narrowed"], [["s1", "extraneous_root", ["1"]]])


TEXT = "직각삼각형의 두 직각변의 길이가 2와 3일 때 빗변의 길이를 구하시오."


def solved(steps, answer="13"):
    return {"paths": [{"final_answer": answer, "id": "p1", "moves": ["solve"], "name": "계산", "traps": [], "steps": [
        {"checks": [{"kind": kind, "parameters": {}, "source_fact_ids": ["f1"]}], "claim": "값을 구한다.",
         "depends_on": [], "id": f"s{index + 1}", "key": index == 0, "role": "key" if index == 0 else "compute",
         "math": math, "move": "solve", "standard": "PRIOR"} for index, (math, kind) in enumerate(steps)]}]}


HIDDEN = solved([("2*k=6", "reasoning"), ("2*3+7=13", "identity")])
SHOWN = solved([("2*k=6, k=3", "reasoning"), ("2*3+7=13", "identity")])
BROKEN = solved([("2*k=6, k=3", "reasoning"), ("2*3+7=14", "identity")])
NARRATE = {"title": "값 구하기", "concept": "주어진 조건을 식으로 옮긴다.", "mistakes": [], "check": "", "teacher_points": "",
           "steps": [{"source_step_id": "s1", "heading": "조건을 식으로 쓴다", "explanation": "주어진 조건을 식으로 옮기면 미지수의 값이 정해지므로 먼저 식을 세운다."},
                     {"source_step_id": "s2", "heading": "값을 넣어 계산한다", "explanation": "구한 값을 넣어 계산한다."}]}


def generate(explores):
    source = {"crop": [0, 0, 1, 1], "document_hash": hashlib.sha256(TEXT.encode()).hexdigest(), "image_ref": None,
              "page": 1, "text_span": None}
    outputs = {
        "extract": [{"audience": "m3s1", "goal": "값을 구한다.", "multiple_problems": False, "problem_type": "open",
                     "unknowns": [], "facts": [{"evidence": "두 직각변의 길이가 2와 3", "id": "f1", "key": "condition",
                                                "origin": "explicit_text", "source": source, "value": "legs 2 and 3"}]}],
        "crosscheck": [{"final_answer": "13"}, {"final_answer": "13"}],
        "explore": explores,
        "narrate": [NARRATE, NARRATE],
    }
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(outputs)
        calls = []
        invoke = provider.invoke
        provider.invoke = lambda call: (calls.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out")
        try:
            result = pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=TEXT, direction={"audience": "m3s1"},
                mode="replay", teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="k"))
        finally:
            pipeline.store.close()
        return result, [call for call in calls if call.stage == "explore"]


def context_of(call):
    return json.loads(call.payload["input"][1]["content"][0]["text"])


class UnshownValueRepairTests(unittest.TestCase):
    def test_a_hidden_value_is_asked_for_once_with_the_step_and_the_value(self):
        result, explores = generate([HIDDEN, SHOWN])
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(len(explores), 2)
        feedback = context_of(explores[1])["repair_feedback"]
        self.assertIn("never written", feedback["error"])
        self.assertTrue(any("p1/s1" in line and "k = 3" in line for line in feedback["details"]), feedback)
        self.assertEqual(result.selected_path["steps"][0]["math"], "2*k=6, k=3")

    def test_a_path_that_writes_its_values_costs_no_second_call(self):
        result, explores = generate([SHOWN])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 1), result.reason)

    def test_a_repair_that_comes_back_wrong_does_not_cost_the_verified_solution(self):
        result, explores = generate([HIDDEN, BROKEN])
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(len(explores), 2)
        self.assertEqual([step["math"] for step in result.selected_path["steps"]], ["2*k=6", "2*3+7=13"])
        self.assertFalse(any(check["status"] == "fail" for check in result.checks), result.checks)
        self.assertEqual(result.provenance["verification_level"], "cross_checked")

    def test_a_repair_that_still_hides_the_value_is_accepted_and_not_asked_again(self):
        result, explores = generate([HIDDEN, HIDDEN])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 2), result.reason)

    def test_a_wrong_first_answer_is_never_brought_back(self):
        result, explores = generate([BROKEN, BROKEN])
        self.assertEqual(result.state, "failed")
        # and a repair of a wrong answer is not rejected again for a hidden value: the last try has no try after it
        result, explores = generate([BROKEN, HIDDEN])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 2), result.reason)


TWO = "두 수 a, b가 a+b=5, a-b=1을 만족시킬 때 a의 값을 구하시오."


def two_conditions(cites):
    return {"paths": [{"final_answer": "3", "id": "p1", "moves": ["solve"], "name": "계산", "traps": [], "steps": [
        {"checks": [{"kind": "reasoning", "parameters": {}, "source_fact_ids": list(cites)}], "claim": "두 식을 더한다.",
         "depends_on": [], "id": "s1", "key": True, "role": "key", "math": "2*a=6, a=3", "move": "solve",
         "standard": "PRIOR"}]}]}


ONE_USED, BOTH_USED = two_conditions(["f1"]), two_conditions(["f1", "f2"])
NARRATE_ONE = {"title": "값 구하기", "concept": "두 조건을 더해 한 문자를 없앤다.", "mistakes": [], "check": "",
               "teacher_points": "", "steps": [{"source_step_id": "s1", "heading": "두 식을 더한다",
                                                "explanation": "두 식을 더하면 b가 없어져 a의 값이 정해진다."}]}


def generate_two(explores):
    source = {"crop": [0, 0, 1, 1], "document_hash": hashlib.sha256(TWO.encode()).hexdigest(), "image_ref": None,
              "page": 1, "text_span": None}
    fact = lambda fid, value: {"evidence": value, "id": fid, "key": "condition", "origin": "explicit_text",
                               "source": source, "value": value}
    outputs = {
        "extract": [{"audience": "m3s1", "goal": "a의 값을 구한다.", "multiple_problems": False, "problem_type": "open",
                     "unknowns": [], "facts": [fact("f1", "a+b=5"), fact("f2", "a-b=1")]}],
        "crosscheck": [{"final_answer": "3"}, {"final_answer": "3"}],
        "explore": explores,
        "narrate": [NARRATE_ONE, NARRATE_ONE],
    }
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(outputs)
        calls = []
        invoke = provider.invoke
        provider.invoke = lambda call: (calls.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out")
        try:
            result = pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=TWO, direction={"audience": "m3s1"},
                mode="replay", teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="k"))
        finally:
            pipeline.store.close()
        return result, [call for call in calls if call.stage == "explore"]


class UnusedConditionTests(unittest.TestCase):
    # A condition run into the question was read as one identity: the path never used two given conditions and the
    # independent solution agreed on the same wrong answer (hard-set eval, 2026-11-26)
    def test_a_path_that_skips_a_condition_is_asked_once_to_read_again(self):
        result, explores = generate_two([ONE_USED, BOTH_USED])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 2), result.reason)
        feedback = context_of(explores[1])["repair_feedback"]
        self.assertIn("never uses a condition", feedback["error"])
        self.assertTrue(any("f2" in line and "a-b=1" in line for line in feedback["details"]), feedback)
        self.assertNotIn("unused_source_conditions", result.human_review_pending)
        self.assertNotIn("unused_conditions", result.provenance)

    def test_a_path_still_skipping_it_is_released_for_the_teacher_to_compare(self):
        result, explores = generate_two([ONE_USED, ONE_USED])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 2), result.reason)
        self.assertIn("unused_source_conditions", result.human_review_pending)
        self.assertEqual(result.provenance["unused_conditions"], ["f2"])

    def test_a_path_using_every_condition_costs_no_second_call(self):
        result, explores = generate_two([BOTH_USED])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 1), result.reason)
        self.assertNotIn("unused_source_conditions", result.human_review_pending)


class Scripted:
    """A provider that answers each explore call from a script and counts one token of input."""

    def __init__(self, answers):
        self.answers, self.specs = list(answers), []

    def count_input_tokens(self, spec):
        return 100

    def invoke(self, spec):
        self.specs.append(spec)
        return self.answers.pop(0)


USAGE = {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}


class CutOffExploreTests(unittest.TestCase):
    def run_explore(self, answers, effort=None):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = BudgetLedger(root / "budget.sqlite3")
            provider = Scripted(answers)
            pipeline = HarnessPipeline(root / "inputs", provider, ledger=ledger, output_dir=root / "out")
            self.addCleanup(pipeline.store.close)
            pipeline.store.get_policy("owner")
            pipeline.store.begin_run("run", "owner", 1, "hash", "key")
            request = GenerationRequest("owner", "kr-middle-high1-v1", text="source", idempotency_key="key", mode="live")
            runtime = {"calls": 0, "repair_used": False, "provider_results": [],
                       "result": GenerationResult("run", "failed", "owner", 1)}
            if effort:
                runtime["efforts"] = {"explore": effort}
            stop = None
            try:
                pipeline._quality_call(request, "run", "explore", {"problem_text": "source", "open_contract": OPEN_CONTRACT},
                                       EXPLORE_SCHEMA, runtime, lambda output: output)
            except PipelineStop as error:
                stop = error
            return provider.specs, ledger.summary("run"), runtime, stop

    def test_an_explore_cut_off_at_the_output_limit_gets_one_more_try(self):
        cut = ProviderResult(None, status="incomplete", error_code="output_limit", usage=dict(USAGE))
        specs, summary, runtime, stop = self.run_explore([cut, ProviderResult(SHOWN, usage=dict(USAGE))], "medium")
        self.assertIsNone(stop)
        self.assertEqual([spec.request_key.rsplit(":", 1)[1] for spec in specs], ["initial", "repair"])
        feedback = context_of(specs[1])["repair_feedback"]
        self.assertTrue(feedback["error"].startswith("output_limit"), feedback)
        # asked again at the same effort: more thinking is what filled the room
        self.assertEqual([spec.route.reasoning_effort for spec in specs], ["medium", "medium"])
        # the cut-off call was charged, and so was the repair
        self.assertEqual([call["status"] for call in summary["calls"]], ["settled", "settled"])
        self.assertFalse(summary["usage_unknown"])
        self.assertEqual([record["status"] for record in runtime["result"].stage_records], ["failed", "completed"])

    def test_a_second_cut_off_ends_the_stage(self):
        cut = ProviderResult(None, status="incomplete", error_code="output_limit", usage=dict(USAGE))
        specs, summary, _, stop = self.run_explore([cut, cut])
        self.assertEqual((len(specs), stop.state), (2, "failed"))
        self.assertEqual(len(summary["calls"]), 2)

    def test_other_provider_failures_still_end_the_stage_at_once(self):
        specs, _, _, stop = self.run_explore([ProviderResult(None, status="incomplete", error_code="content_filter")])
        self.assertEqual((len(specs), stop.code), (1, "provider_failure"))


class ThinkingDeadlineTests(unittest.TestCase):
    def spec(self, provider, stage):
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = HarnessPipeline(Path(temporary) / "inputs", provider, output_dir=Path(temporary) / "out")
            try:
                request = GenerationRequest("owner", "kr-middle-high1-v1", text="source", idempotency_key="key")
                return pipeline._spec(request, stage, {"problem_text": "source"}, EXPLORE_SCHEMA)
            finally:
                pipeline.store.close()

    def test_thinking_stages_get_the_long_deadline_and_the_rest_keep_theirs(self):
        from anthropic_provider import AnthropicMessagesProvider
        provider = AnthropicMessagesProvider("test-key")
        self.assertEqual(self.spec(provider, "explore").timeout, THINKING_TIMEOUT)
        self.assertEqual(self.spec(provider, "illustrate").timeout, THINKING_TIMEOUT)
        # a verified figure problem lost its explanation to the 120 s default twice (QA 2026-11-24)
        self.assertEqual(self.spec(provider, "narrate").timeout, THINKING_TIMEOUT)
        self.assertLessEqual(THINKING_TIMEOUT, AnthropicMessagesProvider.MAX_TIMEOUT)
        self.assertEqual(self.spec(provider, "revise").timeout, REVISE_TIMEOUT)
        # a stalled page read is cut off and asked again while the teacher waits (re-measure 2026-11-24)
        self.assertEqual(self.spec(provider, "transcribe").timeout, TRANSCRIBE_TIMEOUT)
        for stage in ("extract", "crosscheck"):
            self.assertIsNone(self.spec(provider, stage).timeout, stage)

    def test_the_deadline_stays_inside_each_providers_limit(self):
        from providers import OpenAIResponsesProvider
        self.assertEqual(self.spec(OpenAIResponsesProvider("test-key"), "explore").timeout,
                         OpenAIResponsesProvider.MAX_TIMEOUT)
        # a provider with no limit of its own (replay) takes the value and ignores it
        self.assertEqual(self.spec(StageReplayProvider({}), "explore").timeout, THINKING_TIMEOUT)

        class Patient:
            MAX_TIMEOUT, timeout = 360, 360
        self.assertIsNone(self.spec(Patient(), "explore").timeout)  # already longer: left alone

    def test_a_deadline_is_not_part_of_what_a_recorded_call_is_matched_by(self):
        from dataclasses import replace
        spec = self.spec(StageReplayProvider({}), "explore")
        self.assertEqual(spec.input_hash, replace(spec, timeout=None).input_hash)


if __name__ == "__main__":
    unittest.main()
