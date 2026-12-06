"""Tests for figure detection, labelling, asset creation, and asset serving."""

from __future__ import annotations

import hashlib
import io
import unittest
from unittest.mock import patch

from PIL import Image

from server.figures import FigureBox, crop_png
from server.harness import GenerationInput
from server.models import APIError, Solution, User
from server.testing import RunningServer, draft, terminal


def _make_png(w: int = 200, h: int = 200) -> bytes:
    img = Image.new("RGB", (w, h), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class StubFigureGenerator:
    def __init__(self, canned: list[dict] | None = None):
        self.canned = canned
        self.calls: list[dict[str, object]] = []

    def transcribe(
        self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None
    ) -> list[dict]:
        self.calls.append({
            "image_png": image_png,
            "key": key,
            "figure_labels": figure_labels,
        })
        return self.canned if self.canned is not None else [
            {
                "number": "1",
                "text": "다음 그림을 보고 답하시오.",
                "choices": [],
                "figures": ["그림1"],
                "needs_figure": True,
                "figure_note": "",
            }
        ]

    def generate(self, user: User, request: GenerationInput) -> Solution:
        return draft()


class FigureJobTests(unittest.TestCase):
    def test_a_table_becomes_a_table_block_and_a_decorative_figure_is_made_with_its_image(self):
        # Given: a page read into one problem with a picture beside its text (an illustration) and a data table
        canned = [{"number": "1", "text": "표를 보고 답하시오.", "choices": [], "figures": ["그림1"], "needs_figure": False,
                   "figure_note": "", "figure_facts": [], "graph_choice": None,
                   "tables": [{"label": "표1", "rows": [["$z$", "$P$"], ["$1$", "$0.34$"]]}]}]
        generator = StubFigureGenerator(canned)
        made: list[GenerationInput] = []
        generator.generate = lambda user, request: made.append(request) or draft()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=_make_png(200, 200),
                             headers={"Content-Type": "image/png", "X-File-Name": "page.png"}).data
        boxes = [FigureBox(label="image", score=0.9, crop=(0.6, 0.1, 0.9, 0.3), placement="right"),
                 FigureBox(label="table", score=0.9, crop=(0.1, 0.5, 0.4, 0.7))]
        with patch("server.figures.detect_figures", return_value=[boxes]):
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            resp = browser.events(res.data["jobId"])
            self.addCleanup(resp.close)
            self.assertEqual(terminal(resp)[-1]["state"], "completed")
        # Then: the reader saw both regions by name; the table is a block and both keep where the page set them
        self.assertEqual(generator.calls[0]["figure_labels"], ["표1", "그림1"])  # reading order: left column first
        problem = browser.request("GET", f"/api/worksheets/{ws['id']}").data["problems"][0]
        table = problem["blocks"][0]
        self.assertEqual((table["kind"], table["rows"]), ("table", [["$z$", "$P$"], ["$1$", "$0.34$"]]))
        self.assertEqual(problem["figureLayout"], {problem["assets"][0]["id"]: "right", table["id"]: "below"})
        self.assertFalse(problem["needsFigure"])
        # When: the teacher confirms and makes it
        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        ws["audience"], ws["problems"][0]["confirmed"] = "m1s1", True
        ws = browser.patch(ws).data
        res = browser.request("POST", f"/api/worksheets/{ws['id']}/generate",
                              {"revision": ws["revision"], "problemIds": [problem["id"]]})
        resp = browser.events(res.data["jobId"])
        self.addCleanup(resp.close)
        self.assertEqual(terminal(resp)[-1]["state"], "completed")
        # Then: no figure confirmation was needed, and the independent solve gets the picture
        self.assertTrue(made and made[-1].figure_png)

    def test_figure_transcription_and_asset_workflow(self):
        generator = StubFigureGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        stored_png = _make_png(200, 200)
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=stored_png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        box = FigureBox(label="image", score=0.95, crop=(0.1, 0.2, 0.6, 0.7))
        with patch("server.figures.detect_figures", return_value=[[box]]):
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            self.assertEqual(res.status, 202)
            resp = browser.events(res.data["jobId"])
            try:
                events = terminal(resp)
            finally:
                resp.close()

        self.assertEqual(events[-1]["state"], "completed")

        # 1. Stub receives labelled PNG (differs from stored page) and figure_labels ["그림1"]
        self.assertEqual(len(generator.calls), 1)
        call = generator.calls[0]
        self.assertEqual(call["figure_labels"], ["그림1"])
        self.assertNotEqual(call["image_png"], stored_png)
        with Image.open(io.BytesIO(call["image_png"])) as labelled_img:
            self.assertEqual(labelled_img.size, (200, 200))

        # 2. Problem returned with figures ["그림1"] gets one asset whose source.page/crop match
        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws_after["problems"]), 1)
        p = ws_after["problems"][0]
        self.assertEqual(len(p["assets"]), 1)
        asset = p["assets"][0]
        self.assertEqual(asset["source"]["page"], 1)
        self.assertEqual(asset["source"]["crop"], [0.1, 0.2, 0.6, 0.7])
        self.assertEqual(asset["mediaType"], "image/png")
        self.assertTrue(asset["contentHash"].startswith("sha256:"))
        self.assertEqual(len(p["sourceRefs"]), 1)
        self.assertEqual(p["sourceRefs"][0]["page"], 1)
        self.assertEqual(p["sourceRefs"][0]["crop"], [0.1, 0.2, 0.6, 0.7])
        self.assertEqual(p["sourceRefs"][0]["sourceId"], asset["source"]["sourceId"])
        self.assertEqual(p["sourceRefs"][0]["documentHash"], asset["source"]["documentHash"])

        # 3. Asset route returns a PNG whose size matches the crop region
        asset_res = browser.request("GET", f"/api/worksheets/{ws['id']}/problems/{p['id']}/assets/{asset['id']}.png")
        self.assertEqual(asset_res.status, 200)
        self.assertEqual(asset_res.headers.get("Content-Type"), "image/png")
        self.assertEqual(asset_res.headers.get("Cache-Control"), "private, max-age=3600")
        self.assertEqual(asset_res.headers.get("X-Content-Type-Options"), "nosniff")

        expected_crop = crop_png(stored_png, (0.1, 0.2, 0.6, 0.7))
        self.assertEqual(asset_res.body, expected_crop)
        with Image.open(io.BytesIO(asset_res.body)) as img, Image.open(io.BytesIO(expected_crop)) as exp_img:
            self.assertEqual(img.size, exp_img.size)
        self.assertEqual(asset["contentHash"], "sha256:" + hashlib.sha256(expected_crop).hexdigest())

        # 4. Unknown asset ID or problem ID returns 404
        unknown_asset = browser.request(
            "GET", f"/api/worksheets/{ws['id']}/problems/{p['id']}/assets/nonexistent.png"
        )
        self.assertEqual(unknown_asset.status, 404)
        unknown_problem = browser.request(
            "GET", f"/api/worksheets/{ws['id']}/problems/nonexistent/assets/{asset['id']}.png"
        )
        self.assertEqual(unknown_problem.status, 404)

    def test_detect_failure_transcribes_without_labels(self):
        generator = StubFigureGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        stored_png = _make_png(200, 200)
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=stored_png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        with patch(
            "server.figures.detect_figures",
            side_effect=APIError(503, "figure_detection_unavailable", "GPU worker unavailable"),
        ):
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            self.assertEqual(res.status, 202)
            resp = browser.events(res.data["jobId"])
            try:
                events = terminal(resp)
            finally:
                resp.close()

        self.assertEqual(events[-1]["state"], "completed")

        # Stub receives clean PNG without labels
        self.assertEqual(len(generator.calls), 1)
        call = generator.calls[0]
        self.assertIsNone(call["figure_labels"])
        self.assertEqual(call["image_png"], stored_png)

        # Transcribed problem has no assets
        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        p = ws_after["problems"][0]
        self.assertEqual(len(p["assets"]), 0)

    def test_multiple_figures_ordered_by_label_number(self):
        canned = [
            {
                "number": "1",
                "text": "두 그림을 비교하시오.",
                "choices": [],
                "figures": ["그림2", "그림1"],
                "needs_figure": True,
                "figure_note": "",
            }
        ]
        generator = StubFigureGenerator(canned=canned)
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        ws = browser.worksheet()
        stored_png = _make_png(200, 200)
        ws = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=stored_png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        ).data

        box1 = FigureBox(label="image", score=0.9, crop=(0.1, 0.1, 0.4, 0.4))
        box2 = FigureBox(label="chart", score=0.85, crop=(0.5, 0.5, 0.8, 0.8))

        with patch("server.figures.detect_figures", return_value=[[box1, box2]]):
            res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]})
            self.assertEqual(res.status, 202)
            resp = browser.events(res.data["jobId"])
            try:
                events = terminal(resp)
            finally:
                resp.close()

        self.assertEqual(events[-1]["state"], "completed")

        ws_after = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        p = ws_after["problems"][0]
        self.assertEqual(len(p["assets"]), 2)

        # Assets ordered by label number: 그림1 first, 그림2 second
        a1, a2 = p["assets"][0], p["assets"][1]
        self.assertEqual(a1["source"]["crop"], [0.1, 0.1, 0.4, 0.4])
        self.assertEqual(a2["source"]["crop"], [0.5, 0.5, 0.8, 0.8])

        # Both assets are retrievable
        res1 = browser.request("GET", f"/api/worksheets/{ws['id']}/problems/{p['id']}/assets/{a1['id']}.png")
        self.assertEqual(res1.status, 200)
        self.assertEqual(res1.body, crop_png(stored_png, (0.1, 0.1, 0.4, 0.4)))

        res2 = browser.request("GET", f"/api/worksheets/{ws['id']}/problems/{p['id']}/assets/{a2['id']}.png")
        self.assertEqual(res2.status, 200)
        self.assertEqual(res2.body, crop_png(stored_png, (0.5, 0.5, 0.8, 0.8)))


if __name__ == "__main__":
    unittest.main()
