"""End-to-end journey test walking a teacher's whole workflow through the real server."""

from __future__ import annotations

import io
import re
import unittest
import zipfile
from unittest.mock import patch

from PIL import Image

from server.figures import FigureBox
from server.harness import GenerationInput
from server.models import Solution, User
from server.testing import RunningServer, draft, terminal

IMAGE_XOBJECT = re.compile(rb"/Subtype\s*/Image")


def _make_scanned_png(width: int = 200, height: int = 200) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class StubJourneyGenerator:
    def __init__(self) -> None:
        self.requests: list[GenerationInput] = []

    def transcribe(
        self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None
    ) -> list[dict]:
        return [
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
                "figures": ["그림1"],
                "needs_figure": True,
                "figure_note": "직각삼각형 그림",
                "figure_facts": ["$AB=13$", "$\\angle C=90^\\circ$"],
            },
        ]

    def generate(self, user: User, request: GenerationInput) -> Solution:
        self.requests.append(request)
        return draft()


class JourneyTests(unittest.TestCase):
    def test_teacher_whole_journey(self) -> None:
        generator = StubJourneyGenerator()
        running = RunningServer(generator)
        self.addCleanup(running.close)
        browser = running.browser

        # 1. session has the local teacher and capabilities
        session_res = browser.request("GET", "/api/session")
        self.assertEqual(session_res.status, 200)
        self.assertIsNotNone(session_res.data.get("user"))
        capabilities = session_res.data.get("capabilities", {})
        self.assertTrue(capabilities.get("generation"))
        self.assertTrue(capabilities.get("extraction"))

        # 2. create worksheet -> upload scanned PNG -> 1 placeholder problem with blank text
        ws_res = browser.request("POST", "/api/worksheets", {"title": "Teacher Journey Worksheet"})
        self.assertEqual(ws_res.status, 201)
        ws = ws_res.data

        scanned_png = _make_scanned_png()
        upload_res = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/source",
            raw=scanned_png,
            headers={"Content-Type": "image/png", "X-File-Name": "page.png"},
        )
        self.assertEqual(upload_res.status, 200)
        ws = upload_res.data
        self.assertEqual(len(ws["problems"]), 1)
        self.assertEqual(ws["problems"][0]["text"], "")
        self.assertFalse(ws["problems"][0]["confirmed"])

        # 3. transcribe job with detected figure box -> 2 problems (plain with choices, needsFigure with asset & facts)
        box = FigureBox(label="image", score=0.95, crop=(0.1, 0.2, 0.6, 0.7))
        with patch("server.figures.detect_figures", return_value=[[box]]):
            transcribe_res = browser.request(
                "POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": ws["revision"]}
            )
            self.assertEqual(transcribe_res.status, 202)
            resp = browser.events(transcribe_res.data["jobId"])
            try:
                events = terminal(resp)
            finally:
                resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(len(ws["problems"]), 2)
        p1, p2 = ws["problems"][0], ws["problems"][1]

        self.assertEqual(p1["number"], "1")
        self.assertIn("다음 식의 값을 구하시오", p1["text"])
        self.assertIn("① $1$  ② $2$  ③ $3$  ④ $4$  ⑤ $5$", p1["text"])
        self.assertFalse(p1["needsFigure"])

        self.assertEqual(p2["number"], "2")
        self.assertTrue(p2["needsFigure"])
        self.assertEqual(len(p2["assets"]), 1)
        self.assertEqual(p2["figureFacts"], ["$AB=13$", "$\\angle C=90^\\circ$"])
        self.assertFalse(p2["figureFactsConfirmed"])

        # 4. GET the asset image route -> 200 image/png
        asset_id = p2["assets"][0]["id"]
        asset_res = browser.request("GET", f"/api/worksheets/{ws['id']}/problems/{p2['id']}/assets/{asset_id}.png")
        self.assertEqual(asset_res.status, 200)
        self.assertEqual(asset_res.headers.get("Content-Type"), "image/png")
        self.assertGreater(len(asset_res.body), 0)

        # 5. PATCH: confirm both problems, set audience m3s1 and frame mistakes, confirm figure facts
        ws["problems"][0]["confirmed"] = True
        ws["problems"][1]["confirmed"] = True
        ws["problems"][1]["figureFactsConfirmed"] = True
        ws["audience"] = "m3s1"
        ws["frame"] = "mistakes"
        patch_res = browser.request(
            "PATCH",
            f"/api/worksheets/{ws['id']}",
            {"revision": ws["revision"], "audience": "m3s1", "frame": "mistakes", "problems": ws["problems"]},
        )
        self.assertEqual(patch_res.status, 200)
        ws = patch_res.data
        self.assertEqual(ws["audience"], "m3s1")
        self.assertEqual(ws["frame"], "mistakes")
        self.assertTrue(ws["problems"][0]["confirmed"])
        self.assertTrue(ws["problems"][1]["confirmed"])
        self.assertTrue(ws["problems"][1]["figureFactsConfirmed"])

        # 6. generate job -> solutions produced; generator received facts-confirmed figure problem with figure_png
        gen_res = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/generate",
            {"revision": ws["revision"], "problemIds": [p["id"] for p in ws["problems"]]},
        )
        self.assertEqual(gen_res.status, 202)
        resp = browser.events(gen_res.data["jobId"])
        try:
            events = terminal(resp)
        finally:
            resp.close()

        self.assertEqual(events[-1]["state"], "completed")
        ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertIsNotNone(ws["problems"][0]["solution"])
        self.assertIsNotNone(ws["problems"][1]["solution"])

        self.assertEqual(len(generator.requests), 2)
        fig_req = next(r for r in generator.requests if r.problem.id == p2["id"])
        self.assertIsNotNone(fig_req.figure_png)
        self.assertTrue(fig_req.problem.figureFactsConfirmed)

        # 7. Edit: change step body, approve both solutions, check revision history
        ws["problems"][0]["solution"]["steps"][0]["body"] = "풀이 과정을 상세히 정리합니다."
        edit_res = browser.request(
            "PATCH", f"/api/worksheets/{ws['id']}", {"revision": ws["revision"], "problems": ws["problems"]}
        )
        self.assertEqual(edit_res.status, 200)
        ws = edit_res.data
        self.assertEqual(ws["problems"][0]["solution"]["steps"][0]["body"], "풀이 과정을 상세히 정리합니다.")

        ws["problems"][0]["solution"]["status"] = "approved"
        ws["problems"][1]["solution"]["status"] = "approved"
        approve_res = browser.request(
            "PATCH", f"/api/worksheets/{ws['id']}", {"revision": ws["revision"], "problems": ws["problems"]}
        )
        self.assertEqual(approve_res.status, 200)
        ws = approve_res.data
        self.assertEqual(ws["problems"][0]["solution"]["status"], "approved")
        self.assertEqual(ws["problems"][1]["solution"]["status"], "approved")

        versions_res = browser.request("GET", f"/api/worksheets/{ws['id']}/versions")
        self.assertEqual(versions_res.status, 200)
        versions = versions_res.data["versions"]
        self.assertGreaterEqual(len(versions), 2)
        self.assertEqual(versions[0]["approvedCount"], 2)

        # 8. preview.pdf (POST) -> application/pdf starting %PDF
        preview_res = browser.request(
            "POST",
            f"/api/worksheets/{ws['id']}/preview.pdf",
            {"title": ws["title"], "frame": ws["frame"], "problems": ws["problems"]},
        )
        self.assertEqual(preview_res.status, 200)
        self.assertEqual(preview_res.headers.get("Content-Type"), "application/pdf")
        self.assertTrue(preview_res.body.startswith(b"%PDF"))

        # 9. exports: PDF / DOCX / HWPX for teacher and student editions
        for edition in ("teacher", "student"):
            pdf_res = browser.request("GET", f"/api/worksheets/{ws['id']}/export.pdf?edition={edition}")
            self.assertEqual(pdf_res.status, 200)
            self.assertEqual(pdf_res.headers.get("Content-Type"), "application/pdf")
            self.assertTrue(pdf_res.body.startswith(b"%PDF"))
            self.assertRegex(pdf_res.body, IMAGE_XOBJECT)

            docx_res = browser.request("GET", f"/api/worksheets/{ws['id']}/export.docx?edition={edition}")
            self.assertEqual(docx_res.status, 200)
            self.assertEqual(
                docx_res.headers.get("Content-Type"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
            with zipfile.ZipFile(io.BytesIO(docx_res.body)) as pkg:
                self.assertTrue(any(name.startswith("word/media/") for name in pkg.namelist()))

            hwpx_res = browser.request("GET", f"/api/worksheets/{ws['id']}/export.hwpx?edition={edition}")
            self.assertEqual(hwpx_res.status, 200)
            self.assertEqual(hwpx_res.headers.get("Content-Type"), "application/hwp+zip")
            self.assertTrue(hwpx_res.body.startswith(b"PK"))

        # 10. account export ZIP contains worksheet; delete worksheet -> 404
        acct_res = browser.request("GET", "/api/account/export")
        self.assertEqual(acct_res.status, 200)
        self.assertEqual(acct_res.headers.get("Content-Type"), "application/zip")
        with zipfile.ZipFile(io.BytesIO(acct_res.body)) as zf:
            self.assertIn(f"worksheets/{ws['id']}.json", zf.namelist())

        del_res = browser.request("DELETE", f"/api/worksheets/{ws['id']}")
        self.assertEqual(del_res.status, 200)

        get_res = browser.request("GET", f"/api/worksheets/{ws['id']}")
        self.assertEqual(get_res.status, 404)
