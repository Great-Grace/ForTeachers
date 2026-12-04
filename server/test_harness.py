"""Real pipeline and Responses adapter, with only remote HTTP replaced."""

import json
import sys
import time
import unittest
from pathlib import Path

from server.harness import LiveHarness
from server.testing import RunningServer, terminal

sys.path.append(str(Path(__file__).parent.parent / "experiments" / "solution_space"))
from providers import OpenAIResponsesProvider


class Response:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size):
        return self.body[:size]


class Remote:
    def __init__(self, supported=True, crosscheck="x=2", revise_body: str | None = None, bad_narrations=0,
                 slow_revise: bool = False):
        self.supported = supported
        self.crosscheck = crosscheck
        self.revise_body = revise_body
        # The first bad_narrations narration answers carry a false formula, as the geometry review's rejected
        # narrations did; later answers are valid.
        self.bad_narrations = bad_narrations
        self.narrations = 0
        self.calls = []
        # A slow revise stands in for the provider's socket deadline: urllib reports the elapsed timeout as
        # TimeoutError, which the adapter turns into error_code "timeout".
        self.slow_revise = slow_revise
        # (stage, deadline) per request: None means the provider's own default was used.
        self.timeouts: list[tuple[str, float | None]] = []

    def __call__(self, request, timeout):
        payload = json.loads(request.data)
        self.calls.append(request.full_url)
        if request.full_url.endswith("/input_tokens"):
            self.timeouts.append(("count", timeout))
            return Response({"object": "response.input_tokens", "input_tokens": 100})
        context = json.loads(payload["input"][1]["content"][0]["text"])
        stage = payload["text"]["format"]["name"]
        self.timeouts.append((stage, timeout))
        if stage == "revise_response" and self.slow_revise:
            time.sleep(timeout)
            raise TimeoutError("timed out")
        if stage == "extract_response":
            source = context["source"]
            output = {"problem_type": "linear_equation" if self.supported else "unimplemented_proof",
                      "goal": "Solve the equation", "unknowns": [], "multiple_problems": False, "audience": "m1s1",
                      "facts": [{"id": "expression", "key": "expression", "value": json.dumps("x-2"),
                                 "origin": "explicit_text", "evidence": "x-2", "source": {**source, "text_span": [0, 3]}},
                                {"id": "relation", "key": "relation", "value": json.dumps("="),
                                 "origin": "explicit_text", "evidence": "=", "source": {**source, "text_span": [3, 4]}}]}
        elif stage == "crosscheck_response":
            output = {"final_answer": self.crosscheck}
        elif stage == "explore_response" and "open_contract" in context:
            output = {"paths": [{"id": "path", "name": "Open", "moves": ["isolate"],
                                 "steps": [{"id": "step", "move": "isolate", "claim": "Isolate the variable",
                                            "math": "x=2", "depends_on": [], "standard": "[9수02-04]",
                                            "checks": [{"kind": "transform", "parameters": "{}",
                                                        "source_fact_ids": ["expression"]}]}],
                                 "final_answer": json.dumps("x=2")}]}
        elif stage == "explore_response":
            output = {"paths": [{"id": "path", "name": "Equation", "moves": ["equation"],
                                 "steps": [{"id": "step", "move": "equation", "claim": "Isolate the variable",
                                            "math": "x=2", "depends_on": [], "standard": "[9수02-04]",
                                            "checks": [{"kind": "equation", "parameters": "{}",
                                                        "source_fact_ids": ["expression", "relation"]}]}],
                                 "final_answer": "[2]"}]}
        elif stage == "narrate_response":
            self.narrations += 1
            explanation = ("상수항을 우변으로 옮긴다. 이때 $2+2=5$이다." if self.narrations <= self.bad_narrations
                           else "상수항을 우변으로 옮긴다. 양변을 정리하면 $x$의 값이 나온다.")
            output = {"title": "등식의 성질을 이용한 풀이",
                      "concept": "", "mistakes": [], "check": "", "teacher_points": "",
                      "steps": [{"source_step_id": "step", "heading": "상수항을 이항한다.",
                                 "explanation": explanation}]}
        elif stage == "revise_response":
            output = {"heading": context["block"]["heading"],
                      "body": self.revise_body if self.revise_body is not None else "양변에서 같은 수를 빼서 $x=2$를 얻어요."}
        else:
            output = {"title": "등식의 성질을 이용한 풀이",
                      "concept": "등식의 성질을 이용한다.", "mistakes": [], "check": "", "teacher_points": "",
                      "steps": [{"source_step_id": "step", "heading": "상수항을 이항한다.",
                                 "explanation": "상수항을 우변으로 옮긴다. 양변을 정리하면 $x$의 값이 나온다."}]}

        return Response({"id": "remote-test", "status": "completed", "model": payload["model"],
                         "usage": {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                         "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(output)}]}]})


class HarnessHTTPTests(unittest.TestCase):
    def run_harness(self, supported, crosscheck="x=2", bad_narrations=0):
        # Explicit key is test-only and the opener cannot reach the network.
        remote = Remote(supported, crosscheck, bad_narrations=bad_narrations)
        running = RunningServer(model_profile="standard")  # the profile the OpenAI adapter's routes belong to
        self.addCleanup(running.close)
        harness = LiveHarness(running.config, OpenAIResponsesProvider("test-only-not-a-key", opener=remote))
        self.addCleanup(harness.close)
        generate, self.states = harness.pipeline.generate, []

        def recording(request):
            result = generate(request)
            self.states.append(result.state)
            return result
        harness.pipeline.generate = recording
        running.app.jobs.generator = harness
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"x-2=0")
        worksheet["problems"][0]["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        result = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                 {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        self.assertEqual(result.status, 202, result.data)
        response = browser.events(result.data["jobId"])
        try:
            notifications = terminal(response)
        finally:
            response.close()
        return remote, notifications, browser.request("GET", f"/api/worksheets/{worksheet['id']}").data

    def test_generation_when_real_verifier_supports_source(self):
        # Given / When
        remote, notifications, worksheet = self.run_harness(True)
        # Then
        self.assertEqual(notifications[-1]["state"], "completed", notifications)
        solution = worksheet["problems"][0]["solution"]
        self.assertEqual(solution["finalAnswer"], "$x = 2$")
        self.assertEqual(solution["status"], "draft")
        self.assertTrue(any(c["status"] == "pass" for c in solution["checks"]))
        self.assertTrue(any(c["status"] == "warning" for c in solution["checks"]))
        self.assertIsNotNone(solution["model"])
        self.assertEqual(len(remote.calls), 6)
        self.assertNotIn("cost", solution)
        # One routine step (x-2=0 for 중1-1) is a short explanation: no concept block (ADR-008)
        self.assertEqual([block["kind"] for block in solution["document"]][:2], ["step", "answer"])
        self.assertEqual(solution["reference"]["answer"], "x = 2")
        self.assertTrue(solution["reference"]["steps"], solution["reference"])

    def test_generation_when_problem_type_is_open(self):
        # Given / When: a type outside the catalog is solved in open mode and cross-checked
        remote, notifications, worksheet = self.run_harness(False)
        # Then
        self.assertEqual(notifications[-1]["state"], "completed", notifications)
        solution = worksheet["problems"][0]["solution"]
        self.assertEqual(solution["status"], "draft")
        self.assertTrue(any(c["status"] == "pass" for c in solution["checks"]), solution["checks"])
        self.assertEqual(len(remote.calls), 8)  # extract, crosscheck, explore, narrate (+ token counts)
        messages = [check["message"] for check in solution["checks"]]
        self.assertTrue(all(any("가" <= ch <= "힣" for ch in m) for m in messages), messages)
        self.assertEqual(len(messages), len(set(messages)))
        self.assertTrue(solution["reference"]["answer"], solution["reference"])
        self.assertTrue(solution["reference"]["steps"], solution["reference"])

    def test_narration_that_never_passes_leaves_no_draft_and_says_why(self):
        # Given / When: every narration attempt is rejected (one initial try plus the budgeted repairs)
        remote, notifications, worksheet = self.run_harness(True, bad_narrations=99)
        # Then: no student document is released and the job names the reason on the problem
        self.assertIsNone(worksheet["problems"][0]["solution"])
        self.assertEqual(notifications[-1]["state"], "failed", notifications)
        # The job sums up by kind; the problem keeps the full sentence with its next step.
        self.assertIn("해설 문장을 만들지 못했어요", notifications[-1]["message"])
        self.assertIn("해설 문장을 만들지 못해", notifications[-1]["missed"][0]["message"])
        # Four tries in the run (the call budget had room for one more repair than before), and four more when the
        # job tried the problem again by itself: the second run starts at the sentences (server/test_job_retry.py).
        self.assertEqual(remote.narrations, 8)

    def test_narration_repaired_after_one_rejection_is_released(self):
        # Given / When: the first narration is rejected and its repair writes the sentences
        remote, notifications, worksheet = self.run_harness(True, bad_narrations=1)
        # Then: the repaired explanation is released normally, with no bare step counter
        self.assertEqual(notifications[-1]["state"], "completed", notifications)
        self.assertEqual(remote.narrations, 2)
        solution = worksheet["problems"][0]["solution"]
        self.assertEqual(solution["status"], "draft")
        self.assertTrue(solution["document"], solution)
        self.assertTrue(all(block["heading"] != "1단계" for block in solution["document"]))

    def test_unverified_open_solution_is_not_released(self):
        # Given: the independent solve gives no answer, so the open path can only reach needs_review
        _remote, notifications, worksheet = self.run_harness(False, crosscheck="")
        # Then: no solution is stored and the job reports the refusal
        self.assertIsNone(worksheet["problems"][0]["solution"])
        self.assertNotEqual(notifications[-1]["state"], "completed", notifications)
        # the job tries an unverified problem once more on the stronger route (jobs.ESCALATED), refused again
        self.assertEqual(self.states, ["needs_review", "needs_review"])
        self.assertEqual(notifications[-1]["state"], "failed", notifications)
        self.assertIn("검산을 통과한 풀이를 만들지 못했어요", notifications[-1]["message"])
        self.assertIn("자동으로 검증할 수 있는 풀이를 만들지 못해", notifications[-1]["missed"][0]["message"])
