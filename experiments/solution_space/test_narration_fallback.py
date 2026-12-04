"""Tests for pipeline narration fallback when narration is rejected."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import GenerationRequest, ProviderResult
from ledger import BudgetError
from pipeline import HarnessPipeline
from providers import ProviderError


class NarrationFallbackTests(unittest.TestCase):
    def test_narrate_rejected_on_every_budgeted_attempt_falls_back_to_draft_ready(self):
        # Given: provider returns valid extract and explore, but invalid narration on every attempt
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            narrate_calls = []

            class MockProvider:
                def invoke(self, spec):
                    payload = (
                        json.loads(spec.payload["input"][1]["content"][0]["text"])
                        if isinstance(spec.payload["input"][1]["content"][0]["text"], str)
                        else spec.payload["input"][1]["content"][0]["text"]
                    )
                    if spec.stage == "extract":
                        source = payload["source"]
                        output = {
                            "problem_type": "linear_equation",
                            "goal": "Solve equation",
                            "unknowns": [],
                            "multiple_problems": False,
                            "audience": "m1s1",
                            "facts": [
                                {
                                    "id": "expression",
                                    "key": "expression",
                                    "value": "x-2",
                                    "origin": "explicit_text",
                                    "evidence": "x-2",
                                    "source": {**source, "text_span": [0, 3]},
                                },
                                {
                                    "id": "relation",
                                    "key": "relation",
                                    "value": "=",
                                    "origin": "explicit_text",
                                    "evidence": "=",
                                    "source": {**source, "text_span": [3, 4]},
                                },
                            ],
                        }
                    elif spec.stage == "explore":
                        output = {
                            "paths": [
                                {
                                    "id": "p1",
                                    "name": "Equation",
                                    "moves": ["equation"],
                                    "steps": [
                                        {
                                            "id": "s1",
                                            "move": "equation",
                                            "claim": "Isolate the variable",
                                            "math": "x=2",
                                            "depends_on": [],
                                            "standard": "[9수02-04]",
                                            "checks": [
                                                {
                                                    "kind": "equation",
                                                    "parameters": {},
                                                    "source_fact_ids": ["expression", "relation"],
                                                }
                                            ],
                                        }
                                    ],
                                    "final_answer": "[2]",
                                }
                            ],
                        }
                    elif spec.stage == "narrate":
                        narrate_calls.append(spec)
                        # Invalid narration: a step explanation (always checked, unlike a planned-out block) with
                        # the false formula $2+2=5$
                        output = {
                            "title": "일차방정식의 풀이",
                            "concept": "등식의 성질을 쓴다.",
                            "steps": [
                                {
                                    "source_step_id": "s1",
                                    "heading": "이항",
                                    "explanation": "이항하여 $x=2$를 구한다. 이때 $2+2=5$이다.",
                                }
                            ],
                            "mistakes": [],
                            "check": "$x=2$를 대입한다.",
                            "teacher_points": "주의점",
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
                direction={"frame": "standard"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay",
                idempotency_key="test-key-fallback",
            )
            # When: pipeline.generate executes
            result = pipeline.generate(request)

            # Then: every attempt the run's call budget could hold was executed
            self.assertEqual(len(narrate_calls), 4)  # three repairs, the last one from the unspent call budget
            # Result state is draft_ready and fallback provenance recorded
            self.assertEqual(result.state, "draft_ready")
            self.assertIs(result.provenance.get("narration_fallback"), True)
            self.assertIn("narration_fallback", result.human_review_pending)
            # Narration rows have empty heading and explanation
            self.assertEqual(len(result.narration), 1)
            self.assertEqual(result.narration[0]["source_step_id"], "s1")
            self.assertEqual(result.narration[0]["heading"], "")
            self.assertEqual(result.narration[0]["explanation"], "")
            # Document has empty fields
            self.assertEqual(result.document.get("title"), "")
            self.assertEqual(result.document.get("frame"), "standard")
            self.assertEqual(result.document.get("concept"), "")
            self.assertEqual(result.document.get("mistakes"), [])
            self.assertEqual(result.document.get("check"), "")
            self.assertEqual(result.document.get("teacher_points"), "")

    def _provider(self, narrate_outputs, narrate_calls):
        """A provider that serves the linear-equation extract/explore above and pops one narration output per call."""
        class MockProvider:
            def invoke(self, spec):
                payload = (
                    json.loads(spec.payload["input"][1]["content"][0]["text"])
                    if isinstance(spec.payload["input"][1]["content"][0]["text"], str)
                    else spec.payload["input"][1]["content"][0]["text"]
                )
                if spec.stage == "extract":
                    source = payload["source"]
                    output = {
                        "problem_type": "linear_equation",
                        "goal": "Solve equation",
                        "unknowns": [],
                        "multiple_problems": False,
                        "audience": "m1s1",
                        "facts": [
                            {"id": "expression", "key": "expression", "value": "x-2",
                             "origin": "explicit_text", "evidence": "x-2", "source": {**source, "text_span": [0, 3]}},
                            {"id": "relation", "key": "relation", "value": "=",
                             "origin": "explicit_text", "evidence": "=", "source": {**source, "text_span": [3, 4]}},
                        ],
                    }
                elif spec.stage == "explore":
                    output = {
                        "paths": [{
                            "id": "p1", "name": "Equation", "moves": ["equation"],
                            "steps": [{
                                "id": "s1", "move": "equation", "claim": "Isolate the variable",
                                "math": "x=2", "depends_on": [], "standard": "[9수02-04]",
                                "checks": [{"kind": "equation", "parameters": {},
                                            "source_fact_ids": ["expression", "relation"]}],
                            }],
                            "final_answer": "[2]",
                        }],
                    }
                elif spec.stage == "narrate":
                    narrate_calls.append(spec)
                    output = narrate_outputs.pop(0) if len(narrate_outputs) > 1 else narrate_outputs[0]
                else:
                    raise ValueError(f"Unknown stage: {spec.stage}")
                return ProviderResult(output=output)
        return MockProvider()

    def test_a_failed_narration_is_repaired_before_it_is_given_up(self):
        # Given: the first narration output is rejected for a false formula and the repair writes a valid one
        invalid = {
            "title": "일차방정식의 풀이",
            "concept": "이 문제는 일차방정식을 푸는 문제이다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "상수항을 우변으로 이항한다. 이때 $2+2=5$이다."}],
            "mistakes": [],
            "check": "$x=2$를 원래 식에 대입하여 확인한다.",
            "teacher_points": "",
        }
        valid = {
            "title": "일차방정식의 풀이",
            "concept": "이 문제는 일차방정식을 푸는 문제이다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "상수항을 우변으로 이항한다. 양변에 2를 더하여 $x$의 값을 구한다."}],
            "mistakes": [],
            "check": "$x=2$를 원래 식에 대입하여 확인한다.",
            "teacher_points": "",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            narrate_calls = []
            pipeline = HarnessPipeline(root / "inputs", self._provider([invalid, valid], narrate_calls),
                                       output_dir=root / "out")
            request = GenerationRequest(
                teacher_id="test_teacher", domain_id="kr-middle-high1-v1", text="x-2=0",
                direction={"frame": "standard"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay", idempotency_key="test-key-repaired",
            )
            # When
            result = pipeline.generate(request)

            # Then: one repair produced the released explanation; no fallback was recorded
            self.assertEqual(len(narrate_calls), 2)
            self.assertEqual(result.state, "draft_ready")
            self.assertFalse(result.provenance.get("narration_fallback", False))
            self.assertEqual(result.narration[0]["heading"], "상수항을 이항한다.")
            self.assertEqual(result.document.get("title"), "일차방정식의 풀이")

    def test_a_second_run_after_a_failed_explanation_reuses_the_verified_solution(self):
        # Given: four rejected narrations (the first run gives up), then a valid one for the second run
        invalid = {
            "title": "일차방정식의 풀이", "concept": "이 문제는 일차방정식을 푸는 문제이다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "상수항을 우변으로 이항한다. 이때 $2+2=5$이다."}],
            "mistakes": [], "check": "$x=2$를 원래 식에 대입하여 확인한다.", "teacher_points": "",
        }
        valid = {**invalid, "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                                       "explanation": "상수항을 우변으로 이항한다. 양변에 2를 더하여 $x$의 값을 구한다."}]}
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            narrate_calls, stages = [], []
            provider = self._provider([invalid, invalid, invalid, invalid, valid], narrate_calls)
            invoke = provider.invoke
            provider.invoke = lambda spec: (stages.append(spec.stage), invoke(spec))[1]
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")

            def request(key, text="x-2=0"):
                return GenerationRequest(
                    teacher_id="test_teacher", domain_id="kr-middle-high1-v1", text=text,
                    direction={"frame": "standard"},
                    teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                    mode="replay", idempotency_key=key)
            first = pipeline.generate(request("job-1:p1"))
            self.assertIs(first.provenance.get("narration_fallback"), True)
            solving = [stage for stage in stages if stage != "narrate"]

            # When: the teacher asks for the same problem again (a new job, so a new key)
            del stages[:]
            second = pipeline.generate(request("job-2:p1"))

            # Then: only the explanation was asked for; the solution is the one already verified
            self.assertEqual(stages, ["narrate"], solving)
            self.assertEqual(second.state, "draft_ready")
            self.assertFalse(second.provenance.get("narration_fallback", False))
            self.assertEqual(second.provenance.get("resumed_from"), first.generation_id)
            self.assertEqual(second.selected_path, first.selected_path)
            self.assertEqual(second.checks, first.checks)
            self.assertEqual(second.provenance["verification_level"], first.provenance["verification_level"])

            # And: the kept solution is used once and never for another teacher's or another problem's request
            del stages[:]
            third = pipeline.generate(request("job-3:p1"))
            self.assertIn("extract", stages)
            self.assertIsNone(third.provenance.get("resumed_from"))

    def test_a_kept_solution_is_not_used_when_resuming_is_off(self):
        invalid = {
            "title": "일차방정식의 풀이", "concept": "이 문제는 일차방정식을 푸는 문제이다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "상수항을 우변으로 이항한다. 이때 $2+2=5$이다."}],
            "mistakes": [], "check": "$x=2$를 원래 식에 대입하여 확인한다.", "teacher_points": "",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            narrate_calls, stages = [], []
            provider = self._provider([invalid], narrate_calls)
            invoke = provider.invoke
            provider.invoke = lambda spec: (stages.append(spec.stage), invoke(spec))[1]
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out", resume_solved=False)
            for key in ("a", "b"):
                pipeline.generate(GenerationRequest(
                    teacher_id="test_teacher", domain_id="kr-middle-high1-v1", text="x-2=0",
                    direction={"frame": "standard"},
                    teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                    mode="replay", idempotency_key=key))
            self.assertEqual(stages.count("extract"), 2)

    def test_the_extra_narration_attempt_waits_for_call_budget(self):
        # Given: only three calls of the run's limit are left after extract and explore
        invalid = {
            "title": "일차방정식의 풀이",
            "concept": "이 문제는 일차방정식을 푸는 문제이다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "상수항을 우변으로 이항한다. 이때 $2+2=5$이다."}],
            "mistakes": [],
            "check": "$x=2$를 원래 식에 대입하여 확인한다.",
            "teacher_points": "",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            narrate_calls = []
            pipeline = HarnessPipeline(root / "inputs", self._provider([invalid], narrate_calls),
                                       output_dir=root / "out")
            pipeline.call_limit = 5  # extract + explore + three narrate attempts
            request = GenerationRequest(
                teacher_id="test_teacher", domain_id="kr-middle-high1-v1", text="x-2=0",
                direction={"frame": "standard"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay", idempotency_key="test-key-tight-budget",
            )
            # When
            result = pipeline.generate(request)

            # Then: the stage gives up at the budget and records the fallback instead of a budget failure
            self.assertEqual(len(narrate_calls), 3)
            self.assertEqual(result.state, "draft_ready")
            self.assertIs(result.provenance.get("narration_fallback"), True)

    def test_narrate_provider_failure_does_not_fall_back(self):
        # Given: provider fails with ProviderError on narrate
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)

            class MockProvider:
                def invoke(self, spec):
                    payload = (
                        json.loads(spec.payload["input"][1]["content"][0]["text"])
                        if isinstance(spec.payload["input"][1]["content"][0]["text"], str)
                        else spec.payload["input"][1]["content"][0]["text"]
                    )
                    if spec.stage == "extract":
                        source = payload["source"]
                        output = {
                            "problem_type": "linear_equation",
                            "goal": "Solve equation",
                            "unknowns": [],
                            "multiple_problems": False,
                            "audience": "m1s1",
                            "facts": [
                                {
                                    "id": "expression",
                                    "key": "expression",
                                    "value": "x-2",
                                    "origin": "explicit_text",
                                    "evidence": "x-2",
                                    "source": {**source, "text_span": [0, 3]},
                                },
                                {
                                    "id": "relation",
                                    "key": "relation",
                                    "value": "=",
                                    "origin": "explicit_text",
                                    "evidence": "=",
                                    "source": {**source, "text_span": [3, 4]},
                                },
                            ],
                        }
                    elif spec.stage == "explore":
                        output = {
                            "paths": [
                                {
                                    "id": "p1",
                                    "name": "Equation",
                                    "moves": ["equation"],
                                    "steps": [
                                        {
                                            "id": "s1",
                                            "move": "equation",
                                            "claim": "Isolate the variable",
                                            "math": "x=2",
                                            "depends_on": [],
                                            "standard": "[9수02-04]",
                                            "checks": [
                                                {
                                                    "kind": "equation",
                                                    "parameters": {},
                                                    "source_fact_ids": ["expression", "relation"],
                                                }
                                            ],
                                        }
                                    ],
                                    "final_answer": "[2]",
                                }
                            ],
                        }
                    elif spec.stage == "narrate":
                        raise ProviderError("upstream_500", "LLM internal error")
                    else:
                        raise ValueError(f"Unknown stage: {spec.stage}")
                    return ProviderResult(output=output)

            provider = MockProvider()
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            request = GenerationRequest(
                teacher_id="test_teacher",
                domain_id="kr-middle-high1-v1",
                text="x-2=0",
                direction={"frame": "standard"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay",
                idempotency_key="test-key-provider-fail",
            )
            # When
            result = pipeline.generate(request)

            # Then: failure is not fallen back
            self.assertEqual(result.state, "failed")
            self.assertEqual(result.failure_code, "provider_failure")
            self.assertFalse(result.provenance.get("narration_fallback", False))

    def test_narrate_budget_failure_does_not_fall_back(self):
        # Given: BudgetError raised during narrate
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)

            class MockProvider:
                def invoke(self, spec):
                    payload = (
                        json.loads(spec.payload["input"][1]["content"][0]["text"])
                        if isinstance(spec.payload["input"][1]["content"][0]["text"], str)
                        else spec.payload["input"][1]["content"][0]["text"]
                    )
                    if spec.stage == "extract":
                        source = payload["source"]
                        output = {
                            "problem_type": "linear_equation",
                            "goal": "Solve equation",
                            "unknowns": [],
                            "multiple_problems": False,
                            "audience": "m1s1",
                            "facts": [
                                {
                                    "id": "expression",
                                    "key": "expression",
                                    "value": "x-2",
                                    "origin": "explicit_text",
                                    "evidence": "x-2",
                                    "source": {**source, "text_span": [0, 3]},
                                },
                                {
                                    "id": "relation",
                                    "key": "relation",
                                    "value": "=",
                                    "origin": "explicit_text",
                                    "evidence": "=",
                                    "source": {**source, "text_span": [3, 4]},
                                },
                            ],
                        }
                    elif spec.stage == "explore":
                        output = {
                            "paths": [
                                {
                                    "id": "p1",
                                    "name": "Equation",
                                    "moves": ["equation"],
                                    "steps": [
                                        {
                                            "id": "s1",
                                            "move": "equation",
                                            "claim": "Isolate the variable",
                                            "math": "x=2",
                                            "depends_on": [],
                                            "standard": "[9수02-04]",
                                            "checks": [
                                                {
                                                    "kind": "equation",
                                                    "parameters": {},
                                                    "source_fact_ids": ["expression", "relation"],
                                                }
                                            ],
                                        }
                                    ],
                                    "final_answer": "[2]",
                                }
                            ],
                        }
                    elif spec.stage == "narrate":
                        raise BudgetError("budget_exhausted")
                    else:
                        raise ValueError(f"Unknown stage: {spec.stage}")
                    return ProviderResult(output=output)

            provider = MockProvider()
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            request = GenerationRequest(
                teacher_id="test_teacher",
                domain_id="kr-middle-high1-v1",
                text="x-2=0",
                direction={"frame": "standard"},
                teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                mode="replay",
                idempotency_key="test-key-budget-fail",
            )
            # When
            result = pipeline.generate(request)

            # Then: failure is not fallen back
            self.assertEqual(result.state, "budget_blocked")
            self.assertEqual(result.failure_code, "budget_blocked")
            self.assertFalse(result.provenance.get("narration_fallback", False))


if __name__ == "__main__":
    unittest.main()
