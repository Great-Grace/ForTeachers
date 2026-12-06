"""HTTP endpoint for PDF preview without persisting or requiring approval."""

import io
import unittest

import pypdfium2 as pdfium

from server.testing import RunningServer


def pdf_text(data: bytes) -> list[str]:
    pdf = pdfium.PdfDocument(io.BytesIO(data))
    return [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]


class PdfPreviewTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.browser = self.running.browser

    def test_preview_returns_pdf(self):
        # Given: a worksheet with source text
        ws = self.browser.source(self.browser.worksheet(), b"x-2=0")
        payload = {"title": ws["title"], "frame": ws["frame"], "problems": ws["problems"]}
        # When: requesting preview without prior approval or saving
        reply = self.browser.request("POST", f"/api/worksheets/{ws['id']}/preview.pdf", payload)
        # Then: inline PDF is returned
        self.assertEqual(reply.status, 200)
        self.assertEqual(reply.headers.get("Content-Type"), "application/pdf")
        self.assertTrue(reply.headers.get("Content-Disposition", "").startswith("inline"))
        self.assertTrue(reply.body.startswith(b"%PDF"))

    def test_preview_uses_unsaved_title_without_persisting(self):
        # Given: an unsaved title in preview payload
        ws = self.browser.source(self.browser.worksheet(), b"x-2=0")
        original_title = ws["title"]
        original_revision = ws["revision"]
        unsaved_title = "임시 미저장 제목"
        payload = {"title": unsaved_title, "frame": ws["frame"], "problems": ws["problems"]}
        # When: requesting preview
        reply = self.browser.request("POST", f"/api/worksheets/{ws['id']}/preview.pdf", payload)
        # Then: PDF reflects the unsaved title, but GET worksheet remains unchanged
        self.assertEqual(reply.status, 200)
        pages = pdf_text(reply.body)
        self.assertIn(unsaved_title, pages[0])
        saved = self.browser.request("GET", f"/api/worksheets/{ws['id']}").data
        self.assertEqual(saved["title"], original_title)
        self.assertEqual(saved["revision"], original_revision)

    def test_preview_invalid_edition_returns_422(self):
        # Given: a worksheet
        ws = self.browser.source(self.browser.worksheet(), b"x-2=0")
        payload = {"title": ws["title"], "frame": ws["frame"], "problems": ws["problems"]}
        # When: requesting preview with an invalid edition
        reply = self.browser.request("POST", f"/api/worksheets/{ws['id']}/preview.pdf?edition=bogus", payload)
        # Then
        self.assertEqual(reply.status, 422)

    def test_export_with_one_approved_problem_marks_the_rest_and_zero_approved_is_refused(self):
        # Given: two problems; the teacher writes and approves an explanation for the first only (the screen's own
        # rule: at least one approved problem makes a file, the rest print as 해설 없음)
        ws = self.browser.source(self.browser.worksheet(), "1. x-2=0의 해를 구하시오.\n\n2. x+1=0의 해를 구하시오.\n".encode())
        for problem in ws["problems"]:
            problem["confirmed"] = True
        ws = self.browser.patch(ws).data
        refused = self.browser.request("GET", f"/api/worksheets/{ws['id']}/export.pdf")
        self.assertEqual(refused.status, 409)
        self.assertEqual(refused.data["error"]["code"], "not_exportable")
        ws["problems"][0]["solution"] = {
            "title": "일차방정식", "summary": "", "finalAnswer": "x = 2", "status": "approved", "checks": [],
            "acknowledgedChecks": [], "steps": [{"id": "s1", "heading": "2를 더한다", "body": "양변에 2를 더해요.", "latex": "x=2"}],
        }
        saved = self.browser.patch(ws)
        self.assertEqual(saved.status, 200, saved.data)
        # When
        reply = self.browser.request("GET", f"/api/worksheets/{ws['id']}/export.pdf")
        # Then
        self.assertEqual(reply.status, 200, reply.data if reply.status != 200 else "")
        text = "".join(pdf_text(reply.body))
        self.assertIn("양변에 2를 더해요.", text)  # the approved explanation prints
        self.assertEqual(text.count("해설 없음"), 1)
        self.assertNotIn("승인 전 미리보기", text)

    def test_preview_of_a_worksheet_that_does_not_exist_returns_404(self):
        # Given: a preview body for a worksheet id nothing has
        ws = self.browser.source(self.browser.worksheet(), b"x-2=0")
        payload = {"title": ws["title"], "frame": ws["frame"], "problems": ws["problems"]}
        # When
        reply = self.browser.request("POST", f"/api/worksheets/{'0' * 32}/preview.pdf", payload)
        # Then
        self.assertEqual(reply.status, 404)


if __name__ == "__main__":
    unittest.main()
