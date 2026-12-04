"""Tests for block revision endpoint and LiveHarness revision workflow."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from server.harness import LiveHarness
from server.test_harness import Remote
from server.testing import Browser, RunningServer, terminal

sys.path.append(str(Path(__file__).parent.parent / "experiments" / "solution_space"))
from providers import OpenAIResponsesProvider


class ReviseBlockHTTPTests(unittest.TestCase):
    def _setup(self, remote: Remote | None = None) -> tuple[RunningServer, Browser, dict, Remote]:
        remote = remote or Remote()
        running = RunningServer(model_profile="standard")  # the profile the OpenAI adapter's routes belong to
        self.addCleanup(running.close)
        harness = LiveHarness(running.config, OpenAIResponsesProvider("test-only-not-a-key", opener=remote))
        self.addCleanup(harness.close)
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
            terminal(response)
        finally:
            response.close()
        worksheet = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        return running, browser, worksheet, remote

    def test_step_block_revise(self):
        _running, browser, worksheet, _remote = self._setup()
        prob = worksheet["problems"][0]
        step = next(b for b in prob["solution"]["document"] if b["kind"] == "step")
        rev_before = worksheet["revision"]
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": rev_before, "problemId": prob["id"], "blockId": step["id"], "instruction": "더 쉽게 설명해 주세요"},
        )
        self.assertEqual(res.status, 200, res.data)
        self.assertEqual(res.data["blockId"], step["id"])
        self.assertIn("x = 2", res.data["body"])
        ws_after = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual(ws_after["revision"], rev_before)
        step_after = next(b for b in ws_after["problems"][0]["solution"]["document"] if b["id"] == step["id"])
        self.assertEqual(step_after["body"], step["body"])

    def test_locked_block_revise_returns_409(self):
        _running, browser, worksheet, _remote = self._setup()
        prob = worksheet["problems"][0]
        step = next(b for b in prob["solution"]["document"] if b["kind"] == "step")
        step["locked"] = True
        patched = browser.patch(worksheet).data
        self.assertEqual(patched["revision"], worksheet["revision"] + 1)
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": patched["revision"], "problemId": prob["id"], "blockId": step["id"], "instruction": "더 쉽게"},
        )
        self.assertEqual(res.status, 409, res.data)
        self.assertEqual(res.data["error"]["code"], "block_locked")
        self.assertIn("잠근 블록은 AI 제안을 받을 수 없어요", res.data["error"]["message"])

    def test_answer_block_revise_returns_422(self):
        _running, browser, worksheet, _remote = self._setup()
        prob = worksheet["problems"][0]
        answer = next(b for b in prob["solution"]["document"] if b["kind"] == "answer")
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": worksheet["revision"], "problemId": prob["id"], "blockId": answer["id"], "instruction": "더 쉽게"},
        )
        self.assertEqual(res.status, 422, res.data)
        self.assertEqual(res.data["error"]["code"], "unsupported_block")
        self.assertIn("정답과 그림 블록은 AI로 바꿀 수 없어요", res.data["error"]["message"])

    def test_stale_revision_returns_409(self):
        _running, browser, worksheet, _remote = self._setup()
        prob = worksheet["problems"][0]
        step = next(b for b in prob["solution"]["document"] if b["kind"] == "step")
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": worksheet["revision"] + 1, "problemId": prob["id"], "blockId": step["id"], "instruction": "더 쉽게"},
        )
        self.assertEqual(res.status, 409, res.data)
        self.assertEqual(res.data["error"]["code"], "revision_conflict")

    def test_no_generator_returns_503(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):  # an API provider without its key: no generator
            running = RunningServer(provider="anthropic")
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        res = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/revise-block",
            {"revision": ws["revision"], "problemId": "nonexistent-p", "blockId": "nonexistent-b", "instruction": "더 쉽게"},
        )
        self.assertEqual(res.status, 503, res.data)
        self.assertEqual(res.data["error"]["code"], "generation_unavailable")

    def test_formula_changed_returns_502(self):
        remote = Remote(revise_body="양변에서 같은 수를 빼서 $x=3$을 얻어요.")
        _running, browser, worksheet, _ = self._setup(remote)
        prob = worksheet["problems"][0]
        step = next(b for b in prob["solution"]["document"] if b["kind"] == "step")
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": worksheet["revision"], "problemId": prob["id"], "blockId": step["id"], "instruction": "더 쉽게"},
        )
        self.assertEqual(res.status, 502, res.data)
        self.assertEqual(res.data["error"]["code"], "revision_failed")

    def test_revise_alone_carries_the_80_second_deadline(self):
        # Given: the real pipeline over a stub transport
        _running, browser, worksheet, remote = self._setup()
        prob = worksheet["problems"][0]
        step = next(b for b in prob["solution"]["document"] if b["kind"] == "step")
        # The provider default (120 s) applies to every other call but the thinking stages, which get the longest
        # deadline the provider allows (explore, illustrate and narrate; 180 s on this OpenAI-shaped stub)
        long = ("explore", "narrate")
        self.assertEqual({deadline for stage, deadline in remote.timeouts if not stage.startswith(long)}, {120},
                         remote.timeouts)
        self.assertEqual({deadline for stage, deadline in remote.timeouts if stage.startswith(long)}, {180},
                         remote.timeouts)
        # When: one block revision
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": worksheet["revision"], "problemId": prob["id"], "blockId": step["id"], "instruction": "더 쉽게"},
        )
        # Then: only the revise calls were given the 80 s deadline the proxy limit allows
        self.assertEqual(res.status, 200, res.data)
        revise = [deadline for stage, deadline in remote.timeouts if stage == "revise_response"]
        self.assertTrue(revise)
        self.assertEqual(set(revise), {80.0})

    def test_slow_revise_returns_504_with_retry_message(self):
        # Given: a provider that never answers inside the stage deadline
        remote = Remote(slow_revise=True)
        running, browser, worksheet, _ = self._setup(remote)
        running.app.jobs.generator.pipeline.revise_timeout = 0.05
        prob = worksheet["problems"][0]
        step = next(b for b in prob["solution"]["document"] if b["kind"] == "step")
        # When
        res = browser.request(
            "POST",
            f"/api/worksheets/{worksheet['id']}/revise-block",
            {"revision": worksheet["revision"], "problemId": prob["id"], "blockId": step["id"], "instruction": "더 쉽게"},
        )
        # Then: 504 with the message the panel shows, and nothing was saved
        self.assertEqual(res.status, 504, res.data)
        self.assertEqual(res.data["error"]["code"], "revision_timeout")
        self.assertEqual(res.data["error"]["message"],
                         "AI 수정 제안이 오래 걸려 멈추었어요. 잠시 후 다시 시도해 주세요.")
        ws_after = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual(ws_after["revision"], worksheet["revision"])
        step_after = next(b for b in ws_after["problems"][0]["solution"]["document"] if b["id"] == step["id"])
        self.assertEqual(step_after["body"], step["body"])


if __name__ == "__main__":
    unittest.main()
