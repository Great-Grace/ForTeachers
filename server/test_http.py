"""HTTP contract tests against an ephemeral socket and temporary SQLite."""

import io
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server.models import Worksheet
from server.testing import RunningServer


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.browser = self.running.browser

    def test_session_is_the_local_teacher(self):
        # When
        response = self.browser.request("GET", "/api/session")
        # Then
        self.assertEqual(response.data["user"], {"id": "local", "email": "local"})

    def test_worksheet_that_does_not_exist(self):
        # When
        results = [self.browser.request("GET", f"/api/worksheets/{'0' * 32}{suffix}") for suffix in ("", "/source", "/pages/1")]
        # Then
        self.assertEqual([result.status for result in results], [404, 404, 404])
        self.assertEqual(self.browser.request("GET", "/api/worksheets").data["worksheets"], [])

    def test_source_when_numbered_text_uploaded(self):
        # Given
        worksheet = self.browser.worksheet()
        original = b"2. First\ncontinued\n9) Second"
        # When
        uploaded = self.browser.source(worksheet, original)
        # Then
        self.assertEqual([(p["number"], p["text"]) for p in uploaded["problems"]],
                         [("2", "First\ncontinued"), ("9", "Second")])
        self.assertTrue(all(not p["confirmed"] for p in uploaded["problems"]))
        self.assertEqual(self.browser.request("GET", uploaded["source"]["url"]).body, original)

    def test_upload_when_signature_disagrees_with_type(self):
        # Given
        worksheet = self.browser.worksheet()
        # When
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/source",
                                        raw=b"pretend PDF", headers={"Content-Type": "application/pdf", "X-File-Name": "a.pdf"})
        # Then
        self.assertEqual(response.status, 415)
        self.assertIsNone(self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data["source"])

    def test_source_when_pdf_has_selectable_and_blank_pages(self):
        # Given
        from reportlab.pdfgen import canvas
        output = io.BytesIO()
        document = canvas.Canvas(output, pagesize=(300, 400))
        document.drawString(20, 350, "3. First")
        document.drawString(20, 320, "4. Second")
        document.showPage()
        document.showPage()
        document.save()
        worksheet = self.browser.worksheet()
        # When
        uploaded = self.browser.source(worksheet, output.getvalue(), "application/pdf")
        # Then
        self.assertEqual(uploaded["source"]["pageCount"], 2)
        # every page waits to be read from its image; the text layer's numbers stay as the reader's hint
        self.assertEqual([(p["number"], p["page"], p["text"]) for p in uploaded["problems"]],
                         [("3", 1, ""), ("4", 1, ""), ("1", 2, "")])
        self.assertEqual(uploaded["source"]["unreadable"], "layer")
        preview = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/pages/2")
        self.assertEqual(preview.status, 200)
        self.assertTrue(preview.body.startswith(b"\x89PNG"))

    def test_source_when_image_requires_unconfigured_recognition(self):
        # Given
        from PIL import Image
        output = io.BytesIO()
        with Image.new("RGB", (20, 20), "white") as image:
            image.save(output, format="PNG")
        # When
        uploaded = self.browser.source(self.browser.worksheet(), output.getvalue(), "image/png")
        # Then
        self.assertEqual(uploaded["problems"][0]["text"], "")
        self.assertFalse(uploaded["problems"][0]["confirmed"])
        self.assertEqual(uploaded["source"]["kind"], "image")

    def test_patch_when_two_writes_share_revision(self):
        # Given
        worksheet = self.browser.worksheet()
        # When
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(lambda _: self.browser.patch(worksheet), range(2)))
        # Then
        self.assertEqual(sorted(r.status for r in responses), [200, 409])

    def test_mutation_when_origin_is_cross_site(self):
        # Given
        browser = self.browser
        # When
        response = browser.request("POST", "/api/worksheets", {"title": "forged"}, headers={"Origin": "https://evil.example"})
        # Then
        self.assertEqual(response.status, 403)

    def test_generate_when_key_missing(self):
        # Given
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            running = RunningServer(provider="anthropic")
        self.addCleanup(running.close)
        worksheet = running.browser.source(running.browser.worksheet(), b"x=2")
        # When
        result = running.browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                         {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        # Then
        self.assertEqual(result.status, 503)
        self.assertFalse(running.browser.request("GET", "/api/session").data["capabilities"]["generation"])
        self.assertIsNone(running.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data["jobId"])

    def test_crop_and_asset_roundtrip_when_problem_patched(self):
        # Given
        worksheet = self.browser.source(self.browser.worksheet(), b"1. x=2")
        problem = dict(worksheet["problems"][0])
        crop = [0.1, 0.2, 0.8, 0.9]
        problem["crop"] = crop
        worksheet["problems"] = [problem]
        # When
        patched = self.browser.patch(worksheet)
        # Then
        self.assertEqual(patched.status, 200)
        self.assertEqual(patched.data["problems"][0]["crop"], crop)
        reloaded = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}")
        self.assertEqual(reloaded.data["problems"][0]["crop"], crop)

    def test_patch_when_crop_inverted(self):
        # Given
        worksheet = self.browser.source(self.browser.worksheet(), b"1. x=2")
        problem = dict(worksheet["problems"][0])
        problem["crop"] = [0.8, 0.9, 0.1, 0.2]
        worksheet["problems"] = [problem]
        # When
        patched = self.browser.patch(worksheet)
        # Then
        self.assertEqual(patched.status, 422)

    def test_versions_when_saved_twice(self):
        # Given
        worksheet = self.browser.worksheet()
        worksheet["title"] = "V2"
        v2 = self.browser.patch(worksheet).data
        worksheet["revision"] = v2["revision"]
        worksheet["title"] = "V3"
        _v3 = self.browser.patch(worksheet).data
        # When
        response = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions")
        # Then
        self.assertEqual(response.status, 200)
        versions = response.data["versions"]
        self.assertEqual([v["revision"] for v in versions], [3, 2, 1])
        self.assertEqual([v["problemCount"] for v in versions], [0, 0, 0])
        self.assertEqual([v["approvedCount"] for v in versions], [0, 0, 0])

    def test_restore_when_valid_from_revision(self):
        # Given
        worksheet = self.browser.worksheet()
        worksheet = self.browser.source(worksheet, b"1. x=2")
        worksheet["title"] = "Updated"
        v3 = self.browser.patch(worksheet).data
        # When
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/restore",
                                        {"revision": v3["revision"], "fromRevision": 1})
        # Then
        self.assertEqual(response.status, 200)
        self.assertEqual(response.data["revision"], 4)
        self.assertEqual(response.data["title"], "Worksheet")
        self.assertEqual(response.data["problems"], [])
        reloaded = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}")
        self.assertEqual(reloaded.data["revision"], 4)
        self.assertEqual(reloaded.data["title"], "Worksheet")
        self.assertEqual(reloaded.data["problems"], [])

    def test_restore_brings_back_the_audience_its_explanations_were_made_for(self):
        # Given: the teacher chose 중1-1, then switched the worksheet to 고1-1
        worksheet = self.browser.worksheet()
        worksheet["audience"] = "m1s1"
        chosen = self.browser.patch(worksheet).data
        changed = self.browser.patch(dict(chosen, audience="h1s1")).data
        # When: the version made for 중1-1 is restored
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/restore",
                                        {"revision": changed["revision"], "fromRevision": chosen["revision"]})
        # Then: its audience comes back with its problems and frame
        self.assertEqual(response.status, 200, response.data)
        self.assertEqual(response.data["audience"], "m1s1")
        reloaded = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual(reloaded["audience"], "m1s1")

    def test_a_course_audience_from_before_grade_audiences_reads_as_its_semester(self):
        # Given: a page still open from before ADR-006 amendment 3 saves the course id 미적분Ⅰ
        worksheet = self.browser.worksheet()
        # When
        saved = self.browser.patch(dict(worksheet, audience="calculus1"))
        # Then: it is stored and returned as 고2-2, and a saved 기하 worksheet reads as 고3·수능
        self.assertEqual(saved.status, 200, saved.data)
        self.assertEqual(saved.data["audience"], "h2s2")
        self.assertEqual(Worksheet.model_validate_json(json.dumps(dict(saved.data, audience="geometry"))).audience, "h3")

    def test_restore_when_stale_revision(self):
        # Given
        worksheet = self.browser.worksheet()
        worksheet["title"] = "Next"
        _ = self.browser.patch(worksheet)
        # When
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/restore",
                                        {"revision": 1, "fromRevision": 1})
        # Then
        self.assertEqual(response.status, 409)
        self.assertEqual(response.data["error"]["code"], "revision_conflict")

    def test_restore_when_missing_from_revision(self):
        # Given
        worksheet = self.browser.worksheet()
        # When
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/restore",
                                        {"revision": 1, "fromRevision": 999})
        # Then
        self.assertEqual(response.status, 404)
        self.assertEqual(response.data["error"]["code"], "not_found")

