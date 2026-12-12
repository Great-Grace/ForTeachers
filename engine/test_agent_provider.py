"""The broker between a waiting pipeline call and the agent that answers it."""

import threading
import time
import unittest

from agent_provider import AgentBroker, AgentProvider
from contracts import CallSpec, RouteSpec


def spec(stage: str = "narrate", key: str = "run:narrate:initial", image: str | None = None) -> CallSpec:
    payload = {"input": [{"role": "developer", "content": [{"type": "input_text", "text": "Write the steps."}]},
                         {"role": "user", "content": [{"type": "input_text", "text": '{"problem": "x-2=0"}'}]}]}
    if image:
        payload["image_path"] = image
    return CallSpec(stage, RouteSpec(stage, "claude-sonnet-5-5", "high", 1000, 2000), payload,
                    {"type": "object"}, key)


def ask(provider: AgentProvider, call: CallSpec) -> tuple[threading.Thread, list]:
    results: list = []
    thread = threading.Thread(target=lambda: results.append(provider.invoke(call)), daemon=True)
    thread.start()
    return thread, results


class AgentProviderTests(unittest.TestCase):
    def setUp(self):
        self.broker = AgentBroker(wait_for_agent=5, lease=5)
        self.provider = AgentProvider(self.broker)

    def test_a_worker_gets_the_stage_as_texts_and_its_answer_reaches_the_run(self):
        thread, results = ask(self.provider, spec())
        request = self.broker.claim("w1", backend="claude", wait=2)
        self.assertEqual((request["stage"], request["instructions"], request["input"]),
                         ("narrate", "Write the steps.", '{"problem": "x-2=0"}'))
        self.assertEqual(request["hint"], {"model": "claude-sonnet-5-5", "effort": "high", "max_output_tokens": 2000})
        self.assertIsNone(request["image"])
        self.assertTrue(self.broker.answer(request["id"], "w1", {"output": {"steps": []}, "model": "sonnet"}))
        thread.join(3)
        self.assertEqual((results[0].status, results[0].output, results[0].model, results[0].provenance),
                         ("completed", {"steps": []}, "sonnet", "agent"))

    def test_a_request_names_the_input_keys_every_call_of_its_stage_shares(self):
        from dataclasses import replace
        thread, _ = ask(self.provider, replace(spec(), shared=(("open_contract", "method_catalog"), ("standards",))))
        request = self.broker.claim("w1", backend="claude", wait=2)
        self.assertEqual(request["shared"], ["open_contract", "method_catalog", "standards"])
        self.broker.answer(request["id"], "w1", {"output": {}})
        thread.join(3)
        thread, _ = ask(self.provider, spec(key="run:narrate:repair"))
        request = self.broker.claim("w1", backend="claude", wait=2)
        self.assertEqual(request["shared"], [])
        self.broker.answer(request["id"], "w1", {"output": {}})
        thread.join(3)

    def test_wire_values_are_decoded_like_an_api_answer(self):
        thread, results = ask(self.provider, spec("explore", "run:explore:initial"))
        request = self.broker.claim("w1", wait=2)
        path = {"id": "p", "final_answer": "[2]", "steps": [{"checks": [{"parameters": '{"a": 1}'}]}]}
        self.broker.answer(request["id"], "w1", {"output": {"paths": [path]}})
        thread.join(3)
        decoded = results[0].output["paths"][0]
        self.assertEqual((decoded["final_answer"], decoded["steps"][0]["checks"][0]["parameters"]), ([2], {"a": 1}))

    def test_two_calls_of_one_run_wait_at_once_and_each_gets_its_own_answer(self):
        first, first_results = ask(self.provider, spec("explore", "run:explore:initial"))
        second, second_results = ask(self.provider, spec("crosscheck", "run:crosscheck:initial"))
        claimed = [self.broker.claim("w1", wait=2), self.broker.claim("w2", wait=2)]
        self.assertEqual({c["stage"] for c in claimed}, {"explore", "crosscheck"})
        for request, worker in zip(claimed, ("w1", "w2"), strict=True):
            self.broker.answer(request["id"], worker, {"output": {"stage": request["stage"]}})
        first.join(3)
        second.join(3)
        self.assertEqual(first_results[0].output["stage"], "explore")
        self.assertEqual(second_results[0].output["stage"], "crosscheck")

    def test_a_workers_failure_is_reported_with_its_code(self):
        thread, results = ask(self.provider, spec())
        request = self.broker.claim("w1", wait=2)
        self.broker.answer(request["id"], "w1", {"error": "quota", "message": "usage limit"})
        thread.join(3)
        self.assertEqual((results[0].status, results[0].error_code, results[0].output), ("failed", "quota", None))

    def test_an_unknown_failure_code_or_a_missing_output_is_incomplete(self):
        for answer in ({"error": "whatever"}, {"output": "not an object"}, {}):
            with self.subTest(answer=answer):
                thread, results = ask(self.provider, spec())
                request = self.broker.claim("w1", wait=2)
                self.broker.answer(request["id"], "w1", answer)
                thread.join(3)
                self.assertEqual(results[0].error_code, "incomplete")

    def test_a_request_nobody_claims_ends_as_agent_missing(self):
        provider = AgentProvider(AgentBroker(wait_for_agent=0.2))
        started = time.monotonic()
        result = provider.invoke(spec())
        self.assertEqual((result.status, result.error_code), ("failed", "agent_missing"))
        self.assertLess(time.monotonic() - started, 5)

    def test_a_claim_left_unanswered_goes_to_the_next_worker_once(self):
        broker = AgentBroker(wait_for_agent=5, lease=0.2)
        thread, results = ask(AgentProvider(broker), spec())
        first = broker.claim("gone", wait=2)
        second = broker.claim("w2", wait=5)
        self.assertEqual(second["id"], first["id"])
        self.assertFalse(broker.answer(first["id"], "gone", {"output": {"late": True}}))
        self.assertTrue(broker.answer(second["id"], "w2", {"output": {"ok": True}}))
        thread.join(3)
        self.assertEqual(results[0].output, {"ok": True})

    def test_a_second_unanswered_claim_ends_the_call_as_a_timeout(self):
        broker = AgentBroker(wait_for_agent=5, lease=0.2)
        thread, results = ask(AgentProvider(broker), spec())
        broker.claim("gone", wait=2)
        broker.claim("gone-too", wait=5)
        thread.join(8)
        self.assertEqual(results[0].error_code, "timeout")

    def test_an_answer_for_a_finished_request_is_refused(self):
        thread, _results = ask(self.provider, spec())
        request = self.broker.claim("w1", wait=2)
        self.assertTrue(self.broker.answer(request["id"], "w1", {"output": {}}))
        thread.join(3)
        self.assertFalse(self.broker.answer(request["id"], "w1", {"output": {}}))

    def test_status_follows_the_workers_and_the_queue(self):
        self.assertEqual(self.broker.status(), {"connected": False, "workers": [], "waiting": 0, "answering": 0})
        thread, _results = ask(self.provider, spec())
        deadline = time.monotonic() + 2
        while self.broker.status()["waiting"] != 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.broker.status()["waiting"], 1)
        request = self.broker.claim("w1", backend="codex", wait=2)
        status = self.broker.status()
        self.assertEqual((status["connected"], status["workers"], status["waiting"], status["answering"]),
                         (True, [{"name": "w1", "backend": "codex", "busy": True}], 0, 1))
        self.broker.answer(request["id"], "w1", {"output": {}})
        thread.join(3)
        self.assertEqual(self.broker.status()["answering"], 0)

    def test_a_poll_with_nothing_waiting_returns_none_and_counts_as_connected(self):
        self.assertIsNone(self.broker.claim("w1", wait=0))
        self.assertTrue(self.broker.status()["connected"])

    def test_a_worker_not_seen_for_a_while_is_no_longer_connected(self):
        broker = AgentBroker(seen_for=0.05)
        broker.claim("w1", wait=0)
        time.sleep(0.1)
        self.assertFalse(broker.status()["connected"])

    def test_closing_ends_every_waiting_call(self):
        thread, results = ask(self.provider, spec())
        time.sleep(0.05)
        self.broker.close()
        thread.join(3)
        self.assertEqual(results[0].error_code, "network")
        self.assertEqual(self.provider.invoke(spec()).error_code, "network")

    def test_a_page_image_travels_with_its_request(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "page.png"
            image.write_bytes(b"\x89PNG-bytes")
            thread, _results = ask(self.provider, spec("transcribe", "run:transcribe:initial", str(image)))
            request = self.broker.claim("w1", wait=2)
            self.assertEqual(request["image"], "image/png")
            self.assertEqual(self.broker.image(request["id"]), (b"\x89PNG-bytes", "image/png"))
            self.broker.answer(request["id"], "w1", {"output": {"problems": []}})
            thread.join(3)

    def test_the_worker_is_told_what_the_checks_made_of_its_answer(self):
        thread, results = ask(self.provider, spec())
        request = self.broker.claim("w1", wait=2)
        self.broker.answer(request["id"], "w1", {"output": {"steps": []}})
        thread.join(3)
        # Before the run has checked it: not known yet, and asking does not wait longer than it is told to
        started = time.monotonic()
        self.assertEqual(self.broker.verdict(request["id"], wait=0.05), {"verdict": "pending", "reason": ""})
        self.assertLess(time.monotonic() - started, 1.0)
        # When: the run's check rejects the answer while the worker's request is still waiting
        waiting: list = []
        asker = threading.Thread(target=lambda: waiting.append(self.broker.verdict(request["id"], wait=3)), daemon=True)
        asker.start()
        self.provider.judged(results[0], "rejected", "rejected: s1 is not explained")
        asker.join(3)
        self.assertEqual(waiting, [{"verdict": "rejected", "reason": "rejected: s1 is not explained"}])
        # And a later look says the same without waiting
        self.assertEqual(self.broker.verdict(request["id"])["verdict"], "rejected")

    def test_an_answer_that_passed_is_accepted_and_other_providers_answers_are_ignored(self):
        from contracts import ProviderResult
        thread, results = ask(self.provider, spec())
        request = self.broker.claim("w1", wait=2)
        self.broker.answer(request["id"], "w1", {"output": {"steps": []}})
        thread.join(3)
        self.provider.judged(ProviderResult({"steps": []}, response_id=request["id"]), "rejected", "x")  # a replay's
        self.assertEqual(self.broker.verdict(request["id"])["verdict"], "pending")
        self.provider.judged(results[0], "accepted")
        self.assertEqual(self.broker.verdict(request["id"]), {"verdict": "accepted", "reason": ""})

    def test_old_verdicts_are_forgotten_and_closing_ends_a_wait(self):
        for number in range(self.broker.VERDICTS_KEPT + 5):
            self.broker.judge(f"r{number}", "accepted")
        self.assertEqual(self.broker.verdict("r0")["verdict"], "pending")
        self.assertEqual(self.broker.verdict(f"r{self.broker.VERDICTS_KEPT + 4}")["verdict"], "accepted")
        closer = threading.Timer(0.05, self.broker.close)
        closer.start()
        started = time.monotonic()
        self.assertEqual(self.broker.verdict("unknown", wait=5)["verdict"], "pending")
        self.assertLess(time.monotonic() - started, 2.0)
        closer.join()

    def test_a_call_without_instructions_is_unsupported(self):
        bad = CallSpec("narrate", RouteSpec("narrate", "m", "low", 1, 1), {"messages": []}, {"type": "object"}, "k")
        self.assertEqual(self.provider.invoke(bad).error_code, "unsupported")


if __name__ == "__main__":
    unittest.main()
