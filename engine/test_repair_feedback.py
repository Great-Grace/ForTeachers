import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import (
    NARRATE_SCHEMA,
    ContractError,
    GenerationRequest,
    GenerationResult,
    ProviderResult,
)
from pipeline import HarnessPipeline, PipelineStop
from stage_records import validate_event


class Recorder:
    def __init__(self, outputs):
        self.outputs, self.specs = list(outputs), []

    def invoke(self, spec):
        self.specs.append(spec)
        return ProviderResult(output=self.outputs.pop(0))


class Events:
    def __init__(self):
        self.events = []

    def add_event(self, run_id, event):
        validate_event(event)  # same closed vocabulary RunStore enforces
        self.events.append(event)


OUTPUT = {"steps": [{"source_step_id": "s1", "explanation": "설명"}]}


def check_once(details):
    calls = []

    def check(output):
        calls.append(output)
        if len(calls) == 1:
            error = ContractError("rejected")
            error.details = details
            raise error
        return output
    return check


class RepairFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.root = root = Path(tempfile.mkdtemp())
        self.provider = Recorder([OUTPUT, OUTPUT])
        self.pipeline = HarnessPipeline(root / "inputs", self.provider, output_dir=root / "out")
        self.addCleanup(self.pipeline.store.close)
        self.pipeline.store = Events()
        self.request = GenerationRequest(teacher_id="t", domain_id="kr-middle-high1-v1", text="x=2",
                                         idempotency_key="k")
        self.runtime = {"calls": 0, "repair_used": False, "provider_results": [],
                        "result": GenerationResult("run", "failed", "t", 1)}

    def call(self, check):
        return self.pipeline._quality_call(self.request, "run", "narrate", {"problem_text": "x=2"},
                                           NARRATE_SCHEMA, self.runtime, check)

    def test_repair_call_receives_rejection_reasons(self):
        self.assertEqual(self.call(check_once(["s1: forbidden symbols ['=']"])), OUTPUT)
        first, repair = (json.loads(s.payload["input"][1]["content"][0]["text"]) for s in self.provider.specs)
        self.assertNotIn("repair_feedback", first)
        self.assertEqual(repair["repair_feedback"], {"error": "rejected", "details": ["s1: forbidden symbols ['=']"]})
        self.assertIn("repair_feedback lists", self.provider.specs[1].payload["input"][0]["content"][0]["text"])

    def test_rejected_output_is_kept_as_file_and_hash_event(self):
        self.call(check_once(["why"]))
        rejected = [e for e in self.pipeline.store.events if e["event"] == "rejected_output"]
        self.assertEqual([(e["attempt"], e["code"]) for e in rejected], [(1, "narration_invalid")])
        body = json.loads((self.root / "out" / "rejected" / "run" / "narrate-1.json").read_text())
        self.assertEqual((body["output"], body["feedback"]["details"]), (OUTPUT, ["why"]))

    def test_a_rejected_explore_file_keeps_the_independent_answer_the_model_never_sees(self):
        self.runtime["independent_answer"] = "(5/2, 9/2)"
        self.pipeline._quality_call(self.request, "run", "explore", {"problem_text": "x=2"}, NARRATE_SCHEMA,
                                    self.runtime, check_once(["p1 independent_answer: disagrees"]))
        body = json.loads((self.root / "out" / "rejected" / "run" / "explore-1.json").read_text())
        self.assertEqual(body["independent_answer"], "(5/2, 9/2)")
        repair = json.loads(self.provider.specs[1].payload["input"][1]["content"][0]["text"])
        self.assertNotIn("5/2", json.dumps(repair))

    def test_undecodable_provider_text_is_repaired_and_kept_for_diagnosis(self):
        self.pipeline.provider = Recorder([])
        attempts = []
        self.pipeline.provider.invoke = lambda spec: attempts.append(spec.request_key) or ProviderResult(
            None, status="failed", error_code="invalid_output", raw_text="ValueError: bad\n{not json")
        with self.assertRaises(PipelineStop):
            self.call(lambda output: output)
        self.assertEqual([key.rsplit(":", 1)[1] for key in attempts], ["initial", "repair"])
        body = json.loads((self.root / "out" / "rejected" / "run" / "narrate-1.json").read_text())
        self.assertEqual(body["raw_text"], "ValueError: bad\n{not json")
        self.assertTrue(body["feedback"]["error"].startswith("invalid_output"))
        rejected = [e for e in self.pipeline.store.events if e["event"] == "rejected_output"]
        self.assertNotIn("raw_text", rejected[0])

    def test_a_crash_inside_the_checks_is_a_rejection_not_a_lost_problem(self):
        # Given: a check whose own code crashes on the first answer (a NameError in the figure check, 2026-12-08)
        calls = []

        def crashing(output):
            calls.append(output)
            if len(calls) == 1:
                raise NameError("name 'f' is not defined")
            return output
        # When/Then: the stage is asked again with the crash as the reason, and the second answer passes
        with self.assertLogs("stage_execution", "ERROR"):
            self.assertEqual(self.call(crashing), OUTPUT)
        repair = json.loads(self.provider.specs[1].payload["input"][1]["content"][0]["text"])
        self.assertEqual(repair["repair_feedback"]["details"], ["NameError: name 'f' is not defined"])

    def test_a_check_that_always_crashes_stops_the_stage_with_its_failure_code(self):
        def crashing(output):
            raise AttributeError("'Tuple' object has no attribute 'as_base_exp'")
        with self.assertLogs("stage_execution", "ERROR"), self.assertRaises(PipelineStop) as stopped:
            self.call(crashing)
        self.assertEqual(stopped.exception.code, "narration_invalid")

    def test_second_rejection_stops(self):
        def always(output):
            raise ContractError("still wrong")
        with self.assertRaises(PipelineStop):
            self.call(always)
        self.assertEqual(sum(e["event"] == "rejected_output" for e in self.pipeline.store.events), 2)


if __name__ == "__main__":
    unittest.main()
