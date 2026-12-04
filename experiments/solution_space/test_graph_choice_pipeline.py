"""F3 graph choices through the real pipeline: the answer is the choice whose confirmed shape equals the
computed shape of the solved function, never the model's visual judgment."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import GenerationRequest
from graph_choices import read_graph_choice, resolve_graph_choice
from pipeline import HarnessPipeline
from stage_replay import StageReplayProvider

TEXT = "함수 f(x)=x^2의 0<=x<=1에서의 그래프의 개형으로 알맞은 것은?"
SOURCE = {"crop": [0, 0, 1, 1], "document_hash": hashlib.sha256(TEXT.encode()).hexdigest(), "image_ref": None, "page": 1, "text_span": None}
SQUARE = {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]}
ROOT = {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["down"]}
FALLING = {"start": "positive", "end_vs_start": "lower", "monotonic": "decreasing", "concavity": ["line"]}


def outputs(answer="x^2"):
    return {
        "extract": [{"audience": "h1s1", "goal": "그래프의 개형을 고른다.", "multiple_problems": False,
                     "problem_type": "open", "unknowns": [],
                     "facts": [{"evidence": "f(x)=x^2", "id": "f1", "key": "function", "origin": "explicit_text",
                                "source": SOURCE, "value": "f(x)=x^2"}]}],
        "crosscheck": [{"final_answer": answer}],
        "explore": [{"paths": [{"final_answer": answer, "id": "p1", "moves": ["check"], "name": "식 읽기",
                                "steps": [{"checks": [{"kind": "reasoning", "parameters": {}, "source_fact_ids": ["f1"]}],
                                           "claim": "주어진 함수는 x^2이다.", "depends_on": [], "id": "s1", "key": True,
                                           "math": "", "move": "check", "standard": "PRIOR"}]}]}],
        "narrate": [{"title": "그래프 개형 고르기", "concept": "함수의 증감과 볼록을 계산해 개형을 고른다.",
                     "mistakes": [], "check": "",
                     # The interval in the wording plans deep solving, and a deep explanation requires teacher points
                     "teacher_points": "개형을 고를 때는 함숫값이 커지는 방향과 휘는 방향을 함께 확인하게 지도한다.",
                     "steps": [{"source_step_id": "s1", "heading": "함수를 확인한다",
                                "explanation": "주어진 함수 $f(x)=x^2$의 그래프를 생각한다. 개형을 고르기 위해 함숫값이 커지는 방향과 휘는 방향을 계산으로 정한다."}]}],
    }


def spec(*shapes):
    return {"var": "x", "from": "0", "to": "1",
            "choices": [{"label": label, **shape} for label, shape in zip("①②③④⑤", shapes)]}


def generate(direction, answer="x^2", replies=None):
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(replies or outputs(answer))
        seen = []
        invoke = provider.invoke
        provider.invoke = lambda call: (seen.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out")
        try:
            result = pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=TEXT, direction=direction, mode="replay",
                teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="graph"))
        finally:
            pipeline.store.close()
        return result, seen


class GraphChoicePipelineTests(unittest.TestCase):
    def test_the_choice_with_the_computed_shape_is_the_answer(self):
        result, calls = generate({"graph_choice": spec(ROOT, SQUARE, FALLING)})
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual((result.provenance["graph_choice"]["label"], result.provenance["graph_choice"]["index"]), ("②", 1))
        # Both solvers are told to answer with the function, not a choice
        for stage in ("explore", "crosscheck"):
            payload = next(c for c in calls if c.stage == stage).payload["input"][1]["content"][0]["text"]
            self.assertIn("graph_choice_task", json.loads(payload))

    def test_no_single_matching_choice_releases_nothing(self):
        for shapes in ((ROOT, FALLING), (SQUARE, SQUARE)):
            result, _ = generate({"graph_choice": spec(*shapes)})
            self.assertEqual((result.state, result.failure_code), ("needs_review", "unsupported_verification"))
            self.assertNotIn("graph_choice", result.provenance)

    def test_a_half_read_choice_list_is_rejected_before_any_model_call(self):
        broken = spec(SQUARE, ROOT)
        broken["choices"][1]["monotonic"] = "rising"
        result, calls = generate({"graph_choice": broken})
        self.assertEqual((result.state, result.failure_code), ("needs_clarification", "source_invalid"))
        self.assertNotIn("explore", [c.stage for c in calls])

    def test_a_fault_after_the_facts_are_read_is_not_reported_as_a_reading_failure(self):
        # QA 2026-11-24: the text rendered fine yet the teacher was told it could not be read
        from unittest import mock
        with mock.patch("pipeline.resolve_audience", side_effect=KeyError("audience")):
            result, _ = generate({})
        self.assertEqual((result.state, result.failure_code), ("failed", "provider_failure"))

    def test_a_misprint_read_as_meant_is_released_for_the_teacher_to_confirm(self):
        # User decision 2026-11-25: a condition read as meant (origin derived) no longer withholds a checked solution
        replies = outputs()
        replies["extract"][0]["facts"].append({"evidence": "0<=x<=1", "id": "f2", "key": "misprint", "origin": "derived",
                                               "source": SOURCE, "value": "0<=x<=1"})
        result, _ = generate({"graph_choice": spec(ROOT, SQUARE, FALLING)}, replies=replies)
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertIn("derived_source_conditions", result.human_review_pending)

    def test_without_a_graph_choice_nothing_changes(self):
        result, calls = generate({})
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertNotIn("graph_choice", result.provenance)
        payload = next(c for c in calls if c.stage == "explore").payload["input"][1]["content"][0]["text"]
        self.assertNotIn("graph_choice_task", json.loads(payload))


class GraphChoiceSpecTests(unittest.TestCase):
    def test_spec_reading_and_resolution(self):
        read = read_graph_choice(spec(SQUARE, FALLING))
        self.assertEqual(resolve_graph_choice(read, "x^2")["label"], "①")
        self.assertEqual(resolve_graph_choice(read, "1-x")["label"], "②")
        self.assertIsNone(resolve_graph_choice(read, "sqrt(x)"))       # matches no choice
        self.assertIsNone(resolve_graph_choice(read, "__import__('os')"))  # not analysable
        for bad in ({}, {**spec(SQUARE, FALLING), "choices": [{"label": "①", **SQUARE}]},
                    {**spec(SQUARE, FALLING), "to": ""}):
            with self.assertRaises(ValueError):
                read_graph_choice(bad)


if __name__ == "__main__":
    unittest.main()
