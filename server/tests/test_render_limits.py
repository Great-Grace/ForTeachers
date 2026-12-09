"""Tests for render concurrency limits, Typst subprocess timeout, and figure cropping."""

from __future__ import annotations

import io
import signal
import sys
import unittest
from unittest.mock import patch

from PIL import Image

import server.app
from server import typst_worker
from server.app import _figure_loader
from server.export_document import Figure, worksheet_items
from server.figures import crop_many
from server.models import APIError, Asset, Problem, Solution, Source, SourceRef, Step, Worksheet
from server.pdf_export import RENDER_FAILED, build_pdf
from server.testing import RunningServer
from server.tests.test_docx_export import golden_worksheet
from server.worksheets import save


class RenderLimitsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.browser = self.running.browser

    def test_semaphore_busy_returns_429(self) -> None:
        ws = self.browser.worksheet()
        ws_id = ws["id"]
        with patch.object(server.app.RENDER_SEMAPHORE, "acquire", return_value=False):
            # 1. Export route
            res_export = self.browser.request("GET", f"/api/worksheets/{ws_id}/export.pdf")
            self.assertEqual(res_export.status, 429)
            self.assertEqual(res_export.data["error"]["code"], "render_busy")
            self.assertIn("다른 문서를 만드는 중이에요", res_export.data["error"]["message"])

            # 2. Preview route
            preview_body = {
                "title": "미리보기",
                "frame": "standard",
                "problems": [],
            }
            res_preview = self.browser.request("POST", f"/api/worksheets/{ws_id}/preview.pdf", preview_body)
            self.assertEqual(res_preview.status, 429)
            self.assertEqual(res_preview.data["error"]["code"], "render_busy")
            self.assertIn("다른 문서를 만드는 중이에요", res_preview.data["error"]["message"])

    def test_typst_worker_timeout_returns_503(self) -> None:
        ws = Worksheet(
            id="ws-timeout",
            title="타임아웃 테스트",
            revision=1,
            frame="standard",
            problems=[
                Problem(
                    id="p1",
                    number="1",
                    text="문항 1",
                    confirmed=True,
                    solution=Solution(
                        title="해설",
                        summary="요약",
                        steps=[Step(heading="단계", body="설명", latex="x=1")],
                        finalAnswer="1",
                        checks=[],
                        status="approved",
                    ),
                )
            ],
            updatedAt="",
        )
        with patch("server.pdf_export.WORKER_TIMEOUT", 0.000001):
            with self.assertRaises(APIError) as ctx:
                build_pdf(ws, "teacher")
            self.assertEqual(ctx.exception.status, 503)
            self.assertEqual(ctx.exception.code, "render_failed")
            self.assertEqual(ctx.exception.message, RENDER_FAILED["timeout"])
            self.assertIn("문항 수를 줄여", ctx.exception.message)

        sleeper = [sys.executable, "-c", "import time; time.sleep(5)"]
        with (patch("server.typst_worker._worker_command", return_value=sleeper),
              patch("server.pdf_export.WORKER_TIMEOUT", 0.05),
              self.assertRaises(APIError) as ctx):
            build_pdf(ws, "teacher")
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual(ctx.exception.code, "render_failed")

        with patch("server.typst_worker._worker_command", return_value=[sys.executable, "-c", "import sys; sys.exit(1)"]):
            with self.assertRaises(APIError) as ctx:
                build_pdf(ws, "teacher")
            self.assertEqual(ctx.exception.status, 503)
            self.assertEqual(ctx.exception.code, "render_failed")
            self.assertEqual(ctx.exception.message, RENDER_FAILED["failed"])

    def test_render_failure_message_follows_the_reason(self) -> None:
        """Only a compile that ran out of time tells the teacher to send fewer problems (QA 2026-11-24: a scanned
        sheet failed for its figures' size and the message sent the teacher to cut problems three times)."""
        ws = golden_worksheet("standard", 1)
        child = "import os, signal, sys; sys.stderr.write('first line\\nlast line\\n'); sys.stderr.flush(); "
        cases = {
            "timeout": child + "os.kill(os.getpid(), signal.SIGXCPU)",  # the CPU limit is time
            "resources": child + "os.kill(os.getpid(), signal.SIGKILL)",  # what the OOM killer sends
            "failed": child + "sys.exit(1)",
        }
        for reason, code in cases.items():
            with (self.subTest(reason),
                  patch("server.typst_worker._worker_command", return_value=[sys.executable, "-c", code]),
                  self.assertLogs("server.pdf_export", "WARNING") as logs,
                  self.assertRaises(APIError) as ctx):
                build_pdf(ws, "teacher")
            self.assertEqual((ctx.exception.status, ctx.exception.code), (503, "render_failed"))
            self.assertEqual(ctx.exception.message, RENDER_FAILED[reason])
            self.assertEqual("문항 수를 줄여" in ctx.exception.message, reason == "timeout")
            self.assertIn(f"kind={reason}", logs.output[0])
            self.assertIn("first line | last line", logs.output[0])  # more than stderr's last line reaches the log
        with (patch("server.typst_worker.sandbox.refused", return_value=True),
              self.assertRaises(typst_worker.TypstWorkerError) as refused):
            typst_worker.compile_source("x", fonts=[], root=None, timeout=5)
        self.assertEqual(refused.exception.reason, "unavailable")
        # The export goes through that check too: it once passed its own child command, which skipped it
        with (patch("server.typst_worker.sandbox.refused", return_value=True),
              patch("server.typst_worker._sandboxed") as child,
              self.assertRaises(APIError) as ctx):
            build_pdf(ws, "teacher")
        self.assertEqual(ctx.exception.message, RENDER_FAILED["unavailable"])
        child.assert_not_called()  # no Typst child was started

    def test_signal_through_bubblewrap_reads_as_the_signal(self) -> None:
        """bubblewrap outlives its child and exits with 128 + the signal's number."""
        self.assertEqual(typst_worker._failure(128 + signal.SIGKILL, b"").reason, "resources")
        self.assertEqual(typst_worker._failure(-signal.SIGXCPU, b"").reason, "timeout")
        self.assertEqual(typst_worker._failure(1, b"typst worker failed: MemoryError: \n").reason, "resources")
        self.assertEqual(typst_worker._failure(1, b"").args[0], "the worker exited with 1")

    def test_stale_asset_returns_404_on_route_and_skipped_in_export(self) -> None:
        ws_dict = self.browser.worksheet()
        ws_id = ws_dict["id"]

        current_hash = "sha256:" + "a" * 64
        stale_hash = "sha256:" + "b" * 64

        img = Image.new("RGB", (200, 200), color=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page_png = buf.getvalue()

        upload_id = "upload_stale_test"
        with self.running.app.db.transaction() as db:
            db.execute("INSERT OR REPLACE INTO uploads VALUES (?,?,?,?)", (upload_id, ws_id, "application/pdf", b"dummy"))
            db.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?)", (upload_id, 1, page_png))
            db.execute("UPDATE worksheets SET upload_id=? WHERE id=?", (upload_id, ws_id))

        stale_source_ref = SourceRef(
            sourceId="src1",
            documentHash=stale_hash,
            page=1,
            crop=(0.1, 0.1, 0.5, 0.5),
        )
        stale_asset = Asset(
            id="asset_stale",
            problemId="p1",
            contentHash="sha256:" + "c" * 64,
            mediaType="image/png",
            source=stale_source_ref,
        )
        problem = Problem(
            id="p1",
            number="1",
            text="문제 1",
            confirmed=True,
            sourceRefs=[stale_source_ref],
            assets=[stale_asset],
            solution=Solution(
                title="해설",
                summary="요약",
                steps=[Step(heading="단계", body="설명", latex="x=1")],
                finalAnswer="1",
                checks=[],
                status="approved",
            ),
        )

        with self.running.app.db.lock:
            row = self.running.app.db.connection.execute("SELECT document FROM worksheets WHERE id=?", (ws_id,)).fetchone()
            assert row is not None
            current_ws = Worksheet.model_validate_json(row["document"])

        updated_ws = current_ws.model_copy(
            update={
                "source": Source(
                    name="doc.pdf",
                    kind="pdf",
                    pageCount=1,
                    url=f"/api/worksheets/{ws_id}/source",
                    documentHash=current_hash,
                ),
                "problems": [problem],
            }
        )
        with self.running.app.db.transaction() as db:
            save(db, updated_ws)

        # 1. Asset route should return 404 for stale asset
        res_asset = self.browser.request("GET", f"/api/worksheets/{ws_id}/problems/p1/assets/asset_stale.png")
        self.assertEqual(res_asset.status, 404)
        self.assertEqual(res_asset.data["error"]["code"], "not_found")

        # 2. Loader returns None and export skips stale asset
        loader = _figure_loader(self.running.app, updated_ws)
        self.assertIsNone(loader(problem, stale_asset))

        items = worksheet_items(updated_ws, "teacher", figures=loader)
        figures = [it for it in items if isinstance(it, Figure)]
        self.assertEqual(len(figures), 0)

    def test_crop_many_used_for_multiple_assets_on_one_page(self) -> None:
        ws_dict = self.browser.worksheet()
        ws_id = ws_dict["id"]

        current_hash = "sha256:" + "d" * 64

        img = Image.new("RGB", (300, 300), color=(100, 150, 200))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page_png = buf.getvalue()

        upload_id = "upload_crop_many"
        with self.running.app.db.transaction() as db:
            db.execute("INSERT OR REPLACE INTO uploads VALUES (?,?,?,?)", (upload_id, ws_id, "application/pdf", b"dummy"))
            db.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?)", (upload_id, 1, page_png))
            db.execute("UPDATE worksheets SET upload_id=? WHERE id=?", (upload_id, ws_id))

        crops = [
            (0.1, 0.1, 0.3, 0.3),
            (0.3, 0.3, 0.6, 0.6),
            (0.6, 0.6, 0.9, 0.9),
        ]
        source_refs = [
            SourceRef(
                sourceId="src1",
                documentHash=current_hash,
                page=1,
                crop=crop,
            )
            for crop in crops
        ]
        assets = [
            Asset(
                id=f"asset_{idx}",
                problemId="p1",
                contentHash="sha256:" + f"{idx:02x}" * 32,
                mediaType="image/png",
                source=sref,
            )
            for idx, sref in enumerate(source_refs, start=1)
        ]
        problem = Problem(
            id="p1",
            number="1",
            text="그림 3개 문항",
            confirmed=True,
            sourceRefs=source_refs,
            assets=assets,
            solution=Solution(
                title="해설",
                summary="요약",
                steps=[Step(heading="단계", body="설명", latex="x=1")],
                finalAnswer="1",
                checks=[],
                status="approved",
            ),
        )

        with self.running.app.db.lock:
            row = self.running.app.db.connection.execute("SELECT document FROM worksheets WHERE id=?", (ws_id,)).fetchone()
            assert row is not None
            current_ws = Worksheet.model_validate_json(row["document"])

        updated_ws = current_ws.model_copy(
            update={
                "source": Source(
                    name="doc.pdf",
                    kind="pdf",
                    pageCount=1,
                    url=f"/api/worksheets/{ws_id}/source",
                    documentHash=current_hash,
                ),
                "problems": [problem],
            }
        )
        with self.running.app.db.transaction() as db:
            save(db, updated_ws)

        with patch("server.figures.crop_many", wraps=crop_many) as mock_crop_many:
            loader = _figure_loader(self.running.app, updated_ws)

            # 1. Verify crop_many was invoked once with 3 crops
            self.assertEqual(mock_crop_many.call_count, 1)
            call_crops = mock_crop_many.call_args[0][1]
            self.assertEqual(len(call_crops), 3)

            # 2. Verify worksheet items has 3 figures
            items = worksheet_items(updated_ws, "teacher", figures=loader)
            fig_items = [it for it in items if isinstance(it, Figure)]
            self.assertEqual(len(fig_items), 3)
            for fig in fig_items:
                self.assertTrue(fig.png.startswith(b"\x89PNG"))

            # 3. Verify real PDF export compiles and returns PDF
            pdf_bytes = build_pdf(updated_ws, "teacher", figures=loader)
            self.assertTrue(pdf_bytes.startswith(b"%PDF"))

            # 4. Verify HTTP export endpoint returns 200 with PDF
            res = self.browser.request("GET", f"/api/worksheets/{ws_id}/export.pdf")
            self.assertEqual(res.status, 200)
            self.assertTrue(res.body.startswith(b"%PDF"))


if __name__ == "__main__":
    unittest.main()
