"""Figures on a text PDF are found after upload and given to the problem whose band they sit in."""

from __future__ import annotations

import threading
import unittest
from unittest.mock import patch

from server.figures import FigureBox
from server.testing import ControlledGenerator, RunningServer, terminal

SOURCE = """#set text(font: "Pretendard", size: 11pt)
1. 일차방정식 $2x+3=11$의 해를 구하시오.
#v(30mm)
2. 그림에서 $x$의 값을 구하시오.
#v(60mm)
3. 다음 식의 값을 구하시오. $3+4$
"""


TWO_COLUMN_SOURCE = """#set text(font: "Pretendard", size: 11pt)
#set page(columns: 2)
1. 일차방정식 $2x+3=11$의 해를 구하시오.
#v(40mm)
2. 그림에서 $x$의 값을 구하시오.
#v(80mm)
#colbreak()
3. 다음 식의 값을 구하시오. $3+4$
#v(40mm)
4. 그림과 같이 원이 있다. 넓이를 구하시오.
#v(80mm)
"""


def text_pdf(source: str = SOURCE) -> bytes:
    import typst

    from server.pdf_export import font_paths
    return typst.compile(source.encode(), font_paths=font_paths())


def _find_figures(browser, ws: dict, boxes: list[FigureBox], wait_for_stream: bool = False) -> tuple[dict, list[dict]]:
    """Runs the figure job with the given boxes on every page, reporting each page; the worksheet after it and the
    job's events. `wait_for_stream` holds the detector until the event stream is open, so every step is seen."""
    gate = threading.Event()

    def detect(pages, **kwargs):
        gate.wait(5)
        for index in range(len(pages)):
            if kwargs.get("progress") is not None:
                kwargs["progress"](index + 1)
        return [list(boxes) for _ in pages]

    if not wait_for_stream:
        gate.set()
    with patch("server.figures.detect_figures", side_effect=detect):
        reply = browser.request("POST", f"/api/worksheets/{ws['id']}/figures", {"revision": ws["revision"]})
        assert reply.status == 202, reply.data
        response = browser.events(reply.data["jobId"])
        try:
            gate.set()
            events = terminal(response)
        finally:
            response.close()
    return browser.request("GET", f"/api/worksheets/{ws['id']}").data, events


