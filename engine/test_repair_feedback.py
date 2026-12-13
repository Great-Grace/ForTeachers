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

    def test_repair_call_carries_the_answer_being_repaired(self):
        # A repair often goes to another worker; without the rejected answer it could only start over (2026-12-13).
        self.call(check_once(["s1: forbidden symbols ['=']"]))
        first, repair = (json.loads(s.payload["input"][1]["content"][0]["text"]) for s in self.provider.specs)
        self.assertNotIn("previous_output", first)
        self.assertEqual(repair["previous_output"], OUTPUT)

    def test_the_repaired_answer_is_in_the_shape_the_schema_asks_for(self):
        # Flexible values go back as the JSON strings the worker has to write, not as the decoded values
        from contracts import FACTS_SCHEMA
        source = {"document_hash": "d", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}
        facts = {"problem_type": "open", "goal": "g", "unknowns": [], "multiple_problems": False, "audience": "h1s1",
                 "facts": [{"id": "f1", "key": "given", "value": {"a": 1}, "origin": "explicit_text",
                            "evidence": "a=1", "source": source}]}
        self.provider.outputs = [facts, facts]
        self.pipeline._quality_call(self.request, "run", "extract", {"problem_text": "a=1"}, FACTS_SCHEMA,
                                    self.runtime, check_once(["f1: not quoted"]))
        repair = json.loads(self.provider.specs[1].payload["input"][1]["content"][0]["text"])
        self.assertEqual(repair["previous_output"]["facts"][0]["value"], '{"a":1}')

    def test_a_third_try_carries_only_the_newest_rejected_answer(self):
        second = {"steps": [{"source_step_id": "s1", "explanation": "둘째"}]}
        self.provider.outputs = [OUTPUT, second, OUTPUT]

        def twice(output, calls=[]):  # noqa: B006 - a counter for this test
            calls.append(output)
            if len(calls) < 3:
                raise ContractError("rejected")
            return output
        self.pipeline._quality_call(self.request, "run", "narrate", {"problem_text": "x=2"}, NARRATE_SCHEMA,
                                    self.runtime, twice, attempts=3)
        third = json.loads(self.provider.specs[2].payload["input"][1]["content"][0]["text"])
        self.assertEqual(third["previous_output"], second)

    def test_an_answer_that_never_arrived_leaves_nothing_to_carry(self):
        outputs = [ProviderResult(None, status="failed", error_code="output_limit"), ProviderResult(output=OUTPUT)]
        self.provider.invoke = lambda spec: self.provider.specs.append(spec) or outputs.pop(0)
        self.call(lambda output: output)
        repair = json.loads(self.provider.specs[1].payload["input"][1]["content"][0]["text"])
        self.assertIn("repair_feedback", repair)
        self.assertNotIn("previous_output", repair)

    def test_a_billed_repair_goes_without_the_answer_when_it_would_pass_the_input_cap(self):
        # Given: a live run whose repair input, with the rejected answer in it, counts past the stage's cap
        class Ledger:
            def reserve(self, run_id, spec, tokens):
                return spec.request_key

            def retain_unknown(self, key):
                pass

            def reservation(self, key):
                return {"reservation_key": key, "status": "retained", "reserved_micro_usd": 0, "cost_micro_usd": 0,
                        "pricing_exact": False, "cost_basis": "unknown"}
        self.pipeline.ledger = Ledger()
        self.request.mode = "live"
        cap = self.pipeline.router.resolve("narrate", repair=True).max_input_tokens
        self.provider.count_input_tokens = lambda spec: cap + 1 if "previous_output" in spec.payload["input"][1][
            "content"][0]["text"] else 10
        # When
        self.assertEqual(self.call(check_once(["why"])), OUTPUT)
        # Then: the repair was asked, with the feedback and without the answer
        repair = json.loads(self.provider.specs[1].payload["input"][1]["content"][0]["text"])
        self.assertIn("repair_feedback", repair)
        self.assertNotIn("previous_output", repair)

    def test_the_provider_is_told_what_the_checks_made_of_each_answer(self):
        # An agent's worker hears whether its answer was accepted (agent_provider.AgentProvider.judged)
        told = []
        self.provider.judged = lambda response, verdict, reason="": told.append((response.output, verdict, reason))
        self.call(check_once(["s1: forbidden symbols ['=']", "s2: too long"]))
        self.assertEqual(told, [(OUTPUT, "rejected", "rejected: s1: forbidden symbols ['=']"), (OUTPUT, "accepted", "")])

    def test_a_provider_that_cannot_be_told_changes_nothing(self):
        def broken(response, verdict, reason=""):
            raise RuntimeError("no one listens")
        self.provider.judged = broken
        with self.assertLogs("stage_execution", "ERROR"):
            self.assertEqual(self.call(check_once(["why"])), OUTPUT)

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
