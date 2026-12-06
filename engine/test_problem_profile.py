"""ADR-008 phase 1: profiles before and after solving, the solving plan (path budget, effort, escalation), the
teacher's depth override, step roles and traps in the path contract, and the single catalog try."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import (
    NARRATE_SCHEMA,
    ContractError,
    GeneratedPath,
    GenerationRequest,
    GenerationResult,
    ProviderResult,
)
from curriculum_levels import focus_audience
from doc_narration import explanation_plan, plan_instructions, validate_document
from pipeline import HarnessPipeline, PipelineStop
from problem_profile import (
    alternative_for,
    post_profile,
    pre_profile,
    requested_depth,
    standardness,
    supported_traps,
)
from stage_records import validate_event
from stage_replay import StageReplayProvider


def facts(audience="m3s1", conditions=1):
    return SimpleNamespace(audience=audience, facts=[object()] * conditions)


def path(steps=2, traps=(), key_steps=1):
    return GeneratedPath.from_dict({"id": "p1", "name": "풀이", "moves": ["m"], "final_answer": "1", "traps": list(traps),
                                    "steps": [{"id": f"s{i}", "move": "m", "claim": "주장", "math": "", "depends_on": [],
                                               "checks": [], "key": i < key_steps} for i in range(steps)]})


class ProfileTests(unittest.TestCase):
    def test_a_direct_formula_problem_is_short(self):
        pre = pre_profile(facts(), "직각삼각형의 두 직각변 길이가 각각 2 cm, 3 cm이다. 빗변의 길이를 구하시오.", "m3s1", True)
        self.assertEqual((pre["signals"], pre["depth"]), ([], "short"))

    def test_a_quantified_range_and_parameter_make_it_deep(self):
        text = "이차함수 f(x) = x² - 2x + k의 정의역이 {x | 0 ≤ x ≤ 3}일 때, f(x)의 최댓값이 10이다. 최솟값을 구하시오. (단, k는 상수)"
        pre = pre_profile(facts("common1"), text, "common1", False)
        self.assertEqual(pre["signals"], ["extremum", "parameter", "range"])
        self.assertEqual(pre["depth"], "deep")

    def test_one_quantified_condition_is_deep_and_two_single_case_signals_are_too(self):
        # A condition over every value of x needs case work before the first computation
        every = "모든 실수 x에 대하여 부등식 x² - 2x - 3 < 0이 성립한다. 이때 해가 되는 정수의 개수를 구하시오."
        pre = pre_profile(facts("common1"), every, "common1", False)
        self.assertEqual((pre["signals"], pre["depth"]), (["count", "for_all", "parameter"], "deep"))
        # Two single-case signals together are one computation each, so they reach the same line
        both = "수열 {a_n}의 첫째항이 1일 때, 조건을 만족시키는 순서쌍의 개수를 구하시오."
        pre = pre_profile(facts("common1"), both, "common1", False)
        self.assertEqual((pre["signals"], pre["depth"]), (["count", "sequence"], "deep"))
        # A single single-case signal is still one direct computation
        one = "조건을 만족시키는 네 점이 만드는 교점을 지나는 직선의 방정식을 구하시오."
        self.assertEqual(pre_profile(facts("common1"), one, "common1", False)["depth"], "standard")

    def test_a_quantified_condition_on_earlier_semester_content_is_still_short(self):
        # The doubled weight must not override the routine-content rule; a catalog type still counts as one signal
        text = "정의역이 0 ≤ x ≤ 5인 함수의 함숫값의 범위를 구하시오."
        self.assertEqual(pre_profile(facts("common1"), text, "algebra", False)["depth"], "short")
        self.assertEqual(pre_profile(facts("common1"), text, "common1", True)["depth"], "standard")

    def test_a_proof_or_many_structural_signals_go_deep(self):
        self.assertEqual(pre_profile(facts(), "√2가 무리수임을 증명하시오.", "m3s1", False)["depth"], "deep")
        text = "모든 실수 x에 대하여 |x-a| ≤ 3인 x의 범위에서 f(x)의 최솟값이 0이 되도록 하는 상수 a의 값을 구하시오."
        self.assertEqual(pre_profile(facts(), text, "common1", False)["depth"], "deep")

    def test_one_signal_is_routine_only_for_content_from_earlier_semesters(self):
        text = "함수 f(x) = x³ - 3x의 극댓값을 구하시오."
        self.assertEqual(pre_profile(facts("calculus1"), text, "calculus1", False)["depth"], "standard")
        # A 수능 class explains a 수학Ⅱ problem at the problem's own semester (ADR-006 amendment 3), not as review
        self.assertEqual(pre_profile(facts("calculus1"), text, focus_audience("h3", "h2s2"), False)["depth"], "standard")
        # Content from a semester before the one the class is learning stays routine
        self.assertEqual(pre_profile(facts("algebra"), text, "h2s2", False)["depth"], "short")

    def test_csat_structural_signals_raise_solving_depth(self):
        text = "함수 f(x)가 다음 조건을 만족시킨다. (가) x=1에서 연속이다. (나) 두 곡선 y=f(x)와 y=x²의 교점의 개수는 2이다."
        pre = pre_profile(facts("calculus1"), text, "calculus1", False)
        self.assertIn("condition_box", pre["signals"])
        self.assertIn("smoothness", pre["signals"])
        self.assertIn("relation", pre["signals"])
        self.assertEqual(pre["depth"], "deep")

    def test_csat_killer_sequence_and_tangent_signals(self):
        seq_text = "수열 {a_n}의 첫째항이 1이고 a_{n+1} = 2a_n + 1일 때, 제10항을 구하시오."
        pre_seq = pre_profile(facts("math1"), seq_text, "math1", False)
        self.assertIn("sequence", pre_seq["signals"])

        tan_text = "삼차함수 y=f(x) 위의 점 (1, 2)에서의 접선과 변곡점에서의 접선의 교점을 구하시오."
        pre_tan = pre_profile(facts("calculus1"), tan_text, "calculus1", False)
        self.assertIn("tangent", pre_tan["signals"])

    def test_the_solution_decides_the_explanation_depth(self):
        short = {"depth": "short"}
        self.assertEqual(post_profile(path(2), [path(2)], short)["depth"], "short")
        # A pitfall the problem's wording supports lifts a simple-looking problem; a generic one does not
        trapped = path(2, traps=[{"step_id": "s1", "kind": "endpoint_comparison", "note": "끝점도 비교한다."}])
        with_range = {"depth": "short", "signals": ["range"]}
        self.assertEqual(post_profile(trapped, [trapped], with_range)["depth"], "standard")
        self.assertEqual(post_profile(trapped, [trapped], short)["depth"], "short")
        self.assertEqual(post_profile(path(7), [path(7)], short)["depth"], "deep")
        self.assertEqual(post_profile(path(3, key_steps=3), [path(3)], short)["signals"], ["several_key_steps"])
        self.assertEqual(post_profile(path(3, key_steps=2), [path(3)], short)["depth"], "short")

    def test_only_traps_the_wording_supports_count(self):
        def trap(kind):
            return path(2, traps=[{"step_id": "s0", "kind": kind, "note": ""}])
        none = {"depth": "short", "signals": []}
        # A positive length or the area formula's "equality" is not a trap of the problem
        for kind in ("domain_restriction", "equality_condition", "sign_condition", "case_split", "rounding"):
            self.assertEqual(supported_traps(trap(kind), none, "원기둥의 겉넓이를 구하시오."), [], kind)
        self.assertEqual(len(supported_traps(trap("sign_condition"), none, "x^2-4x+4≤0의 해를 구하시오.")), 1)
        self.assertEqual(len(supported_traps(trap("extraneous_root"), none, "1/(x-1)=2/(x+1)을 푸시오.")), 1)
        self.assertEqual(len(supported_traps(trap("case_split"), {"signals": ["absolute"]}, "|x-1|<2")), 1)
        self.assertEqual(len(supported_traps(trap("rounding"), none, "소수 둘째 자리에서 반올림하시오.")), 1)

    def test_a_boundary_trap_needs_a_sum_in_the_wording(self):
        def trap(kind):
            return path(2, traps=[{"step_id": "s0", "kind": kind, "note": ""}])
        summed = "수열 $a_n$의 첫째항부터 제$n$항까지의 합을 $S_n$이라 할 때, $\\sum_{k=1}^{10} a_k$의 값을 구하시오."
        pre = pre_profile(facts("common1"), summed, "common1", False)
        self.assertEqual(len(supported_traps(trap("index_boundary"), pre, summed)), 1)
        # a sequence problem with no sum, general term or partial sum has no boundary for the formula to miss
        term = "등차수열 $a_n$에서 $a_3=7$, $a_7=15$일 때 $a_{10}$의 값을 구하시오."
        self.assertEqual(supported_traps(trap("index_boundary"), pre_profile(facts("common1"), term, "common1", False), term), [])
        # the sum alone is not a sequence problem: the wording signal has to fire too
        self.assertEqual(supported_traps(trap("index_boundary"), {"signals": []}, summed), [])

    def test_teacher_choice(self):
        self.assertEqual(requested_depth({"depth": "deep"}), "deep")
        self.assertIsNone(requested_depth({"depth": "auto"}))
        self.assertIsNone(requested_depth(None))


class PathContractTests(unittest.TestCase):
    def test_roles_default_from_the_key_flag_and_traps_name_real_steps(self):
        p = path(2, traps=[{"step_id": "s0", "kind": "extraneous_root", "note": "분모가 0이 되는 근은 버린다."}])
        self.assertEqual([s.role for s in p.steps], ["key", "compute"])
        self.assertEqual(p.traps[0]["kind"], "extraneous_root")
        for bad in ({"step_id": "s9", "kind": "case_split", "note": ""}, {"step_id": "s0", "kind": "typo", "note": ""}):
            with self.assertRaises(ContractError):
                path(2, traps=[bad])


TEXT = "직각삼각형의 두 직각변의 길이가 2와 3일 때 빗변의 길이를 구하시오."
SOURCE = {"crop": [0, 0, 1, 1], "document_hash": hashlib.sha256(TEXT.encode()).hexdigest(), "image_ref": None,
          "page": 1, "text_span": None}


def explore(answer, traps=()):
    return {"paths": [{"final_answer": answer, "id": "p1", "moves": ["solve"], "name": "피타고라스 정리", "traps": list(traps),
                       "steps": [{"checks": [{"kind": "reasoning", "parameters": {}, "source_fact_ids": ["f1"]}],
                                  "claim": "빗변의 제곱은 2의 제곱과 3의 제곱의 합이다.", "depends_on": [], "id": "s1",
                                  "key": True, "role": "key", "math": "", "move": "solve", "standard": "PRIOR"}]}]}


NARRATE = {"title": "빗변의 길이", "concept": "직각삼각형의 세 변 사이의 관계를 쓴다.", "mistakes": [],
           "check": "", "teacher_points": "",
           "steps": [{"source_step_id": "s1", "heading": "피타고라스 정리를 쓴다",
                      "explanation": "직각삼각형에서 두 직각변의 제곱의 합은 빗변의 제곱과 같으므로 "
                                     "직각변 2와 3을 넣어 빗변의 제곱을 구하고 양수인 제곱근을 택한다."}]}


def generate(explores, direction=None, narrate=NARRATE, text=TEXT, crosschecks=("sqrt(13)", "sqrt(13)")):
    source = {**SOURCE, "document_hash": hashlib.sha256(text.encode()).hexdigest()}
    outputs = {
        "extract": [{"audience": "m3s1", "goal": "빗변의 길이를 구한다.", "multiple_problems": False,
                     "problem_type": "open", "unknowns": [],
                     "facts": [{"evidence": "두 직각변의 길이가 2와 3", "id": "f1", "key": "condition",
                                "origin": "explicit_text", "source": source, "value": "legs 2 and 3"}]}],
        "crosscheck": [{"final_answer": answer} for answer in crosschecks],
        "explore": explores,
        "narrate": [narrate],
    }
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(outputs)
        calls = []
        invoke = provider.invoke
        provider.invoke = lambda call: (calls.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out")
        try:
            result = pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=text,
                direction={"audience": "m3s1", **(direction or {})}, mode="replay",
                teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="k"))
        finally:
            pipeline.store.close()
        return result, calls


def context_of(call):
    return json.loads(call.payload["input"][1]["content"][0]["text"])


class PlanInPipelineTests(unittest.TestCase):
    def test_a_short_problem_gets_one_path_at_low_effort_and_a_failed_try_goes_up(self):
        result, calls = generate([explore("sqrt(12)"), explore("sqrt(13)")])
        self.assertEqual(result.state, "draft_ready", result.reason)
        explores = [c for c in calls if c.stage == "explore"]
        self.assertEqual([c.route.reasoning_effort for c in explores], ["low", "medium"])
        self.assertEqual(context_of(explores[0])["path_budget"], 1)
        profile = result.provenance["profile"]
        self.assertEqual((profile["solve_depth"], profile["post"]["depth"], profile["explain_depth"]),
                         ("short", "short", "short"))

    def test_a_path_that_only_disagrees_with_the_independent_answer_gets_a_second_opinion_first(self):
        # E0 (2026-10-22): the one-shot independent answer was the wrong side in all three rejections
        result, calls = generate([explore("sqrt(13)")], crosschecks=("sqrt(12)", "sqrt(13)"))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual([c.stage for c in calls].count("explore"), 1)
        crosschecks = [c for c in calls if c.stage == "crosscheck"]
        self.assertEqual([c.request_key.rsplit(":", 1)[1] for c in crosschecks], ["initial", "repair2"])
        self.assertEqual(result.provenance["verification_level"], "cross_checked")

    def test_the_second_opinion_is_asked_once_and_a_still_disagreeing_path_is_re_solved(self):
        result, calls = generate([explore("sqrt(12)"), explore("sqrt(13)")], crosschecks=("sqrt(13)", "sqrt(13)"))
        self.assertEqual(result.state, "draft_ready", result.reason)
        # The first opinion runs on a background thread while explore asks, so where its call lands is scheduling;
        # grade joins it before the re-ask, so initial before repair2 is fixed, and the re-ask (also on the main
        # thread) is recorded before the second explore. Both are asked once and the still-disagreeing path is re-solved.
        stages = [c.stage for c in calls]
        crosschecks = [c for c in calls if c.stage == "crosscheck"]
        self.assertEqual([c.request_key.rsplit(":", 1)[1] for c in crosschecks], ["initial", "repair2"])
        self.assertEqual([s for s in stages if s != "crosscheck"],
                         ["extract", "explore", "explore", "narrate", "illustrate"])
        second_crosscheck = stages.index("crosscheck", stages.index("crosscheck") + 1)
        second_explore = stages.index("explore", stages.index("explore") + 1)
        self.assertLess(second_crosscheck, second_explore)

    def test_a_second_opinion_that_fails_falls_back_to_the_first_and_the_path_is_re_solved(self):
        # The re-ask has no answer left to replay, so it fails; explore goes on with the first opinion instead of
        # failing with it, and the disagreeing path is solved again
        result, calls = generate([explore("sqrt(12)"), explore("sqrt(13)")], crosschecks=("sqrt(13)",))
        self.assertEqual([c.stage for c in calls].count("explore"), 2, result.reason)
        self.assertEqual(result.state, "draft_ready", result.reason)

    def test_a_trap_in_the_solution_deepens_the_explanation(self):
        trap = {"step_id": "s1", "kind": "sign_condition", "note": "길이는 양수이므로 음의 제곱근은 버린다."}
        caution = {"step_id": "s1", "category": "reading", "wrong_math": "",
                   "text": "제곱근은 양수와 음수 두 개지만 길이는 양수이므로 음수는 버린다."}
        narrate = {**NARRATE, "mistakes": [caution], "teacher_points": "길이는 양수라는 조건으로 근을 고르게 지도한다."}
        # The wording states a range, so the sign condition is the problem's own trap and the stated range alone
        # already plans deep solving (calibrated on the CSAT dev split); a one-step solution with one trap is
        # explained at standard depth, the trap still becoming its caution
        result, calls = generate([explore("sqrt(13)", traps=[trap])], narrate=narrate,
                                 text=TEXT + " 단, 빗변의 길이는 0보다 큰 범위에서 구한다.")
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.provenance["profile"]["solve_depth"], "deep")
        plan = result.provenance["profile"]["explanation_plan"]
        self.assertEqual((plan["depth"], plan["teacher_points"], [c["step_id"] for c in plan["cautions"]]),
                         ("standard", "required", ["s1"]))
        self.assertEqual(result.selected_path["traps"], [trap])
        # The caution is labelled from the trap (sign condition), not from the model's category
        self.assertEqual(result.document["mistakes"][0]["category"], "condition")
        self.assertIn("explanation_plan", context_of(next(c for c in calls if c.stage == "narrate")))
        # The same trap on wording without a range is the model's generic warning: no caution, no deepening
        result, _ = generate([explore("sqrt(13)", traps=[trap])])
        self.assertEqual(result.state, "draft_ready", result.reason)
        profile = result.provenance["profile"]
        self.assertEqual((profile["explain_depth"], profile["explanation_plan"]["cautions"], profile["post"]["listed_traps"]),
                         ("short", [], 1))

    def test_a_planned_out_block_is_dropped_and_a_required_one_is_enforced(self):
        # Short depth: no check block; written anyway, it is dropped rather than rejected
        result, _ = generate([explore("sqrt(13)")], narrate={**NARRATE, "check": "구한 값을 대입하면 식이 성립한다."})
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.provenance["profile"]["explanation_plan"]["check"], "omit")
        self.assertEqual(result.document["check"], "")
        # A trap that verification speaks to needs its caution and a check
        trap = {"step_id": "s1", "kind": "extraneous_root", "note": "분모가 0이 되는 근은 버린다."}
        selected = GeneratedPath.from_dict({**explore("sqrt(13)", traps=[trap])["paths"][0], "final_answer": "sqrt(13)"})
        # (the lesson frame: the standard one no longer requires a check its caution already covers, 2027-09)
        plan = explanation_plan(selected, "lesson", "standard", {"s1": "full"})
        with self.assertRaises(ContractError) as caught:
            validate_document(NARRATE, selected, TEXT, "lesson", {"s1": "full"}, plan)
        self.assertIn("check: required for this problem", caught.exception.details)
        self.assertTrue(any(d.startswith("mistakes: expected one caution for each of the steps ['s1']")
                            for d in caught.exception.details), caught.exception.details)

    def test_the_teacher_depth_overrides_both_plans(self):
        result, calls = generate([explore("sqrt(13)")], {"depth": "deep"})
        explore_call = next(c for c in calls if c.stage == "explore")
        self.assertEqual((explore_call.route.reasoning_effort, context_of(explore_call)["path_budget"]), ("high", 3))
        self.assertEqual(result.provenance["profile"]["explain_depth"], "deep")


class ExplanationPlanTests(unittest.TestCase):
    def plan(self, frame, depth, traps=(), density="brief"):
        return explanation_plan(path(2, traps=list(traps), key_steps=0), frame, depth, {"s0": density, "s1": "fold"})

    def test_the_sentence_budget_fits_the_total_and_grows_key_steps_first(self):
        # concept 1 + two full steps of 1-2 + a brief step + a check would reach 7 against a total of 6
        trap = {"step_id": "s1", "kind": "extraneous_root", "note": "근을 버린다."}
        plan = explanation_plan(path(3, traps=[trap], key_steps=1), "standard", "short",
                                {"s0": "full", "s1": "full", "s2": "brief"})
        budget = plan["budget"]
        self.assertLessEqual(sum(budget.values()), plan["total"])
        self.assertEqual(sum(budget.values()), plan["total"])
        self.assertGreaterEqual(budget["s0"], budget["s1"])  # s0 is the key step
        # the caution shows the trap, so the standard frame's check is optional and unbudgeted (2027-09)
        self.assertEqual((budget["s2"], budget.get("check"), budget["caution s1"]), (1, None, 1))
        self.assertIn("Sentence budget", plan_instructions(plan))

    def test_the_mistakes_frame_budgets_the_items_it_requires(self):
        # the frame writes 2-3 items even when the plan lists no caution; unbudgeted, they overran the total
        trap = {"step_id": "s1", "kind": "extraneous_root", "note": "근을 버린다."}
        for traps, extra in (([], ["mistake 1", "mistake 2"]), ([trap], ["mistake 2"])):
            plan = explanation_plan(path(3, traps=traps, key_steps=1), "mistakes", "standard",
                                    {"s0": "full", "s1": "full", "s2": "brief"})
            budget = plan["budget"]
            self.assertEqual([name for name in budget if name.startswith("mistake ")], extra)
            self.assertEqual({budget[name] for name in budget if name.startswith(("mistake ", "caution "))}, {2})
            self.assertEqual(sum(budget.values()), plan["total"])
            self.assertIn("mistakes: exactly 2 items", plan_instructions(plan))
        self.assertNotIn("mistake 1", self.plan("standard", "standard")["budget"])

    def test_depth_scales_the_blocks(self):
        short, standard, deep = (self.plan("standard", d) for d in ("short", "standard", "deep"))
        # the standard frame runs one sentence tighter than lesson (judged length, 2026-10-21)
        self.assertEqual([p["concept"] for p in (short, standard, deep)], ["omit", [1, 1], [1, 2]])
        self.assertEqual([p["check"] for p in (short, standard, deep)], ["omit", "optional", "optional"])
        self.assertEqual([p["total"] for p in (short, standard, deep)], [6, 9, 13])  # two steps: no step allowance
        self.assertEqual([p["teacher_points"] for p in (short, standard, deep)], ["omit", "optional", "required"])
        self.assertEqual([p["full"] for p in (short, standard, deep)], [[1, 2], [1, 2], [2, 3]])

    def test_traps_bring_cautions_and_a_check_when_verification_speaks_to_them(self):
        endpoint = {"step_id": "s0", "kind": "endpoint_comparison", "note": "끝점의 함숫값도 비교한다."}
        plan = self.plan("standard", "short", [endpoint])
        # the caution already shows the endpoint, so the standard frame's check is optional (2027-09); lesson requires it
        self.assertEqual((plan["concept"], plan["check"], plan["teacher_points"]), ([1, 1], "optional", "required"))
        self.assertEqual(self.plan("lesson", "short", [endpoint])["check"], "required")
        self.assertEqual(plan["cautions"][0]["category"], "case")
        sign = {"step_id": "s0", "kind": "sign_condition", "note": "길이는 양수이다."}
        self.assertEqual(self.plan("standard", "short", [sign])["check"], "omit")

    def test_a_boundary_caution_says_which_term_is_the_exception(self):
        boundary = {"step_id": "s0", "kind": "index_boundary", "note": "첫째항은 일반항 공식을 따르지 않는다."}
        plan = self.plan("standard", "standard", [boundary])
        self.assertEqual(plan["cautions"][0]["category"], "case")
        self.assertIn("The boundary caution names the term or index", plan_instructions(plan))
        # the older cautions keep the wording they had: the hint is only emitted for the kind that has one
        endpoint = {"step_id": "s0", "kind": "endpoint_comparison", "note": "끝점의 함숫값도 비교한다."}
        self.assertNotIn("The boundary caution", plan_instructions(self.plan("standard", "standard", [endpoint])))
        # the sentence budget is unchanged: the caution takes its one sentence inside the same total
        self.assertEqual(self.plan("standard", "short", [boundary])["total"], self.plan("standard", "short")["total"])

    def test_the_lesson_frame_always_explains_the_idea(self):
        self.assertEqual(self.plan("lesson", "short")["concept"], [1, 2])
        self.assertEqual(self.plan("lesson", "short")["full"], [2, 3])
        self.assertEqual(self.plan("lesson", "deep")["full"], [2, 4])
        self.assertEqual(self.plan("lesson", "standard")["check"], "required")
        self.assertEqual(self.plan("lesson", "standard")["total"], 13)


class DeepTests(unittest.TestCase):
    def two_paths(self):
        def p(path_id, moves, standards):
            return GeneratedPath.from_dict({"id": path_id, "name": "풀이", "moves": moves, "final_answer": "sqrt(13)",
                                            "steps": [{"id": f"{path_id}s{i}", "move": moves[0], "claim": "주장",
                                                       "math": math, "depends_on": [], "checks": [], "standard": code}
                                                      for i, (code, math) in enumerate(standards)]})
        coordinates = p("p1", ["coords"], [("[10공수2-01-01]", "d^2=2^2+3^2"), ("PRIOR", "d=sqrt(13)")])
        pythagoras = p("p2", ["pythagoras"], [("[9수03-15]", "x^2=2^2+3^2"), ("[9수01-07]", "x=sqrt(13)")])
        return coordinates, pythagoras

    def test_the_path_from_the_class_own_units_wins(self):
        from policy import select_path
        coordinates, pythagoras = self.two_paths()
        compiled = {"must_use": [], "must_not_use": [], "move_preferences": {}}
        allowed = frozenset({"coords", "pythagoras"})
        # Without the ranking the path id decides; for 중3-1 the square-root step is this semester's own content
        self.assertEqual(select_path([coordinates, pythagoras], compiled, allowed)[0].id, "p1")
        chosen, _ = select_path([coordinates, pythagoras], compiled, allowed, lambda q: standardness(q, "m3s1"))
        self.assertEqual(chosen.id, "p2")
        # Classified methods take precedence over the step codes
        methods = {"p1/p1s0": ["coordinate_distance"], "p2/p2s0": ["pythagorean_theorem"], "p2/p2s1": ["routine_calculation"]}
        self.assertEqual(standardness(pythagoras, "m2s2", methods), (0.5, -2))
        # Two paths all in this unit: the shorter one is the standard one (가감법 over a longer 대입법)
        self.assertGreater(standardness(path(5), "m3s1"), standardness(path(6), "m3s1"))

    def test_a_deep_explanation_shows_a_verified_alternative(self):
        coordinates, pythagoras = self.two_paths()
        self.assertIsNone(alternative_for(pythagoras, [pythagoras, coordinates], "standard"))
        alternative = alternative_for(pythagoras, [pythagoras, coordinates], "deep")
        self.assertEqual(alternative.id, "p1")
        plan = explanation_plan(pythagoras, "standard", "deep", {"p2s0": "full", "p2s1": "brief"}, alternative)
        steps = [{"source_step_id": "p2s0", "heading": "피타고라스 정리를 쓴다",
                  "explanation": "두 직각변의 제곱의 합이 빗변의 제곱이다. 따라서 2와 3을 각각 제곱하여 더한다."},
                 {"source_step_id": "p2s1", "heading": "양의 제곱근을 택한다", "explanation": "길이는 양수이다."}]
        base = {"title": "빗변의 길이", "concept": "직각삼각형의 세 변의 관계를 쓴다. 길이는 양수다.", "mistakes": [],
                "check": "", "teacher_points": "길이는 양수라는 조건을 짚도록 지도한다.", "steps": steps}
        good = {**base, "alternative": {"path_id": "p1", "explanation": "두 점을 좌표로 잡아도 된다. 이때 $d^2=2^2+3^2$이다."}}
        _items, doc = validate_document(good, pythagoras, TEXT, "standard", {"p2s0": "full", "p2s1": "brief"}, plan, alternative)
        self.assertEqual(doc["alternative"]["path_id"], "p1")
        # A false closed formula is rejected, and the path id must be the planned one
        bad = {**base, "alternative": {"path_id": "p1", "explanation": "좌표로 잡는다. 이때 $2^2+4^2=13$이다."}}
        with self.assertRaises(ContractError) as caught:
            validate_document(bad, pythagoras, TEXT, "standard", {"p2s0": "full", "p2s1": "brief"}, plan, alternative)
        self.assertTrue(any(d.startswith("alternative") for d in caught.exception.details), caught.exception.details)
        wrong_path = {**good, "alternative": {**good["alternative"], "path_id": "p9"}}
        with self.assertRaises(ContractError) as caught:
            validate_document(wrong_path, pythagoras, TEXT, "standard", {"p2s0": "full", "p2s1": "brief"}, plan, alternative)
        self.assertIn("alternative: explain path p1 as 다른 풀이", caught.exception.details)


class SingleTryTests(unittest.TestCase):
    def test_a_single_try_stops_at_the_first_rejection(self):
        provider_calls = []
        provider = SimpleNamespace(invoke=lambda spec: (provider_calls.append(spec), ProviderResult(output={"steps": []}))[1])
        root = Path(tempfile.mkdtemp())
        pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
        self.addCleanup(pipeline.store.close)
        pipeline.store = SimpleNamespace(add_event=lambda run_id, event: validate_event(event))
        runtime = {"calls": 0, "repair_used": False, "provider_results": [], "result": GenerationResult("run", "failed", "t", 1)}

        def reject(output):
            raise ContractError("rejected")
        with self.assertRaises(PipelineStop):
            pipeline._quality_call(GenerationRequest(teacher_id="t", domain_id="kr-middle-high1-v1", text="x=2",
                                                     idempotency_key="k"),
                                   "run", "narrate", {"problem_text": "x=2"}, NARRATE_SCHEMA, runtime, reject, attempts=1)
        self.assertEqual(len(provider_calls), 1)


class PathBudgetTests(unittest.TestCase):
    """ADR-016 B3: a standard explanation asks for one path; a second only when the teacher's methods choose."""

    def test_standard_asks_for_one_path_unless_a_teacher_method_can_choose(self):
        from problem_profile import path_budget, solve_plan
        plain = {"must_use": [], "must_not_use": [], "move_preferences": {}}
        self.assertEqual(path_budget(solve_plan("standard"), plain), 1)
        self.assertEqual(path_budget(solve_plan("short"), {**plain, "must_use": ["vertex_form"]}), 1)
        for teacher in ({"must_use": ["vertex_form"]}, {"must_not_use": ["derivative"]},
                        {"move_preferences": {"vertex_form": 2}}):
            self.assertEqual(path_budget(solve_plan("standard"), {**plain, **teacher}), 2, teacher)
        self.assertEqual(path_budget(solve_plan("deep"), plain), 3)


if __name__ == "__main__":
    unittest.main()
