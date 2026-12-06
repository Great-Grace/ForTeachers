"""One rule for an answer that ran out of room: whatever the stage, it is asked once more on its repair route, no
harder than the first time, with the cut-off call settled in the ledger first. A scripted provider and the real
BudgetLedger; outputs are placeholders (schema validation is not what is under test)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import ContractError, GenerationRequest, GenerationResult, ProviderResult
from ledger import BudgetLedger
from pipeline import HarnessPipeline, PipelineStop
from routing import ModelRouter

USAGE = {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150}
STAGES = ("extract", "explore", "crosscheck", "narrate", "illustrate", "transcribe", "classify", "revise")


def cut():
    return ProviderResult(None, status="incomplete", error_code="output_limit", usage=dict(USAGE))


def done():
    return ProviderResult({"ok": True}, usage=dict(USAGE))


class Scripted:
    def __init__(self, answers):
        self.answers, self.specs = list(answers), []

    def count_input_tokens(self, spec):
        return 100

    def invoke(self, spec):
        self.specs.append(spec)
        return self.answers.pop(0)


def feedback_of(spec):
    return json.loads(spec.payload["input"][1]["content"][0]["text"])["repair_feedback"]


class CutOffRule(unittest.TestCase):
    def call(self, stage, answers, *, profile="claude", check=lambda output: output, **keywords):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ledger = BudgetLedger(root / "budget.sqlite3")
            provider = Scripted(answers)
            pipeline = HarnessPipeline(root / "inputs", provider, router=ModelRouter(profile), ledger=ledger,
                                       output_dir=root / "out")
            self.addCleanup(pipeline.store.close)
            pipeline.store.get_policy("owner")
            pipeline.store.begin_run("run", "owner", 1, "hash", "key")
            request = GenerationRequest("owner", "kr-middle-high1-v1", text="source", idempotency_key="key", mode="live")
            runtime = {"calls": 0, "repair_used": False, "provider_results": [],
                       "result": GenerationResult("run", "failed", "owner", 1)}
            stop = None
            with mock.patch.object(HarnessPipeline, "_validate_output"):
                try:
                    pipeline._quality_call(request, "run", stage, {"problem_text": "source"}, {"type": "object"},
                                           runtime, check, **keywords)
                except PipelineStop as error:
                    stop = error
            return provider.specs, ledger.summary("run"), runtime, stop

    def test_every_stage_is_asked_once_more_and_both_calls_are_charged(self):
        for stage in STAGES:
            with self.subTest(stage=stage):
                specs, summary, runtime, stop = self.call(stage, [cut(), done()])
                self.assertIsNone(stop)
                self.assertEqual([spec.request_key.rsplit(":", 1)[1] for spec in specs], ["initial", "repair"])
                self.assertTrue(feedback_of(specs[1])["error"].startswith("output_limit: "))
                self.assertIn("previous output was rejected", specs[1].payload["input"][0]["content"][0]["text"])
                self.assertNotIn("previous output was rejected", specs[0].payload["input"][0]["content"][0]["text"])
                self.assertEqual([call["status"] for call in summary["calls"]], ["settled", "settled"])
                self.assertFalse(summary["usage_unknown"])
                self.assertEqual([(record["status"], record["failure_code"]) for record in runtime["result"].stage_records],
                                 [("failed", "provider_failure"), ("completed", None)])
                self.assertTrue(runtime["repair_used"])

    def test_a_second_cut_off_ends_the_stage_as_a_length_failure(self):
        for stage in STAGES:
            with self.subTest(stage=stage):
                specs, summary, _, stop = self.call(stage, [cut(), cut()])
                self.assertEqual(len(specs), 2)
                self.assertEqual((stop.state, stop.code), ("failed", "provider_failure"))
                self.assertTrue(stop.reason.startswith("output_limit"))  # server.reasons reads this prefix
                self.assertEqual([call["status"] for call in summary["calls"]], ["settled", "settled"])

    def test_a_stage_with_more_tries_is_still_asked_only_once_for_running_out_of_room(self):
        # narrate has three or four tries for rejected sentences
        specs, _, _, stop = self.call("narrate", [cut(), cut(), done()], attempts=4)
        self.assertEqual((len(specs), stop.code), (2, "provider_failure"))

        answers = iter([ContractError("register"), None])

        def check(output):
            problem = next(answers)
            if problem is not None:
                raise problem
            return output

        # cut off, asked again, rejected for its sentences, repaired: the other tries are still there
        specs, _, _, stop = self.call("narrate", [cut(), done(), done()], attempts=4, check=check)
        self.assertIsNone(stop)
        self.assertEqual([spec.request_key.rsplit(":", 1)[1] for spec in specs], ["initial", "repair", "repair2"])
        self.assertEqual(feedback_of(specs[2])["error"], "register")

    def test_a_single_try_stage_gets_no_retry(self):
        # the catalog explore: the open path that follows is its second try
        specs, _, _, stop = self.call("explore", [cut()], attempts=1)
        self.assertEqual((len(specs), stop.state, stop.code), (1, "failed", "provider_failure"))

    def test_the_retry_is_never_harder_than_the_first_call_on_the_same_model(self):
        expected = {
            # same model on the repair route: the first call's effort
            "illustrate": [("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-5", "medium")],
            "transcribe": [("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-5", "medium")],
            "explore": [("claude-sonnet-5-5", "high"), ("claude-sonnet-5-5", "high")],
            # another model on the repair route: its own effort
            "extract": [("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "medium")],
            "narrate": [("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "medium")],
            "classify": [("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "low")],
            "revise": [("claude-haiku-5-5", "low"), ("claude-sonnet-5-5", "low")],
            # the claude independent answer's repair route is another model too
            "crosscheck": [("claude-haiku-5-5", "high"), ("claude-sonnet-5-5", "xhigh")],
        }
        for stage, routes in expected.items():
            with self.subTest(stage=stage):
                specs, _, _, _ = self.call(stage, [cut(), done()])
                self.assertEqual([(spec.route.model, spec.route.reasoning_effort) for spec in specs], routes)
        # The rule is the route's, not the stage's: where a profile answers the independent question again on the
        # same model (gpt-6.1-sol medium, then high), that retry too is no harder than the first call.
        for profile in ("standard", "economy"):
            for stage in ("explore", "illustrate", "crosscheck"):
                with self.subTest(stage=stage, profile=profile):
                    specs, _, _, _ = self.call(stage, [cut(), done()], profile=profile)
                    self.assertEqual([(spec.route.model, spec.route.reasoning_effort) for spec in specs],
                                     [("gpt-6.1-sol", "medium"), ("gpt-6.1-sol", "medium")])

    def test_a_rejected_answer_still_gets_the_harder_repair_route(self):
        def reject_once(output, seen=[]):  # noqa: B006 - a one-shot counter for this test
            seen.append(output)
            if len(seen) == 1:
                raise ContractError("untied addition")
            return output

        specs, _, _, stop = self.call("illustrate", [done(), done()], check=reject_once)
        self.assertIsNone(stop)
        self.assertEqual([spec.route.reasoning_effort for spec in specs], ["medium", "xhigh"])

    def test_the_wording_per_stage(self):
        told = {stage: feedback_of(self.call(stage, [cut(), done()])[0][1])["error"] for stage in STAGES}
        # the three stages that retried before keep their sentences, so their recorded repairs replay unchanged
        self.assertEqual(told["crosscheck"], "output_limit: the answer ran out of room before it finished; work more "
                                             "briefly and return the final answer")
        self.assertEqual(told["explore"], "output_limit: the output ran out of room before it finished; reason more "
                                          "briefly, use fewer steps and shorter claims, and return the complete output")
        self.assertEqual(told["extract"], "output_limit: the output ran out of room before it finished; list the "
                                          "facts without deliberating at length and return the complete output")
        others = {told[stage] for stage in ("narrate", "illustrate", "transcribe", "classify", "revise")}
        self.assertEqual(len(others), 1)
        self.assertIn("more briefly", others.pop())

    def test_other_incomplete_answers_end_the_stage_at_once(self):
        answer = ProviderResult(None, status="incomplete", error_code="content_filter", usage=dict(USAGE))
        specs, _, _, stop = self.call("narrate", [answer], attempts=4)
        self.assertEqual((len(specs), stop.reason), (1, "Provider did not complete"))


if __name__ == "__main__":
    unittest.main()
