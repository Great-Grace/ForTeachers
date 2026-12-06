"""Tests for page transcription workflow and jobs."""

from __future__ import annotations

import io
import threading
import unittest
from typing import ClassVar
from unittest.mock import patch

from PIL import Image

from server.harness import GenerationInput
from server.models import APIError, Solution, User
from server.testing import ControlledGenerator, RunningServer, draft, terminal


def _make_png() -> bytes:
    img = Image.new("RGB", (200, 200), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class StubTranscribeGenerator:
    def __init__(self, canned: list[dict] | None = None, fail: bool = False):
        self.canned = canned if canned is not None else [
            {
                "number": "1",
                "text": "다음 식의 값을 구하시오: $x + 1 = 3$",
                "choices": ["$1$", "$2$", "$3$", "$4$", "$5$"],
                "needs_figure": False,
                "figure_note": "",
            },
            {
                "number": "2",
                "text": "다음 그림에서 각 $x$의 크기를 구하시오.",
                "choices": [],
                "needs_figure": True,
                "figure_note": "직각삼각형 그림",
            },
        ]
        self.fail = fail
        self.transcribed_calls: list[tuple[bytes, str]] = []

    def transcribe(self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None) -> list[dict]:
        self.transcribed_calls.append((image_png, key))
        if self.fail:
            raise APIError(502, "transcription_failed", "문항을 읽지 못했어요. 직접 입력해 주세요.")
        return self.canned

    def generate(self, user: User, request: GenerationInput) -> Solution:
        return draft()


class TranscriptionTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_transcribe_replaces_placeholder_with_canned(self):
        generator = StubTranscribeGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        self.assertEqual(len(ws["problems"]), 1)
        self.assertEqual(ws["problems"][0]["text"], "")
        self.assertFalse(ws["problems"][0]["confirmed"])

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202, res.data)
        job_id = res.data["jobId"]

        resp = browser.events(job_id)
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        self.assertEqual(events[-1]["completed"], 1)
        self.assertEqual(events[-1]["total"], 1)

        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws_after["problems"]), 2)

        p1 = ws_after["problems"][0]
        self.assertEqual(p1["number"], "1")
        self.assertIn("다음 식의 값을 구하시오: $x + 1 = 3$", p1["text"])
        self.assertIn("① $1$  ② $2$  ③ $3$  ④ $4$  ⑤ $5$", p1["text"])
        self.assertFalse(p1["needsFigure"])
        self.assertEqual(p1["figureNote"], "")
        self.assertEqual(p1["figureFacts"], [])
        self.assertFalse(p1["figureFactsConfirmed"])
        self.assertFalse(p1["confirmed"])

        p2 = ws_after["problems"][1]
        self.assertEqual(p2["number"], "2")
        self.assertEqual(p2["text"], "다음 그림에서 각 $x$의 크기를 구하시오.")
        self.assertTrue(p2["needsFigure"])
        self.assertEqual(p2["figureNote"], "직각삼각형 그림")
        self.assertEqual(p2["figureFacts"], [])
        self.assertFalse(p2["figureFactsConfirmed"])
        self.assertFalse(p2["confirmed"])

    def test_pages_are_read_at_the_same_time_and_keep_their_order(self):
        # Given: a three-page scan and a reader that only answers once all three pages are being read
        together = threading.Barrier(3, timeout=5)

        class PagedGenerator(StubTranscribeGenerator):
            def transcribe(self, user, image_png, key, figure_labels=None):
                together.wait()
                return [{"number": key.rsplit("-", 1)[1], "text": f"page {key.rsplit('-', 1)[1]}", "choices": []}]

        running = RunningServer(PagedGenerator())
        self.addCleanup(running.close)
        browser = running.browser
        pages = [Image.new("RGB", (200, 200), color=(255, 255, 255)) for _ in range(3)]
        buf = io.BytesIO()
        pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
        ws = browser.request("POST", f"/api/worksheets/{browser.worksheet()['id']}/source", raw=buf.getvalue(),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "scan.pdf"}).data
        # When
        job = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]}).data["jobId"]
        response = browser.events(job)
        self.addCleanup(response.close)
        events = terminal(response)
        # Then
        self.assertEqual(events[-1]["state"], "completed", events[-1]["message"])
        saved = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual([p["text"] for p in saved["problems"]], ["page 1", "page 2", "page 3"])

    def test_transcribe_stores_figure_facts(self):
        canned = [
            {
                "number": "1",
                "text": "다음 그림에서 선분 $AB$의 길이를 구하시오.",
                "choices": [],
                "needs_figure": True,
                "figure_note": "직각삼각형",
                "figure_facts": ["$AB=13$", "$\\angle C=90^\\circ$"],
            }
        ]
        generator = StubTranscribeGenerator(canned=canned)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202)
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws_after["problems"]), 1)
        p = ws_after["problems"][0]
        self.assertEqual(p["figureFacts"], ["$AB=13$", "$\\angle C=90^\\circ$"])
        self.assertFalse(p["figureFactsConfirmed"])
        self.assertFalse(p["confirmed"])

    def test_transcribe_blank_number_uses_running_index(self):
        canned = [
            {"number": "", "text": "첫 번째 문제", "choices": [], "needs_figure": False, "figure_note": ""},
            {"number": "", "text": "두 번째 문제", "choices": [], "needs_figure": False, "figure_note": ""},
        ]
        generator = StubTranscribeGenerator(canned=canned)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202)
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws_after["problems"]), 2)
        self.assertEqual(ws_after["problems"][0]["number"], "1")
        self.assertEqual(ws_after["problems"][1]["number"], "2")

    def test_transcribe_failure_keeps_placeholder_and_reports_message(self):
        generator = StubTranscribeGenerator(fail=True)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        placeholder_id = ws["problems"][0]["id"]
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202)
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "failed")
        self.assertIn("1쪽을 읽지 못했어요. 직접 입력해 주세요.", events[-1]["message"])

        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws_after["problems"]), 1)
        self.assertEqual(ws_after["problems"][0]["id"], placeholder_id)
        self.assertEqual(ws_after["problems"][0]["text"], "")
        self.assertFalse(ws_after["problems"][0]["confirmed"])

    def gated_page(self):
        """A one-page scan whose reading waits until the test releases it: (browser, worksheet, started, gate)."""
        started, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        class Gated(StubTranscribeGenerator):
            def transcribe(self, user, image_png, key, figure_labels=None):
                started.set()
                gate.wait(10)
                return super().transcribe(user, image_png, key, figure_labels)

        running = RunningServer(Gated())
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.request("POST", f"/api/worksheets/{browser.worksheet()['id']}/source", raw=_make_png(),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        return browser, ws, started, gate

    def test_a_title_saved_while_a_page_is_read_keeps_both(self):
        # Given: a page being read
        browser, ws, started, gate = self.gated_page()
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202, res.data)
        self.assertTrue(started.wait(5))
        # When: the teacher renames the worksheet meanwhile, then the page is read
        ws["title"] = "중간고사 대비"
        renamed = browser.patch(ws)
        self.assertEqual(renamed.status, 200, renamed.data)
        gate.set()
        stream = browser.events(res.data["jobId"])
        self.addCleanup(stream.close)
        final = terminal(stream)[-1]
        # Then: the job is not refused; the read problems and the new title are both in the worksheet
        self.assertEqual(final["state"], "completed", final)
        after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(after["title"], "중간고사 대비")
        self.assertEqual([p["number"] for p in after["problems"]], ["1", "2"])
        self.assertGreater(after["revision"], renamed.data["revision"])

    def test_a_page_typed_in_while_it_is_read_keeps_the_teachers_text(self):
        # Given: a page being read
        browser, ws, started, gate = self.gated_page()
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202, res.data)
        self.assertTrue(started.wait(5))
        # When: the teacher types that page's problem in by hand meanwhile
        ws["problems"][0]["text"] = "직접 입력한 문항"
        typed = browser.patch(ws)
        self.assertEqual(typed.status, 200, typed.data)
        gate.set()
        stream = browser.events(res.data["jobId"])
        self.addCleanup(stream.close)
        final = terminal(stream)[-1]
        # Then: the teacher's text wins, and the job says the read result of that page was not applied
        self.assertEqual(final["state"], "failed", final)
        self.assertIn("문항이 입력돼", final["message"])
        after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual([p["text"] for p in after["problems"]], ["직접 입력한 문항"])

    def test_a_placeholders_section_is_carried_onto_the_problems_read_from_its_page(self):
        # Given: a scan whose page placeholder names the elective its header showed (filled by the upload)
        generator = StubTranscribeGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        ws["problems"][0]["subject"] = "미적분"
        ws = browser.patch(ws).data
        # When: the page is read
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202, res.data)
        stream = browser.events(res.data["jobId"])
        self.addCleanup(stream.close)
        self.assertEqual(terminal(stream)[-1]["state"], "completed")
        # Then: every problem read from that page is a 미적분 problem
        after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual([(p["number"], p["subject"]) for p in after["problems"]], [("1", "미적분"), ("2", "미적분")])

    def test_transcribe_revision_mismatch_returns_409(self):
        generator = StubTranscribeGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"] + 1})
        self.assertEqual(res.status, 409, res.data)
        self.assertEqual(res.data["error"]["code"], "revision_conflict")

    def test_transcribe_only_text_problems_returns_422(self):
        generator = StubTranscribeGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.source(browser.worksheet(), b"1. x=2\n2. y=3")
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 422, res.data)
        self.assertEqual(res.data["error"]["code"], "nothing_to_transcribe")

    def test_generation_skips_needs_figure_problems_with_message(self):
        generator = StubTranscribeGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202)
        resp = browser.events(res.data["jobId"])
        try:
            terminal(resp)
        finally:
            resp.close()

        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws["problems"]), 2)

        ws["problems"][0]["confirmed"] = True
        ws["problems"][1]["confirmed"] = True
        ws = browser.patch(ws).data

        gen_res = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/generate",
            {"revision": ws["revision"], "problemIds": [ws["problems"][0]["id"], ws["problems"][1]["id"]]},
        )
        self.assertEqual(gen_res.status, 202)
        resp = browser.events(gen_res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "failed")
        self.assertIn("2번은 그림 조건이 없어 해설을 만들 수 없었어요.", events[-1]["message"])

        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertIsNotNone(ws_after["problems"][0]["solution"])
        self.assertIsNone(ws_after["problems"][1]["solution"])

    def test_generator_lacks_transcribe_returns_503(self):
        generator = ControlledGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        png = _make_png()
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 503, res.data)
        self.assertEqual(res.data["error"]["code"], "generation_unavailable")


