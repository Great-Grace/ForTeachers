"""Regression tests for security review hardening findings 1-5 and 7."""

from __future__ import annotations

import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
from pydantic import ValidationError

from server.config import Config
from server.figures import (
    DETECTION_SEMAPHORE,
    crop_many,
    crop_png,
)
from server.harness import GenerationInput, LiveHarness
from server.models import (
    APIError,
    Problem,
    Solution,
    User,
    Worksheet,
)
from server.stage_contracts import (
    Asset,
    Choice,
    Passage,
    ProblemContent,
    SourceRef,
    TextBlock,
)
from server.testing import (
    ControlledGenerator,
    RunningServer,
    terminal,
)


def _make_png(width: int = 20, height: int = 20) -> bytes:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _dummy_source_ref(source_id: str = "src-1", page: int = 1) -> SourceRef:
    return SourceRef(
        sourceId=source_id,
        documentHash="sha256:" + "a" * 64,
        page=page,
        crop=(0.1, 0.1, 0.5, 0.5),
    )


def _setup_transcribe_pages(
    running: RunningServer,
    worksheet_id: str,
    page_numbers: list[int],
) -> None:
    upload_id = f"upload-{worksheet_id}"
    png_bytes = _make_png()
    with running.app.db.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO uploads VALUES (?,?,?,?)",
            (upload_id, worksheet_id, "image/png", png_bytes),
        )
        db.execute(
            "UPDATE worksheets SET upload_id=? WHERE id=?",
            (upload_id, worksheet_id),
        )
        for num in page_numbers:
            db.execute(
                "INSERT OR REPLACE INTO pages VALUES (?,?,?)",
                (upload_id, num, png_bytes),
            )
        row = db.execute("SELECT document FROM worksheets WHERE id=?", (worksheet_id,)).fetchone()
        ws = Worksheet.model_validate_json(row["document"])
        problems = [
            Problem(
                id=f"prob-page-{num}",
                number=str(num),
                text="",
                page=num,
                confirmed=False,
            )
            for num in page_numbers
        ]
        updated = ws.model_copy(update={"problems": problems, "revision": ws.revision + 1})
        db.execute(
            "UPDATE worksheets SET document=? WHERE id=?",
            (updated.model_dump_json(), worksheet_id),
        )


