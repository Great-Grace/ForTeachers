"""A generation job tries its transient failures once more by itself, through real HTTP: which kinds are tried
again, what the teacher sees meanwhile, and what a stop or the month's limit during the second pass leaves."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from contracts import ProviderResult

from server.config import Config
from server.harness import LiveHarness
from server.jobs import ESCALATED, FATAL, RETRIED, retrying_message
from server.models import APIError
from server.reasons import CAUSES, FAILURES, NOT_RETRIED, cause_message, failure_error
from server.testing import RunningServer, draft, event, terminal

# Codes that keep every later problem from being made (jobs.BUDGET_STOPS): the API key's monthly cap and the
# agent subscription's limit.
STOPS = ("budget_blocked", "agent_quota")


class Scripted:
    """Each problem's text names what its calls do, in order: failure codes separated by commas, then success
    (any other word only tells problems apart). A second-pass call (its key ends in :retry) waits for `gate` when the test holds one."""

    def __init__(self, gate: threading.Event | None = None):
        self.lock = threading.Lock()
        self.calls: dict[str, list[str]] = {}
        self.escalated: dict[str, bool] = {}
        self.gate = gate
        self.waiting = threading.Event()
        self.at_gate = 0
        self.arrived = threading.Condition()

    def wait_at_gate(self, count: int, timeout: float = 10) -> bool:
        """True once `count` second-pass calls are waiting at the gate (a loaded machine starts workers late)."""
        with self.arrived:
            return self.arrived.wait_for(lambda: self.at_gate >= count, timeout)

    def get_policy(self, user) -> dict[str, object]:
        return {"teacher_id": user.id, "version": 1}

    def generate(self, user, request):
        text = request.problem.text
        with self.lock:
            made = self.calls.setdefault(text, [])
            made.append(request.key)
            if getattr(request, "escalate", False):
                self.escalated[text] = True
            attempt = len(made)
        if request.key.endswith(":retry") and self.gate is not None:
            with self.arrived:
                self.at_gate += 1
                self.arrived.notify_all()
            self.waiting.set()
            if not self.gate.wait(10):
                raise APIError(504, "test_timeout", "Test provider was not released.")
        script = [code for code in text.split(",") if code in FAILURES]
        if attempt <= len(script):
            raise failure_error(script[attempt - 1])
        return draft()


class JobRetryTests(unittest.TestCase):
    def serve(self, generator, **options):
        running = RunningServer(generator, prepare=False, **options)
        self.addCleanup(running.close)
        if getattr(generator, "gate", None) is not None:
            self.addCleanup(generator.gate.set)
        return running.browser

    def start(self, browser, texts):
        body = "\n".join(f"{number}. {text}" for number, text in enumerate(texts, 1)).encode()
        worksheet = browser.source(browser.worksheet(), body)
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        self.assertEqual([p["text"] for p in worksheet["problems"]], list(texts))
        response = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                   {"revision": worksheet["revision"], "problemIds": [p["id"] for p in worksheet["problems"]]})
        self.assertEqual(response.status, 202, response.data)
        stream = browser.events(response.data["jobId"])
        self.addCleanup(stream.close)
        return worksheet, response.data["jobId"], stream

    def solved(self, browser, worksheet):
        saved = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        return [p["solution"] is not None for p in saved["problems"]]

    def test_a_transient_failure_is_tried_once_more_and_the_card_says_so(self):
        # Given: the second problem's first answer is dropped; its second try waits until the test has looked
        generator = Scripted(gate=threading.Event())
        browser = self.serve(generator)
        worksheet, identifier, stream = self.start(browser, ["first", "provider_failure", "third"])
        failed_id = worksheet["problems"][1]["id"]
        # When: the first pass is over and the second is under way
        self.assertTrue(generator.waiting.wait(10))
        update = event(stream)
        while update["message"] != "1문항을 한 번 더 시도하고 있어요.":
            self.assertEqual(update["state"] in ("queued", "running"), True, update)
            update = event(stream)
        # Then: the problem is being made again, not missed; the count shows one problem still to come
        self.assertEqual((update["state"], update["completed"], update["total"], update["missed"]), ("running", 2, 3, []))
        self.assertEqual(self.solved(browser, worksheet), [True, False, True])
        # When: the second try answers
        generator.gate.set()
        final = terminal(stream)[-1]
        # Then: nothing is missed, the job is complete, and the draft is saved like the others
        self.assertEqual((final["state"], final["completed"], final["missed"], final["message"]), ("completed", 3, [], ""))
        self.assertEqual(self.solved(browser, worksheet), [True, True, True])
        # And: the second try is a run of its own for the engine (a new key), made exactly once
        self.assertEqual(generator.calls["provider_failure"],
                         [f"{identifier}:{failed_id}", f"{identifier}:{failed_id}:retry"])
        self.assertEqual({text: len(keys) for text, keys in generator.calls.items()},
                         {"first": 1, "provider_failure": 2, "third": 1})

    def test_every_retried_kind_is_tried_again_and_no_other(self):
        self.assertEqual(RETRIED, {"transient", "limit", "narration"})
        codes = [code for code in FAILURES if code not in FATAL]  # those end the whole job (below)
        generator = Scripted()
        browser = self.serve(generator)
        worksheet, _identifier, stream = self.start(browser, codes)
        final = terminal(stream)[-1]
        tried_again = {code for code, keys in generator.calls.items() if len(keys) == 2}
        self.assertEqual(tried_again, {code for code in codes
                                       if FAILURES[code].cause in RETRIED and code not in NOT_RETRIED
                                       or code in ESCALATED})
        self.assertEqual(tried_again, {"provider_failure", "generation_timeout", "generation_busy",
                                       "output_limit", "narration_failed",
                                       "no_verified_path", "unverified_solution", "source_unread"})
        # only the unverified and misread ones are tried again on the stronger route
        self.assertEqual({code for code in tried_again if generator.escalated.get(code)}, set(ESCALATED))
        self.assertTrue(all(len(keys) <= 2 for keys in generator.calls.values()))
        # the retried ones were made on the second try; the others keep their reason
        self.assertEqual(self.solved(browser, worksheet), [code in tried_again for code in codes])
        self.assertEqual(final["state"], "failed")
        self.assertEqual([item["cause"] for item in final["missed"]],
                         [FAILURES[code].cause for code in codes if code not in tried_again])
        self.assertEqual(final["completed"], final["total"])
        self.assertTrue(final["message"].startswith(f"{len(codes) - len(tried_again)}문항은 만들지 못했어요."))

    def test_a_too_long_input_is_not_tried_again_because_the_same_text_would_fail_the_same_way(self):
        # Given: a problem whose text is over the model's input limit, though a second call would answer
        generator = Scripted()
        browser = self.serve(generator)
        worksheet, _identifier, stream = self.start(browser, ["input_limit", "ok"])
        final = terminal(stream)[-1]
        # Then: one call only — no retry buys nothing — and the reason is still the teacher's next step
        self.assertEqual([len(keys) for keys in generator.calls.values()], [1, 1])
        self.assertFalse(any(key.endswith(":retry") for keys in generator.calls.values() for key in keys))
        self.assertEqual(final["missed"], [{"problemId": worksheet["problems"][0]["id"], "reason": "failed",
                                            "cause": "limit", "message": FAILURES["input_limit"].message}])
        self.assertEqual((final["state"], final["completed"]), ("failed", 2))
        self.assertTrue(final["message"].startswith("1문항은 만들지 못했어요. 1번은 모델이 한 번에 처리할 수 있는 길이를 넘었어요."))
        self.assertEqual(self.solved(browser, worksheet), [False, True])

    def test_a_problem_that_fails_again_keeps_its_latest_reason_and_is_not_tried_a_third_time(self):
        generator = Scripted()
        browser = self.serve(generator)
        worksheet, _identifier, stream = self.start(browser, ["provider_failure,output_limit,ok", "ok",
                                                              "generation_timeout,no_verified_path"])
        final = terminal(stream)[-1]
        first, _, third = (p["id"] for p in worksheet["problems"])
        self.assertEqual((final["state"], final["completed"], final["total"]), ("failed", 3, 3))
        self.assertEqual(final["missed"], [
            {"problemId": first, "reason": "failed", "cause": "limit", "message": FAILURES["output_limit"].message},
            {"problemId": third, "reason": "unverified", "cause": "unverified", "message": cause_message("unverified")}])
        self.assertEqual([len(keys) for keys in generator.calls.values()], [2, 1, 2])
        self.assertEqual(final["message"], "2문항은 만들지 못했어요. 1번은 모델이 한 번에 처리할 수 있는 길이를 넘었어요. "
                                           "3번은 검산을 통과한 풀이를 만들지 못했어요. 문항을 열면 무엇을 하면 되는지 보여요.")
        self.assertEqual(self.solved(browser, worksheet), [False, True, False])

    def test_a_stop_between_the_passes_leaves_the_first_reasons(self):
        # Given: the first problem fails at once; the second is still at the provider when the teacher stops the job
        release = threading.Event()
        self.addCleanup(release.set)
        calls: list[str] = []

        class FailsOneBlocksAnother:
            def generate(self, user, request):
                calls.append(request.key)
                if request.problem.text == "late":
                    raise failure_error("generation_timeout")
                if not release.wait(10):
                    raise APIError(504, "test_timeout", "Test provider was not released.")
                return draft()

        browser = self.serve(FailsOneBlocksAnother())
        worksheet, identifier, stream = self.start(browser, ["late", "ok"])
        update = event(stream)
        while not update["missed"]:
            update = event(stream)
        self.assertEqual(browser.request("POST", f"/api/jobs/{identifier}/cancel").status, 200)
        # When: the problem under way finishes
        release.set()
        final = terminal(stream)[-1]
        # Then: no second pass started; the failure keeps its reason and the stop is said first
        self.assertEqual(len(calls), 2)
        self.assertFalse(any(key.endswith(":retry") for key in calls))
        self.assertEqual(final["missed"], [{"problemId": worksheet["problems"][0]["id"], "reason": "failed",
                                            "cause": "transient", "message": FAILURES["generation_timeout"].message}])
        self.assertEqual((final["state"], final["completed"]), ("failed", 2))
        self.assertTrue(final["message"].startswith("작업을 중단했어요. 지금까지 만든 해설은 그대로 남아요. 1문항은 만들지 못했어요."))
        self.assertEqual(self.solved(browser, worksheet), [False, True])

    def test_a_stop_during_the_second_pass_keeps_what_it_made_and_gives_the_rest_their_reason_back(self):
        # Given: six problems fail once; the second pass has as many under way as there are workers
        under_way = 4  # Config.problem_workers
        generator = Scripted(gate=threading.Event())
        browser = self.serve(generator)
        texts = [f"provider_failure,{n}" for n in range(6)]
        worksheet, identifier, stream = self.start(browser, texts)
        self.assertTrue(generator.wait_at_gate(under_way, 10))
        update = event(stream)
        while update["message"] != "6문항을 한 번 더 시도하고 있어요.":
            update = event(stream)
        self.assertEqual((update["completed"], update["missed"]), (0, []))
        # When: the teacher stops the job, then the tries under way answer
        stopped = browser.request("POST", f"/api/jobs/{identifier}/cancel")
        self.assertEqual((stopped.status, stopped.data["message"]),
                         (200, "작업을 중단하고 있어요. 지금까지 만든 내용은 그대로 남아요."))
        generator.gate.set()
        final = terminal(stream)[-1]
        # Then: the tries under way were finished and saved; the ones not started are missed for their first reason
        solved = self.solved(browser, worksheet)
        under_way = 4  # Config.problem_workers
        self.assertEqual(sum(solved), under_way)
        self.assertEqual(final["state"], "failed")
        self.assertEqual([item["problemId"] for item in final["missed"]],
                         [p["id"] for p, made in zip(worksheet["problems"], solved) if not made])
        self.assertEqual({(item["cause"], item["message"]) for item in final["missed"]},
                         {("transient", cause_message("transient"))})
        # the finished card's count of drafts made is completed minus missed
        self.assertEqual(final["completed"] - len(final["missed"]), under_way)
        self.assertTrue(final["message"].startswith("작업을 중단했어요. 지금까지 만든 해설은 그대로 남아요. 2문항은 만들지 못했어요."))
        self.assertEqual(sum(len(keys) for keys in generator.calls.values()), 6 + under_way)

    def test_the_months_limit_on_the_second_pass_ends_the_pass_not_the_drafts(self):
        for code, said in ((code, FAILURES[code].message) for code in STOPS):
            with self.subTest(code=code):
                generator = Scripted()
                running = RunningServer(generator, prepare=False)
                self.addCleanup(running.close)
                browser = running.browser
                worksheet, _identifier, stream = self.start(browser, ["ok", f"provider_failure,{code}"])
                final = terminal(stream)[-1]
                # the job ends failed with the limit said first, then what is still missed and why
                self.assertEqual((final["state"], final["completed"], final["total"]), ("failed", 2, 2))
                self.assertEqual(final["missed"], [{"problemId": worksheet["problems"][1]["id"], "reason": "failed",
                                                    "cause": "transient", "message": cause_message("transient")}])
                self.assertEqual(final["message"], f"{said} 1문항은 만들지 못했어요. 2번은 {CAUSES['transient'].summary}. "
                                                   f"{CAUSES['transient'].next}")
                self.assertEqual(self.solved(browser, worksheet), [True, False])
                self.assertEqual([len(keys) for keys in generator.calls.values()], [1, 2])

    def test_the_months_limit_leaves_its_reason_on_each_problem_it_kept_from_being_made(self):
        # QA 2026-11-21: the panel said "아직 해설이 없어요" once the job's banner was gone
        for code, said in ((code, FAILURES[code].message) for code in STOPS):
            with self.subTest(code=code):
                running = RunningServer(Scripted(), prepare=False)
                self.addCleanup(running.close)
                browser = running.browser
                worksheet, _identifier, stream = self.start(browser, ["ok", code])
                final = terminal(stream)[-1]
                self.assertEqual((final["state"], final["completed"] - len(final["missed"])), ("failed", 1))
                self.assertEqual(final["missed"], [{"problemId": worksheet["problems"][1]["id"], "reason": "failed",
                                                    "cause": "unknown", "message": said}])
                self.assertEqual(final["message"], said)

    def test_the_retry_can_be_switched_off(self):
        generator = Scripted()
        browser = self.serve(generator, job_retry=False)
        _worksheet, _identifier, stream = self.start(browser, ["provider_failure", "ok"])
        events = terminal(stream)
        self.assertEqual([len(keys) for keys in generator.calls.values()], [1, 1])
        self.assertEqual((events[-1]["state"], [item["cause"] for item in events[-1]["missed"]]), ("failed", ["transient"]))
        self.assertFalse(any("한 번 더" in update["message"] for update in events))
        with mock.patch.dict(os.environ, {"FORTEACHERS_JOB_RETRY": "0"}):
            self.assertFalse(Config.from_env().job_retry)
        with mock.patch.dict(os.environ, {"FORTEACHERS_JOB_RETRY": "1"}):
            self.assertTrue(Config.from_env().job_retry)
        environment = {name: value for name, value in os.environ.items() if name != "FORTEACHERS_JOB_RETRY"}
        with mock.patch.dict(os.environ, environment, clear=True):
            self.assertTrue(Config.from_env().job_retry)

    def test_the_message_counts_the_problems_tried_again(self):
        self.assertEqual(retrying_message(3), "3문항을 한 번 더 시도하고 있어요.")


EXTRACT = {"problem_type": "linear_equation", "goal": "Solve equation", "unknowns": [], "multiple_problems": False,
           "audience": "m1s1"}
EXPLORE = {"paths": [{"id": "p1", "name": "Equation", "moves": ["equation"], "final_answer": [2], "steps": [{
    "id": "s1", "move": "equation", "claim": "Isolate the variable", "math": "x=2", "depends_on": [],
    "standard": "[9수02-04]",
    "checks": [{"kind": "equation", "parameters": {}, "source_fact_ids": ["expression", "relation"]}]}]}]}
REJECTED = {"title": "일차방정식의 풀이", "concept": "이 문제는 일차방정식을 푸는 문제이다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                       "explanation": "상수항을 우변으로 이항한다. 이때 $2+2=5$이다."}],
            "mistakes": [], "check": "$x=2$를 원래 식에 대입하여 확인한다.", "teacher_points": ""}
ACCEPTED = {**REJECTED, "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                                   "explanation": "상수항을 우변으로 이항한다. 양변에 2를 더하여 $x$의 값을 구한다."}]}


class DevProvider:
    """A development provider (no ledger, no network) that solves x-2=0 and writes rejected sentences until the
    script runs out."""
    is_dev = True
    PROVENANCE = "test"
    model = "test-model"

    def __init__(self, rejected: int):
        self.rejected, self.stages, self.keys = rejected, [], []
        self.lock = threading.Lock()

    def invoke(self, spec):
        with self.lock:
            self.stages.append(spec.stage)
            self.keys.append(spec.request_key)
            if spec.stage == "extract":
                source = json.loads(spec.payload["input"][1]["content"][0]["text"])["source"]
                return ProviderResult(output={**EXTRACT, "facts": [
                    {"id": "expression", "key": "expression", "value": "x-2", "origin": "explicit_text",
                     "evidence": "x-2", "source": {**source, "text_span": [0, 3]}},
                    {"id": "relation", "key": "relation", "value": "=", "origin": "explicit_text",
                     "evidence": "=", "source": {**source, "text_span": [3, 4]}}]})
            if spec.stage == "explore":
                return ProviderResult(output=EXPLORE)
            if spec.stage == "narrate":
                self.rejected -= 1
                return ProviderResult(output=REJECTED if self.rejected >= 0 else ACCEPTED)
            raise AssertionError(spec.stage)


class NarrationResumeTests(unittest.TestCase):
    def test_the_second_pass_of_a_rejected_explanation_pays_only_for_the_sentences(self):
        # Given: the real harness and engine; every explanation of the first run is rejected (four tries)
        folder = tempfile.TemporaryDirectory(prefix="forteachers-retry-")
        self.addCleanup(folder.cleanup)
        provider = DevProvider(rejected=4)
        harness = LiveHarness(Config(data_path=Path(folder.name)), provider=provider)
        self.addCleanup(harness.close)
        running = RunningServer(harness, prepare=False)
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"1. x-2=0")
        worksheet["problems"][0]["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        # When: one job
        response = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                   {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        self.assertEqual(response.status, 202, response.data)
        stream = browser.events(response.data["jobId"])
        self.addCleanup(stream.close)
        final = terminal(stream)[-1]
        # Then: the first run solved and gave up on the sentences; the second asked for the sentences alone
        self.assertEqual(provider.stages, ["extract", "explore", *["narrate"] * 4, "narrate"])
        self.assertEqual((final["state"], final["missed"], final["message"]), ("completed", [], ""), final)
        saved = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data["problems"][0]["solution"]
        self.assertIn("양변에 2를 더하여", json.dumps(saved, ensure_ascii=False))
        # And: the second run has its own key, and says which run's solution it explains
        problem_id = worksheet["problems"][0]["id"]
        self.assertEqual(provider.keys[-1].split(":narrate")[0], f"{response.data['jobId']}:{problem_id}:retry")
        runs = [json.loads(row["result_json"]) for row in harness.store._db.execute(
            "SELECT result_json FROM runs WHERE result_json IS NOT NULL ORDER BY created_at")]
        self.assertEqual(len(runs), 2)
        self.assertTrue(runs[0]["provenance"].get("narration_fallback"))
        self.assertEqual(runs[1]["provenance"].get("resumed_from"), runs[0]["generation_id"])


if __name__ == "__main__":
    unittest.main()
