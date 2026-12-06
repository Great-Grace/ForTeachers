"""Per-teacher reuse of verified explanations through the real job path."""

from __future__ import annotations

import unittest
from unittest import mock

from server.harness import GenerationInput
from server.models import Solution, User
from server.testing import RunningServer, draft, terminal


class CountingGenerator:
    cache_identity = "test:stub:v1"

    def __init__(self, verification: str | None = "verified") -> None:
        self.calls = 0
        self.verification = verification

    def generate(self, user: User, request: GenerationInput) -> Solution:
        self.calls += 1
        return draft().model_copy(update={"title": f"call {self.calls}", "verification": self.verification})


class GenerationCacheTests(unittest.TestCase):
    def start(self, generator: CountingGenerator) -> None:
        running = RunningServer(generator)
        self.addCleanup(running.close)
        self.running, self.browser = running, running.browser

    def worksheet(self, text: str = "x+1=3을 푸시오", frame: str = "standard", depth: str = "auto") -> dict:
        ws = self.browser.request("POST", "/api/worksheets", {"title": "w"}).data
        problem = {"id": "p1", "number": "1", "text": text, "confirmed": True, "depth": depth}
        return self.browser.request("PATCH", f"/api/worksheets/{ws['id']}",
                                    {"revision": ws["revision"], "problems": [problem], "frame": frame,
                                     "audience": "m1s1"}).data

    def generate(self, ws: dict) -> dict:
        job = self.browser.request("POST", f"/api/worksheets/{ws['id']}/generate",
                                   {"revision": ws["revision"], "problemIds": ["p1"]}).data
        response = self.browser.events(job["jobId"])
        try:
            self.assertEqual(terminal(response)[-1]["state"], "completed")
        finally:
            response.close()
        return self.browser.request("GET", f"/api/worksheets/{ws['id']}").data

    def cache_rows(self) -> int:
        with self.running.app.db.lock:
            return self.running.app.db.connection.execute("SELECT COUNT(*) FROM generation_cache").fetchone()[0]

    def test_same_problem_in_another_worksheet_reuses_without_a_model_call(self):
        generator = CountingGenerator()
        self.start(generator)
        first = self.generate(self.worksheet())
        second = self.generate(self.worksheet())
        self.assertEqual(generator.calls, 1)
        self.assertEqual(second["problems"][0]["solution"]["title"], first["problems"][0]["solution"]["title"])

    def test_a_different_frame_or_text_generates_again(self):
        generator = CountingGenerator()
        self.start(generator)
        self.generate(self.worksheet())
        self.generate(self.worksheet(frame="lesson"))
        self.generate(self.worksheet(text="x+2=5를 푸시오"))
        self.generate(self.worksheet(depth="deep"))  # the teacher's depth is part of the request (ADR-008)
        self.assertEqual(generator.calls, 4)

    def test_regenerating_the_same_problem_gives_a_fresh_explanation(self):
        generator = CountingGenerator()
        self.start(generator)
        ws = self.generate(self.worksheet())
        problem = {**ws["problems"][0], "solution": None}
        ws = self.browser.request("PATCH", f"/api/worksheets/{ws['id']}",
                                  {"revision": ws["revision"], "problems": [problem]}).data
        self.assertEqual(self.generate(ws)["problems"][0]["solution"]["title"], "call 2")

    def test_unverified_explanations_are_not_reused(self):
        generator = CountingGenerator(verification=None)
        self.start(generator)
        self.generate(self.worksheet())
        self.generate(self.worksheet())
        self.assertEqual((generator.calls, self.cache_rows()), (2, 0))

    def test_an_entry_from_an_older_cache_version_is_not_reused(self):
        from server import generation_cache
        generator = CountingGenerator()
        self.start(generator)
        with mock.patch.object(generation_cache, "CACHE_VERSION", 1):
            self.generate(self.worksheet())
        self.assertEqual((generator.calls, self.cache_rows()), (1, 1))
        second = self.generate(self.worksheet())
        self.assertEqual(generator.calls, 2)  # the v1 entry is stale, so the model runs again
        self.assertEqual(second["problems"][0]["solution"]["title"], "call 2")

    def test_deleting_the_worksheet_removes_its_cached_explanations(self):
        self.start(CountingGenerator())
        ws = self.generate(self.worksheet())
        self.generate(self.worksheet(text="x+2=5를 푸시오"))
        self.assertEqual(self.cache_rows(), 2)
        self.assertEqual(self.browser.request("DELETE", f"/api/worksheets/{ws['id']}").status, 200)
        self.assertEqual(self.cache_rows(), 1)


if __name__ == "__main__":
    unittest.main()