class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.running: RunningServer | None = None
        detect = mock.patch("server.figures.detect_figures", side_effect=lambda pages, *a, **k: [[] for _ in pages])
        detect.start()
        self.addCleanup(detect.stop)

    def tearDown(self):
        if self.running is not None:
            self.running.close()

    # -------------------------------------------------------------------------
    # Finding 1: TypeError inside transcribe does not trigger retry / double-bill
    # -------------------------------------------------------------------------
    def test_finding_1_transcribe_type_error_single_call_no_fallback_double_bill(self):
        call_count = 0

        class TypeErrorGenerator:
            def transcribe(self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None) -> list[dict]:
                nonlocal call_count
                call_count += 1
                raise TypeError("Deterministic TypeError raised inside transcribe implementation")

        gen = TypeErrorGenerator()
        self.running = RunningServer(gen)
        browser = self.running.browser

        ws = browser.worksheet()
        _setup_transcribe_pages(self.running, ws["id"], [1])
        latest_ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": latest_ws["revision"]})
        self.assertEqual(res.status, 202)
        job_id = res.data["jobId"]

        stream = browser.events(job_id)
        try:
            events = terminal(stream)
        finally:
            stream.close()

        # Job fails on page 1, but transcribe was called exactly ONCE (no fallback retry)
        self.assertEqual(call_count, 1)
        self.assertEqual(events[-1]["state"], "failed")

    def test_finding_1_transcribe_without_figure_labels_parameter_called_correctly(self):
        called_args = []

        class LegacySignatureGenerator:
            def transcribe(self, user: User, image_png: bytes, key: str) -> list[dict]:
                called_args.append((user, key))
                return [{"number": "1", "text": "transcribed problem text"}]

        gen = LegacySignatureGenerator()
        self.running = RunningServer(gen)
        browser = self.running.browser

        ws = browser.worksheet()
        _setup_transcribe_pages(self.running, ws["id"], [1])
        latest_ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": latest_ws["revision"]})
        self.assertEqual(res.status, 202)
        job_id = res.data["jobId"]

        stream = browser.events(job_id)
        try:
            events = terminal(stream)
        finally:
            stream.close()

        self.assertEqual(len(called_args), 1)
        self.assertEqual(events[-1]["state"], "completed")

    # -------------------------------------------------------------------------
    # Finding 2: Budget errors stop the job immediately and propagate message
    # -------------------------------------------------------------------------
    def test_finding_2_transcribe_stops_on_budget_exhausted(self):
        calls = 0

        class BudgetExhaustedGenerator:
            def transcribe(self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None) -> list[dict]:
                nonlocal calls
                calls += 1
                raise APIError(429, "budget_blocked", "이번 달 생성 예산을 모두 사용했어요.")

        gen = BudgetExhaustedGenerator()
        # One page at a time, so "page 2 never starts" is observable (pages are otherwise read together)
        self.running = RunningServer(gen, read_workers=1)
        browser = self.running.browser

        ws = browser.worksheet()
        _setup_transcribe_pages(self.running, ws["id"], [1, 2])
        latest_ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": latest_ws["revision"]})
        self.assertEqual(res.status, 202)
        job_id = res.data["jobId"]

        stream = browser.events(job_id)
        try:
            events = terminal(stream)
        finally:
            stream.close()

        # Job stopped immediately on page 1 without continuing to page 2
        self.assertEqual(calls, 1)
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual(events[-1]["message"], "이번 달 생성 예산을 모두 사용했어요.")

    def test_finding_2_generate_stops_on_budget_blocked(self):
        calls = 0

        class BudgetBlockedGenerator:
            def generate(self, user: User, req: GenerationInput) -> Solution:
                nonlocal calls
                calls += 1
                raise APIError(429, "budget_blocked", "이번 달 생성 예산을 모두 사용했어요.")

        gen = BudgetBlockedGenerator()
        self.running = RunningServer(gen)
        browser = self.running.browser

        ws = browser.source(browser.worksheet(), b"1. x=1\n2. y=2")
        for p in ws["problems"]:
            p["confirmed"] = True
        patched = browser.patch(ws).data

        res = browser.request(
            "POST",
            f"/api/worksheets/{patched['id']}/generate",
            {"revision": patched["revision"], "problemIds": [p["id"] for p in patched["problems"]]},
        )
        self.assertEqual(res.status, 202)
        job_id = res.data["jobId"]

        stream = browser.events(job_id)
        try:
            events = terminal(stream)
        finally:
            stream.close()

        # Stopped after first problem hit budget error
        self.assertEqual(calls, 1)
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual(events[-1]["message"], "이번 달 생성 예산을 모두 사용했어요.")

    # -------------------------------------------------------------------------
    # Finding 3: Non-APIError on one transcribed page does not abort remaining
    # -------------------------------------------------------------------------
    def test_finding_3_transcribe_non_api_error_on_one_page_continues_others(self):
        attempted_pages = []

        class FlakyTranscribeGenerator:
            def transcribe(self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None) -> list[dict]:
                attempted_pages.append(key)
                if "page-1" in key:
                    raise RuntimeError("Unexpected low-level decoding crash")
                return [{"number": "2", "text": "transcribed page 2 text"}]

        gen = FlakyTranscribeGenerator()
        self.running = RunningServer(gen)
        browser = self.running.browser

        ws = browser.worksheet()
        _setup_transcribe_pages(self.running, ws["id"], [1, 2])
        latest_ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data

        res = browser.request("POST", f"/api/worksheets/{ws['id']}/transcribe", {"revision": latest_ws["revision"]})
        self.assertEqual(res.status, 202)
        job_id = res.data["jobId"]

        stream = browser.events(job_id)
        try:
            events = terminal(stream)
        finally:
            stream.close()

        # Both pages were attempted despite page 1 crashing
        self.assertEqual(len(attempted_pages), 2)
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual(events[-1]["completed"], 2)
        self.assertEqual(events[-1]["message"], "1쪽을 읽지 못했어요. 직접 입력해 주세요.")

        # Page 2 problem was saved
        saved_ws = browser.request("GET", f"/api/worksheets/{ws['id']}").data
        page2_problem = next((p for p in saved_ws["problems"] if p["page"] == 2), None)
        self.assertIsNotNone(page2_problem)
        assert page2_problem is not None
        self.assertIn("transcribed page 2 text", page2_problem["text"])

    # -------------------------------------------------------------------------
    # Finding 4: Limit active jobs per owner to 2
    # -------------------------------------------------------------------------
    def test_finding_4_active_jobs_per_owner_limited_to_2(self):
        gen = ControlledGenerator()
        self.running = RunningServer(gen)
        browser = self.running.browser

        # Ready 3 worksheets
        ws1 = browser.source(browser.worksheet(), b"1. x=1")
        ws1["problems"][0]["confirmed"] = True
        ws1 = browser.patch(ws1).data

        ws2 = browser.source(browser.worksheet(), b"1. x=2")
        ws2["problems"][0]["confirmed"] = True
        ws2 = browser.patch(ws2).data

        ws3 = browser.source(browser.worksheet(), b"1. x=3")
        ws3["problems"][0]["confirmed"] = True
        ws3 = browser.patch(ws3).data

        # Start job 1 (running)
        res1 = browser.request(
            "POST",
            f"/api/worksheets/{ws1['id']}/generate",
            {"revision": ws1["revision"], "problemIds": [ws1["problems"][0]["id"]]},
        )
        self.assertEqual(res1.status, 202)
        self.assertTrue(gen.started.wait(5))

        # Start job 2 (queued/running)
        res2 = browser.request(
            "POST",
            f"/api/worksheets/{ws2['id']}/generate",
            {"revision": ws2["revision"], "problemIds": [ws2["problems"][0]["id"]]},
        )
        self.assertEqual(res2.status, 202)

        # Attempt to start job 3 by the same owner -> 429 too_many_jobs
        res3 = browser.request(
            "POST",
            f"/api/worksheets/{ws3['id']}/generate",
            {"revision": ws3["revision"], "problemIds": [ws3["problems"][0]["id"]]},
        )
        self.assertEqual(res3.status, 429)
        self.assertEqual(res3.data["error"]["code"], "too_many_jobs")
        self.assertEqual(res3.data["error"]["message"], "진행 중인 작업이 끝난 뒤 다시 시도해 주세요.")

        # Release controlled generator so active jobs finish cleanly
        gen.release.set()

    # -------------------------------------------------------------------------
    # Finding 5: ProblemContent list caps
    # -------------------------------------------------------------------------
    def test_finding_5_problem_content_list_caps(self):
        # 1. assets cap (max 12)
        valid_assets = [
            Asset(
                id=f"ast-{i}",
                problemId="prob-1",
                contentHash="sha256:" + "a" * 64,
                mediaType="image/png",
                source=_dummy_source_ref(),
            )
            for i in range(12)
        ]
        pc = ProblemContent(assets=valid_assets)
        self.assertEqual(len(pc.assets), 12)

        overflow_assets = valid_assets + [
            Asset(
                id="ast-13",
                problemId="prob-1",
                contentHash="sha256:" + "a" * 64,
                mediaType="image/png",
                source=_dummy_source_ref(),
            )
        ]
        with self.assertRaises(ValidationError):
            ProblemContent(assets=overflow_assets)

        # 2. sourceRefs cap (max 40)
        valid_refs = [_dummy_source_ref(source_id=f"src-{i}") for i in range(40)]
        pc_refs = ProblemContent(sourceRefs=valid_refs)
        self.assertEqual(len(pc_refs.sourceRefs), 40)
        with self.assertRaises(ValidationError):
            ProblemContent(sourceRefs=valid_refs + [_dummy_source_ref(source_id="src-overflow")])

        # 3. blocks cap (max 200)
        valid_blocks = [TextBlock(id=f"blk-{i}", kind="text", text="x=1") for i in range(200)]
        pc_blocks = ProblemContent(blocks=valid_blocks)
        self.assertEqual(len(pc_blocks.blocks), 200)
        with self.assertRaises(ValidationError):
            ProblemContent(blocks=valid_blocks + [TextBlock(id="blk-201", kind="text", text="x=2")])

        # 4. passages cap (max 20)
        valid_passages = [Passage(id=f"pas-{i}", blockIds=["blk-1"]) for i in range(20)]
        pc_passages = ProblemContent(passages=valid_passages)
        self.assertEqual(len(pc_passages.passages), 20)
        with self.assertRaises(ValidationError):
            ProblemContent(passages=valid_passages + [Passage(id="pas-21", blockIds=["blk-1"])])

        # 5. choices cap (max 10)
        valid_choices = [Choice(id=f"ch-{i}", label=str(i), blockIds=["blk-1"]) for i in range(10)]
        pc_choices = ProblemContent(choices=valid_choices)
        self.assertEqual(len(pc_choices.choices), 10)
        with self.assertRaises(ValidationError):
            ProblemContent(choices=valid_choices + [Choice(id="ch-11", label="11", blockIds=["blk-1"])])

        # 6. curriculum cap (max 20)
        valid_curriculum = [f"curr-{i}" for i in range(20)]
        pc_curr = ProblemContent(curriculum=valid_curriculum)
        self.assertEqual(len(pc_curr.curriculum), 20)
        with self.assertRaises(ValidationError):
            ProblemContent(curriculum=valid_curriculum + ["curr-21"])

    # -------------------------------------------------------------------------
    # Finding 7: LiveHarness temp figure file cleanup inside try/finally
    # -------------------------------------------------------------------------
    def test_finding_7_live_harness_temp_figure_cleaned_up_on_failure(self):
        with tempfile.TemporaryDirectory(prefix="test-harness-") as temp_dir:
            config = Config(data_path=Path(temp_dir))
            tmp_path = config.data_path / "tmp"

            with mock.patch("server.harness.LiveHarness.__init__", return_value=None):
                harness = LiveHarness.__new__(LiveHarness)
                harness.config = config
                harness.pipeline = mock.MagicMock()
                harness.pipeline.generate.side_effect = RuntimeError("Generation exploded")

                user = User(id="teacher-f7", email="f7@example.com")
                prob = Problem(id="p1", number="1", text="solve x+1=2", page=1, confirmed=True)
                req = GenerationInput(
                    problem=prob,
                    key="k1",
                    frame="standard",
                    figure_png=_make_png(),
                )

                with self.assertRaises(RuntimeError):
                    harness.generate(user, req)

                # Temp file must have been unlinked in finally block
                created_pngs = list(tmp_path.glob("*.png")) if tmp_path.exists() else []
                self.assertEqual(created_pngs, [])

    # -------------------------------------------------------------------------
    # Finding 6 & 8: Semaphore & crop_many helpers
    # -------------------------------------------------------------------------
    def test_finding_6_detection_semaphore_bounded_to_1(self):
        self.assertIsInstance(DETECTION_SEMAPHORE, threading.BoundedSemaphore)
        # Verify it can be acquired once and a second non-blocking acquire fails
        acquired1 = DETECTION_SEMAPHORE.acquire(blocking=False)
        self.assertTrue(acquired1)
        try:
            acquired2 = DETECTION_SEMAPHORE.acquire(blocking=False)
            self.assertFalse(acquired2)
        finally:
            DETECTION_SEMAPHORE.release()

    def test_finding_8_crop_many_matches_crop_png(self):
        png = _make_png(100, 100)
        crop1 = (0.1, 0.1, 0.4, 0.4)
        crop2 = (0.5, 0.5, 0.9, 0.9)

        single1 = crop_png(png, crop1)
        single2 = crop_png(png, crop2)

        multi = crop_many(png, [crop1, crop2])
        self.assertEqual(len(multi), 2)
        self.assertEqual(multi[0], single1)
        self.assertEqual(multi[1], single2)


