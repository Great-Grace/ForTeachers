"""Tests for narration document blocks, schemas, validation and pipeline generation."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import (
    CheckSpec,
    ContractError,
    GeneratedPath,
    GeneratedStep,
    GenerationRequest,
    ProviderResult,
)
from doc_narration import (
    NARRATE_DOC_SCHEMA,
    explanation_plan,
    frame_instructions,
    legacy_plan,
    plan_instructions,
    step_densities,
    unfold_reason,
    validate_document,
)
from pipeline import HarnessPipeline

STEP = GeneratedStep(id="s1", move="isolate_term", claim="상수항을 이항한다", math="2*x = 8", depends_on=[], checks=[])
PATH = GeneratedPath(id="p1", name="이항", moves=["isolate_term"], steps=[STEP], final_answer="4")
SOURCE = "방정식 2x + 3 = 11의 해를 구하시오."


def make_doc(frame="standard", **overrides):
    base = {
        "title": "등식의 성질을 이용한 풀이",
        "concept": "이 문제는 등식의 성질을 이용하여 일차방정식을 해결하는 문제이다.",
        "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 빼면 우변은 $11-3=8$이 된다."}],
        "mistakes": [],
        "check": "$x=4$를 원래 방정식에 대입하여 확인한다.",
        "teacher_points": "이항할 때 부호 처리에 주의하도록 지도한다.",
    }
    if frame == "lesson":
        base["concept"] = "이 문제는 일차방정식의 기본 성질을 학습하는 문제이다. 등식의 양변에 같은 수를 더하거나 빼도 등식이 성립함을 확인한다."
    elif frame == "mistakes":
        base["mistakes"] = [
            {
                "step_id": "s1",
                "category": "direction",
                "wrong_math": "2*x=14",
                "text": "이항할 때 3을 빼지 않고 더하는 실수를 할 수 있다.",
            },
            {
                "step_id": "s1",
                "category": "arithmetic",
                "wrong_math": "2*x=7",
                "text": "11에서 3을 뺄 때 단순 계산 실수를 할 수 있다.",
            },
        ]
    base.update(overrides)
    return base


class DocNarrationTests(unittest.TestCase):
    def test_valid_outputs_pass_all_three_frames(self):
        # Given: valid narration outputs for standard, lesson, and mistakes frames
        standard_doc = make_doc("standard")
        lesson_doc = make_doc("lesson")
        mistakes_doc = make_doc("mistakes")

        # When: each document is validated under its respective frame
        std_items, std_res = validate_document(standard_doc, PATH, SOURCE, "standard")
        lsn_items, lsn_res = validate_document(lesson_doc, PATH, SOURCE, "lesson")
        mst_items, mst_res = validate_document(mistakes_doc, PATH, SOURCE, "mistakes")

        # Then: validation succeeds and returns correct document frames
        self.assertEqual(len(std_items), 1)
        self.assertEqual(std_res["frame"], "standard")
        self.assertEqual(len(lsn_items), 1)
        self.assertEqual(lsn_res["frame"], "lesson")
        self.assertEqual(len(mst_items), 1)
        self.assertEqual(mst_res["frame"], "mistakes")
        self.assertEqual(len(mst_res["mistakes"]), 2)

    def test_formula_fragments_are_rejected_with_guidance(self):
        # Given: relation fragments written as formulas (seen in a live run)
        for fragment in (">0", "x=", "2*x+"):
            doc = make_doc("standard", concept=f"부등호가 ${fragment}$인 경우를 본다.")
            # When / Then
            with self.assertRaises(ContractError) as caught:
                validate_document(doc, PATH, SOURCE, "standard")
            self.assertIn("is a fragment", " ".join(caught.exception.details))
        # A complete relation and a negative number are not fragments.
        validate_document(make_doc("standard", concept="$-2$를 더하면 $2*x=8$이 된다."), PATH, SOURCE, "standard")

    def test_a_step_narrated_twice_is_sent_back_with_its_reason(self):
        # live run L (2026-12-06): step s2 narrated twice came back with no reason and cost a second repair
        doc = make_doc("standard")
        doc["steps"] = [doc["steps"][0], {**doc["steps"][0], "explanation": "음수 해는 버린다."}]
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE, "standard")
        self.assertIn("step s1: narrated 2 times", " | ".join(caught.exception.details))
        doc["steps"] = []
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE, "standard")
        self.assertIn("step s1: missing", " | ".join(caught.exception.details))

    def test_formula_check_timeout_is_not_a_pass(self):
        # Given: the CAS child process times out (bounded returns None)
        with patch("doc_narration.bounded", return_value=None), patch("open_stages.bounded", return_value=None):
            # When / Then: both validators reject instead of releasing unchecked formulas
            with self.assertRaises(ContractError):
                validate_document(make_doc("standard"), PATH, SOURCE, "standard")
            with self.assertRaises(ContractError):
                HarnessPipeline._narration({"steps": make_doc()["steps"]}, PATH, SOURCE)

    def test_mistakes_frame_two_arithmetics_rejected(self):
        # Given: mistakes frame output containing only arithmetic mistakes
        output = make_doc("mistakes", mistakes=[
            {"step_id": "s1", "category": "arithmetic", "wrong_math": "2*x=7", "text": "계산 실수를 할 수 있다."},
            {"step_id": "s1", "category": "arithmetic", "wrong_math": "2*x=9", "text": "또 다른 계산 실수를 할 수 있다."},
        ])
        # When & Then: validation rejects output because arithmetic is limited to <= 1
        with self.assertRaises(ContractError):
            validate_document(output, PATH, SOURCE, "mistakes")

    def test_mistakes_frame_count_one_rejected(self):
        # Given: mistakes frame output with only 1 mistake item (requires 2-3)
        output = make_doc("mistakes", mistakes=[
            {"step_id": "s1", "category": "direction", "wrong_math": "2*x=14", "text": "이항 부호 실수를 할 수 있다."},
        ])
        # When & Then: validation rejects output
        with self.assertRaises(ContractError):
            validate_document(output, PATH, SOURCE, "mistakes")

    def test_standard_frame_drops_a_caution_the_plan_does_not_list(self):
        # Given: standard frame output with a caution although the plan lists none
        output = make_doc("standard", mistakes=[
            {"step_id": "s1", "category": "direction", "wrong_math": "2*x=14", "text": "부호 실수를 할 수 있다."},
        ])
        # When & Then: a block planned out is dropped, not rejected (a rejection costs a paid retry)
        _, document = validate_document(output, PATH, SOURCE, "standard")
        self.assertEqual(document["mistakes"], [])

    def test_a_boundary_caution_is_required_and_labelled_case(self):
        from doc_narration import explanation_plan
        # Given: a path whose solution carries an index-boundary trap (fail-before: the kind was not in the contract)
        boundary = {"step_id": "s1", "kind": "index_boundary", "note": "첫째항은 일반항 공식을 따르지 않는다."}
        chosen = GeneratedPath(id="p1", name="이항", moves=["isolate_term"], steps=[STEP], final_answer="4",
                               traps=[boundary])
        densities = {"s1": "full"}
        plan = explanation_plan(chosen, "standard", "standard", densities)
        self.assertEqual(plan["cautions"][0]["category"], "case")
        # When: the document plans the caution out
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc("standard"), chosen, SOURCE, "standard", densities, plan=plan)
        self.assertTrue(any("caution" in d for d in caught.exception.details), caught.exception.details)
        # Then: writing the caution entry under the plan's step passes and keeps the category
        doc = make_doc("standard", mistakes=[{"step_id": "s1", "category": "case", "wrong_math": "",
                                              "text": "첫째항은 일반항 공식과 다르므로 따로 확인해야 한다."}])
        _items, out = validate_document(doc, chosen, SOURCE, "standard", densities, plan=plan)
        self.assertEqual(out["mistakes"][0]["category"], "case")

    def test_unknown_step_id_rejected(self):
        # Given: mistakes item pointing to a non-existent step_id
        output = make_doc("mistakes", mistakes=[
            {"step_id": "s1", "category": "direction", "wrong_math": "2*x=14", "text": "부호 실수를 할 수 있다."},
            {"step_id": "unknown_step", "category": "reading", "wrong_math": "", "text": "문제 조건을 잘못 읽을 수 있다."},
        ])
        # When & Then: validation rejects output
        with self.assertRaises(ContractError):
            validate_document(output, PATH, SOURCE, "mistakes")

    def test_true_calculation_applied_wrongly_is_a_valid_wrong_example(self):
        # Given: a live-run wrong example that is true arithmetic used on the wrong quantities
        output = make_doc("mistakes", mistakes=[
            {"step_id": "s1", "category": "direction", "wrong_math": "7-1/2=13/2", "text": "음수를 빼는 부호를 놓친다."},
            {"step_id": "s1", "category": "reading", "wrong_math": "", "text": "문제 조건을 잘못 읽을 수 있다."},
        ])
        # When / Then: accepted; only the grammar is checked
        self.assertEqual(len(validate_document(output, PATH, SOURCE, "mistakes")[1]["mistakes"]), 2)

    def test_an_unreadable_wrong_math_is_left_out_and_the_caution_kept(self):
        # Given: mistakes item whose optional wrong_math cannot be read as a formula
        output = make_doc("mistakes", mistakes=[
            {"step_id": "s1", "category": "direction", "wrong_math": "2++=4", "text": "문법 오류 식이다."},
            {"step_id": "s1", "category": "reading", "wrong_math": "", "text": "문제 조건을 잘못 읽을 수 있다."},
        ])
        # When: the document is validated
        mistakes = validate_document(output, PATH, SOURCE, "mistakes")[1]["mistakes"]
        # Then: the formula is dropped, the sentence stays
        self.assertEqual([m["wrong_math"] for m in mistakes], ["", ""])
        self.assertEqual(mistakes[0]["text"], "문법 오류 식이다.")

    def test_lesson_frame_empty_check_rejected(self):
        # Given: lesson frame output with an empty check string
        output = make_doc("lesson", check="")
        # When & Then: validation rejects output because check is required for lesson
        with self.assertRaises(ContractError):
            validate_document(output, PATH, SOURCE, "lesson")

    def test_concept_sentence_count_violation_rejected(self):
        # Given: standard frame output with 3 sentences in concept (requires 1-2)
        output = make_doc("standard", concept="첫 번째 문장이다. 두 번째 문장이다. 세 번째 문장이다.")
        # When & Then: validation rejects output
        with self.assertRaises(ContractError):
            validate_document(output, PATH, SOURCE, "standard")

    def test_concept_false_formula_rejected(self):
        # Given: concept containing a false math formula $2+2=5$
        output = make_doc("standard", concept="이 문제는 $2+2=5$를 다루지 않는 문제이다.")
        # When & Then: validation rejects output
        with self.assertRaises(ContractError):
            validate_document(output, PATH, SOURCE, "standard")

    def test_pipeline_generate_with_mistakes_frame(self):
        # Given: fake provider with frame="mistakes"
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)

            class MockProvider:
                def invoke(self, spec):
                    payload = json.loads(spec.payload["input"][1]["content"][0]["text"]) if isinstance(spec.payload["input"][1]["content"][0]["text"], str) else spec.payload["input"][1]["content"][0]["text"]
                    if spec.stage == "extract":
                        source = payload["source"]
                        output = {
                            "problem_type": "linear_equation",
                            "goal": "Solve equation",
                            "unknowns": [],
                            "multiple_problems": False,
                            "audience": "m1s1",
                            "facts": [
                                {"id": "expression", "key": "expression", "value": "x-2", "origin": "explicit_text", "evidence": "x-2", "source": {**source, "text_span": [0, 3]}},
                                {"id": "relation", "key": "relation", "value": "=", "origin": "explicit_text", "evidence": "=", "source": {**source, "text_span": [3, 4]}},
                            ],
                        }
                    elif spec.stage == "explore":
                        output = {
                            "paths": [{
                                "id": "p1", "name": "Equation", "moves": ["equation"],
                                "steps": [{
                                    "id": "s1", "move": "equation", "claim": "Isolate the variable",
                                    "math": "x=2", "depends_on": [], "standard": "[9수02-04]",
                                    "checks": [{"kind": "equation", "parameters": {}, "source_fact_ids": ["expression", "relation"]}],
                                }],
                                "final_answer": "[2]",
                            }],
                        }
                    elif spec.stage == "narrate":
                        output = {
                            "title": "일차방정식의 풀이",
                            "concept": "이 문제는 일차방정식을 푸는 문제이다.",
                            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "상수항을 우변으로 이항한다. 양변에 2를 더하여 $x$의 값을 구한다."}],
                            "mistakes": [
                                {
                                    "step_id": "s1",
                                    "category": "direction",
                                    "wrong_math": "2+3=14",
                                    "text": "이항할 때 부호를 반대로 적용하지 않는 실수를 할 수 있다.",
                                },
                                {
                                    "step_id": "s1",
                                    "category": "arithmetic",
                                    "wrong_math": "2-3=5",
                                    "text": "계산 과정에서 덧셈 실수를 할 수 있다.",
                                },
                            ],
                            "check": "$x=2$를 원래 식에 대입하여 확인한다.",
                            "teacher_points": "이항할 때 부호 변화를 주의하도록 지도한다.",
                        }
                    else:
                        raise ValueError(f"Unknown stage: {spec.stage}")
                    return ProviderResult(output=output)

            provider = MockProvider()
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            request = GenerationRequest(
                teacher_id="test_teacher",
                domain_id="kr-middle-high1-v1",
                text="x-2=0",
                direction={"frame": "mistakes"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay",
                idempotency_key="test-key-mistakes",
            )
            # When: pipeline.generate executes
            result = pipeline.generate(request)
            # Then: document frame is mistakes and contains at least 2 mistakes
            self.assertEqual(result.document.get("frame"), "mistakes")
            self.assertGreaterEqual(len(result.document.get("mistakes", [])), 2)

    def test_an_extract_estimate_above_the_audience_does_not_stop_solving(self):
        # Given: extract estimates 고2-2 while the teacher requests m3s1
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            seen = {"later": []}

            class MockProvider:
                def invoke(self, spec):
                    payload = json.loads(spec.payload["input"][1]["content"][0]["text"])
                    if spec.stage != "extract":
                        seen["later"].append(spec.stage)
                        return ProviderResult(None, status="failed", error_code="network")
                    seen["payload"] = payload
                    source = payload["source"]
                    return ProviderResult(output={
                        "problem_type": "linear_equation", "goal": "Solve equation", "unknowns": [],
                        "multiple_problems": False, "audience": "h2s2",
                        "facts": [
                            {"id": "expression", "key": "expression", "value": "x-2", "origin": "explicit_text", "evidence": "x-2", "source": {**source, "text_span": [0, 3]}},
                            {"id": "relation", "key": "relation", "value": "=", "origin": "explicit_text", "evidence": "=", "source": {**source, "text_span": [3, 4]}},
                        ],
                    })

            pipeline = HarnessPipeline(root / "inputs", MockProvider(), output_dir=root / "out")
            request = GenerationRequest(
                teacher_id="test_teacher", domain_id="kr-middle-high1-v1", text="x-2=0",
                direction={"frame": "standard", "audience": "m3s1"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay", idempotency_key="test-key-above-audience",
            )
            # When
            result = pipeline.generate(request)
            # Then: solving went on past extract; the estimate is only recorded; extract did not see the audience
            self.assertTrue(seen["later"])
            self.assertNotEqual(result.failure_code, "above_audience")
            self.assertEqual(result.provenance["extracted_audience"], "h2s2")
            self.assertEqual(result.provenance["audience"], "m3s1")
            self.assertNotIn("audience", seen["payload"]["direction"])
            self.assertIn("audience_guide", seen["payload"])

    def test_missing_english_or_too_long_title_rejected(self):
        # Given: missing title
        doc_missing = make_doc("standard")
        del doc_missing["title"]
        with self.assertRaises(ContractError) as caught:
            validate_document(doc_missing, PATH, SOURCE, "standard")
        self.assertTrue(any("title" in d for d in caught.exception.details))

        # Given: English title
        doc_english = make_doc("standard", title="Linear Equation Solution")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc_english, PATH, SOURCE, "standard")
        self.assertTrue(any("title" in d for d in caught.exception.details))

        # Given: title exceeding 30 characters
        doc_too_long = make_doc("standard", title="이 풀이는 아주 길고 복잡한 일차방정식을 단계별로 정리하여 해를 구하는 방법이다")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc_too_long, PATH, SOURCE, "standard")
        self.assertTrue(any("title" in d for d in caught.exception.details))

    def test_a_formula_left_in_a_heading_gets_its_dollars(self):
        # Given: step heading with a formula written without dollars
        doc = make_doc("standard", steps=[{
            "source_step_id": "s1",
            "heading": "거듭제곱 4*2^x를 계산한다.",
            "explanation": "양변에서 3을 빼서 상수항을 없앤다.",
        }])
        # When / Then: it is stored in dollars, the sentence otherwise unchanged
        items, _ = validate_document(doc, PATH, SOURCE, "standard")
        self.assertEqual(items[0]["heading"], "거듭제곱 $4*2^x$를 계산한다.")

    def test_a_unit_with_a_power_left_in_a_heading_is_still_rejected(self):
        doc = make_doc("standard", steps=[{
            "source_step_id": "s1",
            "heading": "넓이 3cm^2를 계산한다.",
            "explanation": "양변에서 3을 빼서 상수항을 없앤다.",
        }])
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE, "standard")
        self.assertTrue(any("formula symbols" in d and "^" in d for d in caught.exception.details))

    def test_explanation_ending_in_hapnida_is_rewritten_in_the_plain_register(self):
        # A polite ending once cost a whole narration call to fix one word; it is rewritten instead (2026-11-22)
        doc = make_doc("standard", steps=[{
            "source_step_id": "s1",
            "heading": "상수항을 이항한다.",
            "explanation": "양변에서 3을 빼서 상수항을 없앱니다.",
        }])
        validated = validate_document(doc, PATH, SOURCE, "standard")
        self.assertIn("상수항을 없앤다.", str(validated))
        self.assertNotIn("없앱니다", str(validated))

    def test_teacher_points_with_haseyo_rejected(self):
        # Given: teacher_points ending in polite imperative register (하세요.)
        doc = make_doc("standard", teacher_points="이항할 때 부호 처리에 주의하도록 지도하세요.")
        # When / Then
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE, "standard")
        self.assertTrue(any("use the plain -다 register" in d for d in caught.exception.details))

    def test_a_teacher_s_formal_register_is_kept_asked_for_and_checked(self):
        # ADR-016 A: an approved -습니다 style is named in the plan's instructions, not rewritten as -다, and a
        # sentence left in -다 is what is wrong
        plan = {**legacy_plan("standard"), "style": {"register": "hamnida"}}
        formal = make_doc("standard", concept="이 문제는 등식의 성질을 이용하여 일차방정식을 해결하는 문제입니다.",
                          steps=[{"source_step_id": "s1", "heading": "상수항을 이항합니다.",
                                  "explanation": "양변에서 3을 빼서 상수항을 없앱니다."}],
                          check="$x=4$를 원래 방정식에 대입하여 확인합니다.",
                          teacher_points="이항할 때 부호 처리에 주의하도록 지도합니다.")
        validated = validate_document(formal, PATH, SOURCE, "standard", plan=plan)
        self.assertIn("상수항을 없앱니다.", str(validated))
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc("standard"), PATH, SOURCE, "standard", plan=plan)
        self.assertTrue(any("concept: end every sentence in -습니다체" in d for d in caught.exception.details))
        self.assertIn("-습니다 register", plan_instructions({**explanation_plan(PATH, "standard", "standard", {"s1": "full"}),
                                                            "style": {"register": "hamnida"}}))
        self.assertIn("plain -다 register", plan_instructions(explanation_plan(PATH, "standard", "standard", {"s1": "full"})))

    def test_a_sentence_length_rule_is_held_in_blocks_of_several_sentences(self):
        long = "등식의 양변에서 같은 수를 빼도 등식이 그대로 성립한다는 성질을 이용해 상수항을 우변으로 옮겨 정리한다."
        plan = {**legacy_plan("lesson"), "style": {"sentence_length": {"max": 20}}}
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc("lesson", concept=f"{long} {long}"), PATH, SOURCE, "lesson", plan=plan)
        self.assertTrue(any(d.startswith("concept: sentences run about") for d in caught.exception.details))

    def test_raw_math_in_prose_gets_its_dollars_and_is_checked(self):
        # Given: prose containing a formula outside $...$
        doc = make_doc("standard", concept="이 문제는 x+1/2를 계산하는 문제이다.")
        # When / Then: it is stored as a formula
        self.assertEqual(validate_document(doc, PATH, SOURCE, "standard")[1]["concept"], "이 문제는 $x+1/2$를 계산하는 문제이다.")
        # A false relation left in the prose is checked like any other formula
        false = make_doc("standard", check="대입하면 2+3=6이므로 성립한다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(false, PATH, SOURCE, "standard")
        self.assertTrue(any("check: false formula $2+3=6$" in d for d in caught.exception.details), caught.exception.details)
        # and its numbers stay under the prose rule: 57 is in neither the problem nor the steps
        computed = make_doc("standard", check="이때 k=57이므로 조건에 맞는다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(computed, PATH, SOURCE, "standard")
        self.assertTrue(any("check: prose numbers ['57']" in d for d in caught.exception.details), caught.exception.details)

    def test_internal_step_ids_in_prose_rejected(self):
        # Given: a check that refers to steps by their internal ids (seen in a DeepSeek run, 2026-10-19)
        doc = make_doc("standard", check="s1과 s2를 차례로 다시 계산하여 확인한다.")
        # When / Then
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE, "standard")
        self.assertTrue(any("internal ids ['s1', 's2']" in d for d in caught.exception.details))

    def test_an_earlier_step_named_by_its_id_is_reworded(self):
        steps = [GeneratedStep(id="s1", move="isolate_term", claim="상수항을 이항한다", math="2*x = 8", depends_on=[], checks=[]),
                 GeneratedStep(id="s2", move="divide", claim="양변을 2로 나눈다", math="x = 4", depends_on=["s1"], checks=[])]
        path = GeneratedPath(id="p1", name="이항", moves=["isolate_term"], steps=steps, final_answer="4")
        rows = [{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 빼서 상수항을 없앤다."},
                {"source_step_id": "s2", "heading": "양변을 나눈다.", "explanation": "s1의 식에서 계수 2로 양변을 나눈다."}]
        doc = make_doc(steps=rows, check="s1에서 구한 식에 값을 넣어 확인한다.")
        items, document = validate_document(doc, path, SOURCE)
        self.assertEqual(items[1]["explanation"], "앞에서 구한 식에서 계수 2로 양변을 나눈다.")
        self.assertEqual(document["check"], "앞에서 구한 식에 값을 넣어 확인한다.")
        # The step's own id, or a later one, has no earlier step to point at
        rows[0]["explanation"] = "s2의 식을 얻기 위해 양변에서 3을 뺀다."
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc(steps=rows), path, SOURCE)
        self.assertTrue(any("s1: internal ids ['s2']" in d for d in caught.exception.details), caught.exception.details)

    def test_a_full_key_step_must_say_why(self):
        key_step = GeneratedStep(id="s1", move="isolate_term", claim="상수항을 이항한다", math="2*x = 8", depends_on=[],
                                 checks=[], key=True)
        path = GeneratedPath(id="p1", name="이항", moves=["isolate_term"], steps=[key_step], final_answer="4")
        what_only = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                      "explanation": "양변에서 3을 뺀다. 그러면 좌변에 $x$의 항만 남는다."}]
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc(steps=what_only), path, SOURCE, "standard", {"s1": "full"})
        self.assertTrue(any("says why" in d for d in caught.exception.details), caught.exception.details)
        why_first = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                      "explanation": "$x$만 남기기 위해 양변에서 3을 뺀다. 그러면 좌변에 $x$의 항만 남는다."}]
        validate_document(make_doc(steps=why_first), path, SOURCE, "standard", {"s1": "full"})
        # a non-key full step is not held to it
        validate_document(make_doc(steps=what_only), PATH, SOURCE, "standard", {"s1": "full"})

    def test_a_sentence_said_in_two_blocks_is_rejected(self):
        doc = make_doc(check="이 문제는 등식의 성질을 이용하여 일차방정식을 해결하는 문제이다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE)
        self.assertTrue(any("repeats a sentence of concept" in d for d in caught.exception.details), caught.exception.details)

    def test_a_repeated_sentence_beside_another_is_left_out_of_the_later_block(self):
        base = make_doc()
        doc = make_doc(teacher_points=base["concept"] + " 이항할 때 부호가 바뀌는 까닭을 등식의 성질로 짚어 준다.")
        _, document = validate_document(doc, PATH, SOURCE)
        self.assertEqual(document["concept"], base["concept"])
        self.assertEqual(document["teacher_points"], "이항할 때 부호가 바뀌는 까닭을 등식의 성질로 짚어 준다.")

    def test_a_concept_restating_the_problem_is_rejected(self):
        doc = make_doc(concept="방정식 $2x+3=11$의 해를 구하는 문제이다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE)
        reasons = [d for d in caught.exception.details if "restates the problem statement" in d]
        self.assertEqual(len(reasons), 1, caught.exception.details)
        self.assertTrue(reasons[0].startswith("concept: "), reasons)

    def test_a_check_repeating_step_1_is_rejected(self):
        doc = make_doc(check="양변에서 3을 빼면 우변은 $11-3=8$이 된다는 것을 확인한다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE)
        reasons = [d for d in caught.exception.details if "repeats the explanation of step s1" in d]
        self.assertEqual(len(reasons), 1, caught.exception.details)
        self.assertTrue(reasons[0].startswith("check: "), reasons)

    def test_a_step_citing_the_concepts_principle_in_a_clause_passes(self):
        # the prompt asks a step that applies the concept's idea to name it in a clause
        principle = "등식의 양변에서 같은 수를 빼도 등식은 성립한다."
        steps = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                  "explanation": "등식의 양변에서 같은 수를 빼도 등식은 성립하므로 양변에서 3을 빼면 우변은 $11-3=8$이 된다."}]
        items, document = validate_document(make_doc(concept=principle, steps=steps), PATH, SOURCE)
        self.assertEqual(document["concept"], principle)
        self.assertEqual(len(items), 1)

    def test_a_check_copying_a_step_sentence_with_light_rewording_is_rejected(self):
        steps = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                  "explanation": "$x$의 항만 남기기 위해 양변에서 3을 빼면 우변은 $11-3=8$이 된다."}]
        doc = make_doc(steps=steps, check="$x$의 항만 남기기 위해 양변에서 3을 빼면 우변은 $11-3=8$이 되는지 다시 확인한다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE)
        reasons = [d for d in caught.exception.details if "repeats the explanation of step s1" in d]
        self.assertEqual(len(reasons), 1, caught.exception.details)
        self.assertTrue(reasons[0].startswith("check: "), reasons)

    def test_a_step_writing_its_own_displayed_formula_is_rejected(self):
        steps = [{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 빼서 $2x=8$로 정리한다."}]
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc(steps=steps), PATH, SOURCE)
        reasons = [d for d in caught.exception.details if "the step's own formula" in d]
        self.assertEqual(len(reasons), 1, caught.exception.details)
        self.assertTrue(reasons[0].startswith("s1: writes $2x=8$"), reasons)

    def test_the_step_formula_appended_after_the_explanation_is_dropped(self):
        steps = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                  "explanation": "양변에서 3을 빼서 상수항을 없앤다. $2x=8$"}]
        items, _ = validate_document(make_doc(steps=steps), PATH, SOURCE)
        self.assertEqual(items[0]["explanation"], "양변에서 3을 빼서 상수항을 없앤다.")
        # A different formula after the last sentence is not the displayed one, and stays
        steps[0]["explanation"] = "양변에서 3을 빼서 상수항을 없앤다. $11-3=8$"
        self.assertIn("$11-3=8$", validate_document(make_doc(steps=steps), PATH, SOURCE)[0][0]["explanation"])

    def test_naming_one_case_of_a_formula_with_several_relations_is_not_a_repeat(self):
        step = GeneratedStep(id="s1", move="case_split", claim="경우를 나눈다", math="a=2 or a=5", depends_on=[], checks=[])
        path = GeneratedPath(id="p1", name="경우", moves=["case_split"], steps=[step], final_answer="2")
        rows = [{"source_step_id": "s1", "heading": "경우를 나눈다.", "explanation": "(i) $a=2$이면 두 근이 겹치므로 따로 본다."}]
        items, _ = validate_document(make_doc(steps=rows, check=""), path, SOURCE)
        self.assertIn("$a=2$이면", items[0]["explanation"])
        # The whole displayed formula in a sentence is still a repeat
        rows[0]["explanation"] = "두 근이 겹치므로 $a=2$ 또는 $a=5$임을 $a=2 or a=5$로 쓴다."
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc(steps=rows, check=""), path, SOURCE)
        self.assertTrue(any("the step's own formula" in d for d in caught.exception.details), caught.exception.details)

    def test_a_title_may_name_a_variable_or_a_figure_but_not_use_english_words(self):
        for title in ("f(x)의 계수 결정", "x좌표 차의 활용", "사각형 ABCD의 넓이"):
            self.assertEqual(validate_document(make_doc(title=title), PATH, SOURCE)[1]["title"], title)
        with self.assertRaises(ContractError) as caught:
            validate_document(make_doc(title="Vieta 공식의 활용"), PATH, SOURCE)
        self.assertTrue(any("title: English words" in d for d in caught.exception.details))

    def test_a_concept_and_check_that_add_something_pass(self):
        doc = make_doc(concept="등식의 양변에서 같은 수를 빼도 등식은 성립하므로 상수항부터 없앤다.",
                       check="$x=4$를 원래 방정식에 대입하면 좌변과 우변이 모두 11이다.")
        items, document = validate_document(doc, PATH, SOURCE)
        self.assertEqual(len(items), 1)
        self.assertTrue(document["concept"] and document["check"])

    def test_a_concept_that_gives_the_answer_is_rejected(self):
        doc = make_doc(concept="이항하면 답은 $x=4$이다.")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE)
        self.assertTrue(any("gives the final answer" in d for d in caught.exception.details), caught.exception.details)
        validate_document(make_doc(concept="등식의 성질로 $x$의 계수를 1로 만드는 문제이다."), PATH, SOURCE)

    def test_a_document_over_its_sentence_total_is_rejected(self):
        from doc_narration import explanation_plan
        plan = explanation_plan(PATH, "standard", "short", {"s1": "full"})
        # The model is given 6; the hard limit is the next depth's total, so a slight overrun costs no paid retry
        self.assertEqual((plan["total"], plan["hard"]["total"]), (6, 9))
        long_steps = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "양변에서 3을 뺀다. 그러면 좌변에 $x$의 항만 남는다. 이는 등식의 성질이다. 양변을 같은 수로 바꾼 것이다."}]
        doc = make_doc(steps=long_steps, concept="등식의 성질을 쓰는 문제이다.",
                       check="$x=4$를 넣으면 $2*4+3=11$이다. 좌변과 우변이 같다. 그러므로 해가 맞다.")
        validate_document(copy.deepcopy(doc), PATH, SOURCE, "standard", {"s1": "full"}, {**plan, "check": "optional"})
        doc["check"] += " 다른 값은 성립하지 않는다. 해는 하나뿐이다. 검산이 끝난다."
        # An optional check that alone overruns the total is left out rather than paid for again (2026-11-22)
        _, kept = validate_document(copy.deepcopy(doc), PATH, SOURCE, "standard", {"s1": "full"},
                                    {**plan, "check": "optional"})
        self.assertEqual(kept["check"], "")
        with self.assertRaises(ContractError) as caught:
            validate_document(doc, PATH, SOURCE, "standard", {"s1": "full"}, {**plan, "check": "required"})
        self.assertTrue(any("sentences for students, at most 9" in d for d in caught.exception.details), caught.exception.details)

    def test_model_habits_are_normalized_instead_of_rejected(self):
        # x² in prose becomes $x^2$, a unit keeps its superscript, a bare operator is a mention, geometry is shown as written
        steps = [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                  "explanation": "양변에서 3을 빼서 상수항을 없앤다. 넓이의 단위는 cm²이고 x²은 제곱을 뜻한다."}]
        doc = make_doc(steps=steps, check="부등호 $<=$ 를 쓴다. 이때 $OM \\perp AB$이고 $f'(x)$는 도함수이다.")
        items, document = validate_document(doc, PATH, SOURCE)
        self.assertIn("cm²이고 $x^2$은", items[0]["explanation"])
        self.assertIn("$\\le$", document["check"])
        self.assertIn("$OM \\perp AB$", document["check"])

    def test_valid_document_returns_title(self):
        # Given: fully valid document with Korean title and -다 register
        doc = make_doc("standard", title="등식의 성질을 이용한 풀이")
        # When
        items, res = validate_document(doc, PATH, SOURCE, "standard")
        # Then
        self.assertEqual(res["title"], "등식의 성질을 이용한 풀이")
        self.assertEqual(items[0]["heading"], "상수항을 이항한다.")

    def test_densities_none_keeps_old_behaviour(self):
        # Given: standard doc with 1-sentence explanation
        doc = make_doc("standard")
        # When: validated with densities=None
        items, _res = validate_document(doc, PATH, SOURCE, "standard", densities=None)
        # Then: passes as before
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["heading"], "상수항을 이항한다.")

    def test_a_fold_step_written_anyway_is_emptied(self):
        # Given: doc with non-empty heading and explanation for a fold step
        doc = make_doc("standard")
        # When: validated
        items, _ = validate_document(doc, PATH, SOURCE, "standard", densities={"s1": "fold"})
        # Then: the step keeps its row and shows its formula without sentences; its short title stays (2027-09
        # second judged round: untitled formula lines; the server shows the title only if it passes the label checks)
        self.assertEqual(items, [{"source_step_id": "s1", "heading": doc["steps"][0]["heading"], "explanation": ""}])

    def test_a_fold_step_left_out_of_the_list_gets_its_empty_row(self):
        steps = [STEP, GeneratedStep(id="s2", move="divide", claim="양변을 2로 나눈다", math="x = 4", depends_on=["s1"], checks=[])]
        path = GeneratedPath(id="p1", name="이항", moves=["isolate_term"], steps=steps, final_answer="4")
        items, _ = validate_document(make_doc(), path, SOURCE, "standard", densities={"s1": "brief", "s2": "fold"})
        self.assertEqual([row["source_step_id"] for row in items], ["s1", "s2"])
        self.assertEqual(items[1], {"source_step_id": "s2", "heading": "", "explanation": ""})
        # A step that is not folded cannot be left out
        with self.assertRaises(ContractError):
            validate_document(make_doc(), path, SOURCE, "standard", densities={"s1": "brief", "s2": "brief"})

    def test_fold_with_empty_strings_accepted_and_text_checks_skipped(self):
        # Given: doc with empty heading and explanation for fold step
        doc = make_doc("standard", steps=[{"source_step_id": "s1", "heading": "", "explanation": ""}])
        # When: validated with densities={"s1": "fold"}
        items, _res = validate_document(doc, PATH, SOURCE, "standard", densities={"s1": "fold"})
        # Then: passes and keeps fold step with empty strings
        self.assertEqual(items[0]["heading"], "")
        self.assertEqual(items[0]["explanation"], "")

    def test_brief_step_sentence_counts(self):
        # Given: doc with 1-sentence explanation for brief step
        doc_1 = make_doc("standard", steps=[{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 뺀다."}])
        items, _res = validate_document(doc_1, PATH, SOURCE, "standard", densities={"s1": "brief"})
        self.assertEqual(len(items), 1)

        # Given: doc with 2-sentence explanation for brief step
        doc_2 = make_doc("standard", steps=[{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 뺀다. 식을 정리한다."}])
        with self.assertRaises(ContractError) as caught:
            validate_document(doc_2, PATH, SOURCE, "standard", densities={"s1": "brief"})
        self.assertTrue(any("expected 1 sentence" in d for d in caught.exception.details))

    def test_full_step_sentence_counts(self):
        # Given: doc with 1-sentence explanation for full step
        doc_1 = make_doc("standard", steps=[{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 뺀다."}])
        with self.assertRaises(ContractError) as caught:
            validate_document(doc_1, PATH, SOURCE, "standard", densities={"s1": "full"})
        self.assertTrue(any("expected 2-4 sentences" in d for d in caught.exception.details))

        # Given: doc with 2-sentence explanation for full step
        doc_2 = make_doc("standard", steps=[{"source_step_id": "s1", "heading": "상수항을 이항한다.", "explanation": "양변에서 3을 뺀다. 식을 정리하면 좌변에 $x$의 항만 남는다."}])
        items, _res = validate_document(doc_2, PATH, SOURCE, "standard", densities={"s1": "full"})
        self.assertEqual(len(items), 1)

    def test_all_fold_accepted(self):
        # Given: path with 2 steps, both marked as fold
        step1 = GeneratedStep(id="s1", move="isolate", claim="이항한다", math="2*x=8", depends_on=[], checks=[])
        step2 = GeneratedStep(id="s2", move="divide", claim="나눈다", math="x=4", depends_on=["s1"], checks=[])
        path2 = GeneratedPath(id="p2", name="풀이", moves=["isolate", "divide"], steps=[step1, step2], final_answer="4")
        doc = make_doc("standard", steps=[
            {"source_step_id": "s1", "heading": "", "explanation": ""},
            {"source_step_id": "s2", "heading": "", "explanation": ""},
        ])
        # When: validated with both steps as fold
        items, _res = validate_document(doc, path2, SOURCE, "standard", densities={"s1": "fold", "s2": "fold"})
        # Then: all fold rows are accepted and kept as empty strings
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["heading"], "")
        self.assertEqual(items[0]["explanation"], "")
        self.assertEqual(items[1]["heading"], "")
        self.assertEqual(items[1]["explanation"], "")

    def test_step_densities_mapping(self):
        # Given: steps with PRIOR, unknown code, and above audience level
        step_prior = GeneratedStep(id="s1", move="m1", claim="c1", math="x=1", depends_on=[], checks=[], standard="PRIOR")
        step_unknown = GeneratedStep(id="s2", move="m2", claim="c2", math="x=2", depends_on=[], checks=[], standard="UNKNOWN_CODE")
        step_above = GeneratedStep(id="s3", move="m3", claim="c3", math="x=3", depends_on=[], checks=[], standard="[12미적Ⅰ-01-01]")
        path = GeneratedPath(id="p", name="풀이", moves=["m1", "m2", "m3"], steps=[step_unknown, step_prior, step_above], final_answer="3")
        # When: mapped against m1s1 audience
        d = step_densities(path, "m1s1")
        # Then: PRIOR -> fold (its formula continues the line above it), unknown -> full, above -> full
        self.assertEqual(d["s1"], "fold")
        self.assertEqual(d["s2"], "full")
        self.assertEqual(d["s3"], "full")

    def test_only_computation_is_folded(self):
        def step(step_id, role):
            return GeneratedStep(id=step_id, move="m", claim="c", math="x=1", depends_on=[], checks=[],
                                 standard="PRIOR", role=role)
        path = GeneratedPath(id="p", name="풀이", moves=["m"], final_answer="1",
                             steps=[step("s1", "setup"), step("s2", "compute"), step("s3", "check")])
        for frame in ("standard", "mistakes"):
            self.assertEqual(step_densities(path, "m1s1", frame), {"s1": "brief", "s2": "fold", "s3": "brief"})

    def test_a_computation_is_folded_only_when_its_formula_continues_the_line_above(self):
        def step(step_id, math="x=1", checks=()):
            return GeneratedStep(id=step_id, move="m", claim="c", math=math, depends_on=[], checks=list(checks),
                                 standard="PRIOR")

        def densities(steps, traps=()):
            return step_densities(GeneratedPath(id="p", name="풀이", moves=["m"], final_answer="1", steps=steps,
                                                traps=list(traps)), "m1s1")
        # The first formula of the path has nothing above it; the ones after it continue it
        self.assertEqual(densities([step("s1"), step("s2"), step("s3")]), {"s1": "brief", "s2": "fold", "s3": "fold"})
        # A step after one without a formula has nothing on screen to continue, and a step without a formula would
        # show nothing at all
        self.assertEqual(densities([step("s1"), step("s2", math=""), step("s3"), step("s4")]),
                         {"s1": "brief", "s2": "brief", "s3": "brief", "s4": "fold"})
        # A trap names the step (a root is dropped there): with or without the checker's later flag on the trap
        for trap in ({"step_id": "s3", "kind": "extraneous_root", "note": "근 하나를 버린다."},
                     {"step_id": "s3", "kind": "extraneous_root", "note": "근 하나를 버린다.", "confirmed": True}):
            self.assertEqual(densities([step("s1"), step("s2"), step("s3")], [trap]),
                             {"s1": "brief", "s2": "fold", "s3": "brief"})
        # A trap without a step id, or naming a step that is not in the path, changes nothing
        self.assertEqual(densities([step("s1"), step("s2")], [{"kind": "rounding"}, {"step_id": "s9", "kind": "rounding"}]),
                         {"s1": "brief", "s2": "fold"})
        # Verbal reasoning cannot be read off a formula line
        reasoning = CheckSpec(kind="reasoning")
        self.assertEqual(densities([step("s1"), step("s2", checks=[reasoning]), step("s3", checks=[CheckSpec(kind="identity")])]),
                         {"s1": "brief", "s2": "brief", "s3": "fold"})

    def test_the_reason_a_step_is_not_folded_is_read_from_recorded_dicts_too(self):
        steps = [{"id": "s1", "math": "x=1", "checks": []}, {"id": "s2", "math": "x=1", "checks": [{"kind": "reasoning"}]},
                 {"id": "s3", "math": "", "checks": []}, {"id": "s4", "math": "x=1"}, {"id": "s5", "math": "x=1"},
                 {"id": "s6", "math": "x=1"}]
        self.assertEqual([unfold_reason(steps, index, {"s6"}) for index in range(6)],
                         ["no_anchor", "reasoning", "no_formula", "no_anchor", None, "trap"])

    def test_key_flag_is_optional_on_recorded_paths(self):
        step = {"id": "s1", "move": "m", "claim": "c", "math": "x=1", "depends_on": [], "checks": []}
        base = {"id": "p", "name": "n", "moves": ["m"], "final_answer": "1"}
        self.assertFalse(GeneratedPath.from_dict({**base, "steps": [step]}).steps[0].key)
        self.assertTrue(GeneratedPath.from_dict({**base, "steps": [{**step, "key": True}]}).steps[0].key)
        with self.assertRaises(ContractError):
            GeneratedPath.from_dict({**base, "steps": [{**step, "key": "yes"}]})

    def test_key_steps_are_full_and_lesson_never_folds(self):
        routine = GeneratedStep(id="s1", move="m1", claim="c1", math="x=1", depends_on=[], checks=[], standard="PRIOR")
        key = GeneratedStep(id="s2", move="m2", claim="c2", math="x=2", depends_on=[], checks=[], standard="PRIOR",
                            key=True)
        path = GeneratedPath(id="p", name="풀이", moves=["m1", "m2"], steps=[key, routine], final_answer="2")
        self.assertEqual(step_densities(path, "m1s1"), {"s1": "fold", "s2": "full"})
        self.assertEqual(step_densities(path, "m1s1", "mistakes"), {"s1": "fold", "s2": "full"})
        self.assertEqual(step_densities(path, "m1s1", "lesson"), {"s1": "brief", "s2": "full"})


class SummaryTests(unittest.TestCase):
    """The one-sentence summary of the approach: asked for, checked like any sentence, left out when it fails."""

    GOOD = "상수항을 이항한 뒤 양변을 $x$의 계수로 나누어 해를 구한다."

    def summary(self, text, **overrides):
        return validate_document(make_doc(summary=text, **overrides), PATH, SOURCE, "standard")[1]["summary"]

    def test_the_schema_and_both_instructions_ask_for_it(self):
        self.assertIn("summary", NARRATE_DOC_SCHEMA["required"])
        self.assertEqual(list(NARRATE_DOC_SCHEMA["properties"])[-1], "summary")
        for frame in ("standard", "lesson", "mistakes"):
            self.assertIn("summary is exactly one Korean sentence", frame_instructions(frame))
        plan = explanation_plan(PATH, "standard", "short", {"s1": "full"})
        self.assertIn("summary: always exactly 1 sentence", plan_instructions(plan))
        self.assertNotIn("summary", plan["budget"])

    def test_a_good_summary_is_kept_and_stays_outside_the_sentence_total(self):
        self.assertEqual(self.summary(self.GOOD), self.GOOD)
        plan = explanation_plan(PATH, "standard", "standard", {"s1": "full"})
        doc = make_doc(summary=self.GOOD, teacher_points="")
        counted = {**plan, "total": 3}  # concept, one step sentence and the check: the summary would be a fourth
        self.assertEqual(validate_document(doc, PATH, SOURCE, "standard", {"s1": "full"}, counted)[1]["summary"], self.GOOD)

    def test_an_explanation_recorded_without_a_summary_has_an_empty_one(self):
        self.assertEqual(validate_document(make_doc(), PATH, SOURCE, "standard")[1]["summary"], "")
        self.assertEqual(self.summary("  "), "")
        self.assertEqual(self.summary(None), "")

    def test_a_summary_that_breaks_a_sentence_rule_is_left_out_and_the_explanation_stands(self):
        for bad in ("상수항을 이항한 뒤 계수로 나누어 해를 구하세요.",          # register
                    "상수항을 이항한다. 그다음 계수로 나눈다.",                  # two sentences
                    "s1의 식을 정리하여 해를 구한다.",                           # an internal id
                    "양변에 37을 곱하여 해를 구한다.",                           # a number from nowhere
                    "상수항을 이항한 뒤 $2+2=5$임을 이용하여 해를 구한다.",      # a false formula
                    "isolate 방법으로 상수항을 넘겨 해를 구한다.",               # an English word
                    "상수항을 이항한 뒤 " + "양변을 같은 수로 나누고 " * 12 + "해를 구한다."):  # too long
            with self.subTest(summary=bad):
                self.assertEqual(self.summary(bad), "")

    def test_a_formula_written_without_dollars_is_made_regular_like_any_other(self):
        self.assertEqual(self.summary("상수항을 이항하여 2*x=8로 정리한 뒤 해를 구한다."),
                         "상수항을 이항하여 $2*x=8$로 정리한 뒤 해를 구한다.")


class SummaryPipelineTests(unittest.TestCase):
    def run_pipeline(self, narration):
        import test_illustrate_stage as illustrate
        provider = illustrate.ScriptedProvider(narrations=[narration])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            return pipeline.generate(GenerationRequest(
                teacher_id="t1", domain_id="kr-middle-high1-v1", text="x-2=0", mode="replay", idempotency_key="summary",
                direction={"frame": "standard"}, teacher_policy={"version": 1, "teacher_id": "t1", "rules": []}))

    def test_a_narration_recorded_before_the_summary_existed_still_loads(self):
        import test_illustrate_stage as illustrate
        result = self.run_pipeline(illustrate.NARRATION)
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.document["summary"], "")

    def test_the_summary_reaches_the_result_document(self):
        import test_illustrate_stage as illustrate
        result = self.run_pipeline({**illustrate.NARRATION, "alternative": {"path_id": "", "explanation": ""},
                                    "summary": "상수항을 우변으로 넘겨 미지수의 값을 구한다."})
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.document["summary"], "상수항을 우변으로 넘겨 미지수의 값을 구한다.")


if __name__ == "__main__":
    unittest.main()