class AnchoredReader(StubTranscribeGenerator):
    """A reader that takes the text layer's anchors and names itself, so its readings can be reused."""
    cache_identity = "test-reader:v1"

    def __init__(self, canned, refuse_anchored: bool = False):
        super().__init__(canned)
        self.expected_seen: list[list[dict] | None] = []
        self.refuse_anchored = refuse_anchored

    def transcribe(self, user, image_png, key, figure_labels=None, expected=None):
        self.expected_seen.append(expected)
        if expected is not None and self.refuse_anchored:
            raise APIError(502, "transcription_failed", "문항을 읽지 못했어요. 직접 입력해 주세요.")
        return super().transcribe(user, image_png, key, figure_labels)


class AnchoredReadingTests(unittest.TestCase):
    """A page whose text layer lost its math is read from its image against the numbers the layer still shows, and
    the same page is never paid for twice (QA 2026-11-09)."""

    CANNED: ClassVar[list[dict]] = [{"number": "1", "text": "$\\frac{3}{4}\\times\\frac{2}{5}$를 계산하시오.", "choices": []},
              {"number": "2", "text": "$2x+3=11$을 푸시오.", "choices": []}]

    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _upload_and_read(self, browser):
        from server.tests.test_upload_text_layer import MATH_PAGE, _hwp_like_pdf
        ws = browser.request("POST", f"/api/worksheets/{browser.worksheet()['id']}/source", raw=_hwp_like_pdf([MATH_PAGE]),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "exam.pdf"}).data
        self.assertEqual([(p["number"], p["text"], p["expectedChoices"]) for p in ws["problems"]],
                         [("1", "", 0), ("2", "", 0)])
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
        self.assertEqual(res.status, 202, res.data)
        resp = browser.events(res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()
        return browser.request("GET", f"/api/worksheets/{ws['id']}").data, events

    def test_the_reader_is_given_the_page_numbers_and_the_placeholders_are_replaced(self):
        generator = AnchoredReader(self.CANNED)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        ws, events = self._upload_and_read(running.browser)
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual(generator.expected_seen, [[{"number": "1", "choices": 0}, {"number": "2", "choices": 0}]])
        self.assertEqual([(p["number"], bool(p["text"]), p["expectedChoices"]) for p in ws["problems"]],
                         [("1", True, None), ("2", True, None)])

    def test_a_page_the_reader_cannot_match_to_its_anchors_is_read_once_more_without_them(self):
        generator = AnchoredReader(self.CANNED, refuse_anchored=True)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        ws, events = self._upload_and_read(running.browser)
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual([seen is None for seen in generator.expected_seen], [False, True])
        self.assertEqual(len(ws["problems"]), 2)

    def test_the_same_page_uploaded_again_is_not_read_again(self):
        generator = AnchoredReader(self.CANNED)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        first, _ = self._upload_and_read(running.browser)
        again, events = self._upload_and_read(running.browser)
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual(len(generator.transcribed_calls), 1)
        self.assertEqual([p["text"] for p in again["problems"]], [p["text"] for p in first["problems"]])

    def test_a_reading_that_looks_merged_is_flagged_on_the_problem(self):
        choices = ["$1$", "$2$", "$3$", "$4$", "$5$"]
        merged = [{"number": "1", "text": "$f(1)$의 값은? [2점]\n① $1$ ② $2$ ③ $3$ ④ $4$ ⑤ $5$\n$g(2)$의 값은? [3점]", "choices": choices},
                  {"number": "2", "text": "$2x+3=11$을 푸시오.", "choices": []}]
        running = RunningServer(StubTranscribeGenerator(merged))
        self.addCleanup(running.close)
        ws, _ = self._upload_and_read(running.browser)
        self.assertEqual(len(ws["problems"][0]["readIssues"]), 2, ws["problems"][0]["readIssues"])
        self.assertEqual(ws["problems"][1]["readIssues"], [])



if __name__ == "__main__":
    unittest.main()