if __name__ == "__main__":
    unittest.main()


class ContentSecurityPolicyTests(unittest.TestCase):
    def test_the_page_gets_a_same_origin_policy_and_the_api_does_not(self):
        from server.testing import RunningServer
        running = RunningServer()
        self.addCleanup(running.close)
        browser = running.browser
        page = browser.request("GET", "/")
        policy = page.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn("blob:", policy)  # figure SVGs, the PDF preview and downloads are made in the page
        self.assertNotIn("Content-Security-Policy", browser.request("GET", "/api/session").headers)


class Finding9FormulaInjectionTests(unittest.TestCase):
    """A teacher's formula reaches the PDF and Word exports through Pandoc. It must never leave its math span: raw
    Typst would read any file under the compile root into the teacher's own PDF (2026-11-07 audit)."""

    PAYLOAD = '1$ `#read("server/pyproject.toml")`{=typst} $1'

    def test_formulas_that_could_close_the_math_span_are_not_converted(self):
        from server.pandoc_math import batch_omml, batch_typst, convertible, pandoc
        self.assertFalse(convertible(self.PAYLOAD))
        self.assertFalse(convertible("a $ b"))
        self.assertFalse(convertible("a \\\\$ b"))  # an escaped backslash leaves the $ bare
        self.assertFalse(convertible("`x`"))
        self.assertTrue(convertible("\\$5"))
        self.assertTrue(convertible("x^2+1"))
        if pandoc() is None:
            self.skipTest("pandoc not installed")
        typst = batch_typst([self.PAYLOAD, "1$ <b>x</b> $1", r"a\;b", "\\$5", "x^2+1"])
        self.assertIsNone(typst[0])
        self.assertIsNone(typst[1])
        self.assertEqual(typst[2], "a #h(0em) b")  # Pandoc's own spacing call stays
        self.assertEqual(typst[3], "\\$5")
        self.assertEqual(typst[4], "x^2 + 1")
        omml = batch_omml([self.PAYLOAD, '1$ `<w:r><w:t>INJECTED</w:t></w:r>`{=openxml} $1', "x^2+1"])
        self.assertIsNone(omml[0])
        self.assertIsNone(omml[1])
        self.assertIn("<m:oMath>", omml[2] or "")

    def test_the_pdf_never_prints_a_server_file(self):
        from server.pdf_export import build_pdf
        from server.tests.test_docx_export import golden_worksheet
        from server.tests.test_pdf_export import pdf_text
        worksheet = golden_worksheet("standard", 1)
        problem = worksheet.problems[0]
        solution = problem.solution.model_copy(update={
            "steps": [step.model_copy(update={"latex": self.PAYLOAD}) for step in problem.solution.steps],
            "document": [block.model_copy(update={"latex": self.PAYLOAD}) if block.kind == "step" else block
                         for block in problem.solution.document],
            "finalAnswer": self.PAYLOAD,
        })
        worksheet = worksheet.model_copy(update={"problems": [problem.model_copy(update={"solution": solution})]})
        text = "".join(pdf_text(build_pdf(worksheet, "teacher")))
        self.assertNotIn("forteachers-server", text)  # the first line of server/pyproject.toml
        self.assertNotIn("requires-python", text)