class TextPdfFigureTests(unittest.TestCase):
    def test_a_detected_figure_is_attached_to_the_problem_it_sits_in(self):
        running = RunningServer(text_problems=True)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "sheet.pdf"}).data
        bands = {p["number"]: p["crop"] for p in ws["problems"]}
        self.assertEqual(sorted(bands), ["1", "2", "3"])
        # A figure box inside problem 2's band
        top, bottom = bands["2"][1], bands["2"][3]
        box = FigureBox(label="image", score=0.9, crop=(0.5, top + (bottom - top) * 0.3, 0.9, top + (bottom - top) * 0.6))
        with patch("server.figures.detect_figures", return_value=[[box]]):
            reply = browser.request("POST", f"/api/worksheets/{ws['id']}/figures", {"revision": ws["revision"]})
            self.assertEqual(reply.status, 202)
            response = browser.events(reply.data["jobId"])
            try:
                events = terminal(response)
            finally:
                response.close()
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        problems = {p["number"]: p for p in browser.request("GET", f"/api/worksheets/{ws['id']}").data["problems"]}
        self.assertEqual([len(problems[n]["assets"]) for n in "123"], [0, 1, 0])
        self.assertTrue(problems["2"]["needsFigure"])
        self.assertFalse(problems["1"]["needsFigure"])
        # The attached figure is served (the asset route checks the worksheet's source)
        asset = problems["2"]["assets"][0]
        image = browser.request("GET", f"/api/worksheets/{ws['id']}/problems/{problems['2']['id']}/assets/{asset['id']}.png")
        self.assertEqual(image.status, 200)
        self.assertTrue(image.body.startswith(b"\x89PNG"))

    def test_a_figure_goes_only_to_the_problem_in_its_column(self):
        # Given: a two-column page; problems 2 (left) and 4 (right) share the same band of heights, and a picture
        # sits in the right column (QA 2026-11-08: 확률과 통계 25-28 were all flagged though only two had a figure)
        running = RunningServer(text_problems=True)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(TWO_COLUMN_SOURCE),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "two.pdf"}).data
        bands = {p["number"]: p["crop"] for p in ws["problems"]}
        self.assertEqual(sorted(bands), ["1", "2", "3", "4"])
        self.assertLess(bands["2"][2], 0.6)  # left column
        self.assertGreater(bands["4"][0], 0.4)  # right column
        top, bottom = bands["4"][1], bands["4"][3]
        box = FigureBox(label="image", score=0.9, crop=(0.6, top + (bottom - top) * 0.3, 0.9, top + (bottom - top) * 0.6))
        # When
        after, events = _find_figures(browser, ws, [box])
        # Then: only problem 4 is flagged; problem 2, which shares the heights but not the column, is not
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        flagged = {p["number"]: p["needsFigure"] for p in after["problems"]}
        self.assertEqual(flagged, {"1": False, "2": False, "3": False, "4": True})
        self.assertIn("그림이 있는 문항 1개", events[-1]["message"])

    def test_small_boxes_in_one_row_become_one_figure(self):
        # Given: a row of six cards the layout model reads as six tiny boxes (QA sheet 2 확률과 통계 28)
        running = RunningServer(text_problems=True)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "sheet.pdf"}).data
        top, bottom = next(p["crop"] for p in ws["problems"] if p["number"] == "2")[1::2]
        y0, y1 = top + (bottom - top) * 0.3, top + (bottom - top) * 0.36
        cards = [FigureBox(label="image", score=0.8, crop=(0.5 + i * 0.06, y0, 0.54 + i * 0.06, y1)) for i in range(6)]
        # When
        after, events = _find_figures(browser, ws, cards)
        # Then: one figure spanning the row, not six slivers
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        problem = next(p for p in after["problems"] if p["number"] == "2")
        self.assertEqual(len(problem["assets"]), 1)
        crop = problem["assets"][0]["source"]["crop"]
        self.assertAlmostEqual(crop[0], 0.5, places=3)
        self.assertAlmostEqual(crop[2], 0.84, places=3)

    def test_the_figure_search_reports_each_page_as_it_is_done(self):
        # Given: a three-page text PDF whose detector finishes one page at a time
        running = RunningServer(text_problems=True)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        three_pages = "\n#pagebreak()\n".join(SOURCE.replace("1. ", f"{k * 3 + 1}. ").replace("2. ", f"{k * 3 + 2}. ")
                                                .replace("3. ", f"{k * 3 + 3}. ") for k in range(3))
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(three_pages),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "three.pdf"}).data
        self.assertEqual(ws["source"]["pageCount"], 3)
        # When
        _after, events = _find_figures(browser, ws, [], wait_for_stream=True)
        # Then: the card can move from 0 to 3, one page at a time, before the job ends at the total
        counts = [(e["state"], e["completed"], e["total"]) for e in events]
        self.assertEqual(counts[-1], ("completed", 3, 3), counts)
        self.assertEqual([c for s, c, _ in counts if s == "running"][-3:], [1, 2, 3], counts)

    def test_a_title_saved_while_figures_are_found_keeps_both(self):
        # Given: figure detection under way on a text PDF
        running = RunningServer(text_problems=True)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "sheet.pdf"}).data
        top, bottom = next(p["crop"] for p in ws["problems"] if p["number"] == "2")[1::2]
        box = FigureBox(label="image", score=0.9, crop=(0.5, top + (bottom - top) * 0.3, 0.9, top + (bottom - top) * 0.6))
        started, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def detect(pages, **kwargs):
            started.set()
            gate.wait(10)
            return [[box] for _ in pages]

        with patch("server.figures.detect_figures", side_effect=detect):
            reply = browser.request("POST", f"/api/worksheets/{ws['id']}/figures", {"revision": ws["revision"]})
            self.assertEqual(reply.status, 202, reply.data)
            self.assertTrue(started.wait(5))
            # When: the teacher renames the worksheet meanwhile, then detection finishes
            ws["title"] = "도형 단원"
            renamed = browser.patch(ws)
            self.assertEqual(renamed.status, 200, renamed.data)
            gate.set()
            stream = browser.events(reply.data["jobId"])
            self.addCleanup(stream.close)
            final = terminal(stream)[-1]
        # Then: the job is not refused; the figure and the new title are both in the worksheet
        self.assertEqual(final["state"], "completed", final)
        after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(after["title"], "도형 단원")
        self.assertEqual([len(p["assets"]) for p in after["problems"]], [0, 1, 0])

    def test_a_figure_search_waits_while_the_teacher_already_has_two_jobs(self):
        # Given: two generation jobs of this teacher are running
        generator = ControlledGenerator()
        running = RunningServer(generator, text_problems=True)
        self.addCleanup(running.close)
        self.addCleanup(generator.release.set)
        browser = running.browser
        for body in (b"1. x=1", b"1. x=2"):
            sheet = browser.source(browser.worksheet(), body)
            for problem in sheet["problems"]:
                problem["confirmed"] = True
            sheet = browser.patch(sheet).data
            started = browser.request("POST", f"/api/worksheets/{sheet['id']}/generate",
                                      {"revision": sheet["revision"], "problemIds": [p["id"] for p in sheet["problems"]]})
            self.assertEqual(started.status, 202, started.data)
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "sheet.pdf"}).data
        # When
        reply = browser.request("POST", f"/api/worksheets/{ws['id']}/figures", {"revision": ws["revision"]})
        # Then: the same per-teacher limit as generation and page reading
        self.assertEqual(reply.status, 429, reply.data)
        self.assertEqual(reply.data["error"]["code"], "too_many_jobs")


if __name__ == "__main__":
    unittest.main()


class UploadTitleTests(unittest.TestCase):
    def test_a_default_title_takes_the_file_name_and_a_chosen_one_stays(self):
        running = RunningServer(text_problems=True)
        self.addCleanup(running.close)
        browser = running.browser
        for title, expected in (("새 해설지", "중간고사 대비"), ("내가 지은 이름", "내가 지은 이름")):
            ws = browser.request("POST", "/api/worksheets", {"title": title}).data
            ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(),
                                 headers={"Content-Type": "application/pdf",
                                          "X-File-Name": "%EC%A4%91%EA%B0%84%EA%B3%A0%EC%82%AC%20%EB%8C%80%EB%B9%84.pdf"}).data
            self.assertEqual(ws["title"], expected)
