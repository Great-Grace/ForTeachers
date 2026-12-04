"""Tests for choice-captioned graphs in transcription persistence and document export."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pydantic import ValidationError

from server.config import Config
from server.database import Database
from server.export_document import Figure, layout_figure_group, problem_items
from server.figures import FigureBox
from server.jobs import Jobs
from server.models import Job, Problem, User, Worksheet


def create_test_png(width: int = 100, height: int = 100) -> bytes:
    img = Image.new("RGB", (width, height), color="white")
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


class ChoiceCaptionsTests(unittest.TestCase):
    def test_model_figure_captions_validation(self):
        # Default is empty dict
        p = Problem(id="p1", number="1", text="문제 내용")
        self.assertEqual(p.figureCaptions, {})

        # Valid captions up to 12 entries with values <= 20 chars
        valid_captions = {f"asset-{i}": f"캡션 {i}" for i in range(12)}
        p2 = Problem(id="p2", number="2", text="문제 내용", figureCaptions=valid_captions)
        self.assertEqual(len(p2.figureCaptions), 12)

        # Rejects more than 12 entries
        too_many = {f"asset-{i}": "①" for i in range(13)}
        with self.assertRaises(ValidationError):
            Problem(id="p3", number="3", text="문제 내용", figureCaptions=too_many)

        # Rejects value longer than 20 characters
        too_long_val = {"asset-1": "가" * 21}
        with self.assertRaises(ValidationError):
            Problem(id="p4", number="4", text="문제 내용", figureCaptions=too_long_val)

    def test_layout_figure_group_keeps_provided_caption(self):
        png = create_test_png()
        # Single figure with provided caption keeps it
        single = [Figure(png=png, width_mm=40.0, height_mm=30.0, caption="①")]
        laid_out_single = layout_figure_group(single)
        self.assertEqual(len(laid_out_single), 1)
        self.assertEqual(laid_out_single[0].caption, "①")

        # Single figure without caption has empty caption
        single_no_cap = [Figure(png=png, width_mm=40.0, height_mm=30.0, caption="")]
        laid_out_no_cap = layout_figure_group(single_no_cap)
        self.assertEqual(laid_out_no_cap[0].caption, "")

        # Multiple figures: keeps provided captions, falls back to "그림 N" for missing ones
        multiple = [
            Figure(png=png, width_mm=20.0, height_mm=20.0, caption=""),
            Figure(png=png, width_mm=20.0, height_mm=20.0, caption="①"),
            Figure(png=png, width_mm=20.0, height_mm=20.0, caption="②"),
        ]
        laid_out_multi = layout_figure_group(multiple)
        self.assertEqual([f.caption for f in laid_out_multi], ["그림 1", "①", "②"])

    def test_transcription_persistence_and_export_captions(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            db = Database(tmp_path / "test.db")
            config = Config(data_path=tmp_path, port=0)
            user = User(id="user-1", email="teacher@example.com")

            with db.lock:
                db.connection.execute(
                    "INSERT INTO users VALUES (?, ?, ?, ?)",
                    (user.id, user.email, b"salt", b"password"),
                )
                ws = Worksheet(id="ws-1", title="그래프 선택지 문항", revision=1, updatedAt="2026-10-18T00:00:00Z")
                db.connection.execute(
                    "INSERT INTO worksheets VALUES (?, ?, ?, ?)",
                    (ws.id, user.id, ws.model_dump_json(), "up-1"),
                )
                db.connection.execute(
                    "INSERT INTO uploads VALUES (?, ?, ?, ?)",
                    ("up-1", ws.id, "image/png", b"original-upload-bytes"),
                )
                png_bytes = create_test_png(200, 200)
                db.connection.execute(
                    "INSERT INTO pages VALUES (?, ?, ?)",
                    ("up-1", 1, png_bytes),
                )
                job = Job(id="job-1", state="queued", completed=0, total=1, message="", worksheetId=ws.id, kind="transcribe")
                db.connection.execute(
                    "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?)",
                    (job.id, user.id, ws.id, job.model_dump_json(), 1, "{}"),
                )

            class StubGenerator:
                def transcribe(self, user, image_bytes, key, figure_labels=None):
                    return [{
                        "number": "1",
                        "text": "다음 함수의 그래프로 알맞은 것을 고르시오.",
                        "choices": ["그림2", "그림3"],
                        "figures": ["그림1", "그림2", "그림3"],
                        "needs_figure": True,
                        "figure_note": "그래프 세 개",
                        "figure_facts": [],
                    }]

            boxes = [
                FigureBox(label="image", score=0.9, crop=(0.1, 0.1, 0.4, 0.4)),
                FigureBox(label="image", score=0.9, crop=(0.5, 0.1, 0.8, 0.4)),
                FigureBox(label="image", score=0.9, crop=(0.1, 0.5, 0.4, 0.8)),
            ]

            generator = StubGenerator()
            jobs = Jobs(db, generator, config)

            with patch("server.figures.detect_figures", return_value=[boxes]):
                jobs._run_transcribe(user, job, [1])

            with db.lock:
                row = db.connection.execute("SELECT document FROM worksheets WHERE id=?", (ws.id,)).fetchone()
            self.assertIsNotNone(row)
            updated_ws = Worksheet.model_validate_json(row["document"])

            self.assertEqual(len(updated_ws.problems), 1)
            problem = updated_ws.problems[0]

            # 1. Choices ["그림2", "그림3"] were all figures, so no choices line appended to text
            self.assertEqual(problem.text, "다음 함수의 그래프로 알맞은 것을 고르시오.")
            self.assertEqual(len(problem.assets), 3)

            asset2 = problem.assets[1]
            asset3 = problem.assets[2]

            # 2. figureCaptions maps asset2 -> ① and asset3 -> ②
            expected_captions = {asset2.id: "①", asset3.id: "②"}
            self.assertEqual(problem.figureCaptions, expected_captions)

            # 3. Export items carry those captions (asset1 gets "그림 1", asset2 gets "①", asset3 gets "②")
            items = problem_items(problem, "student", figures=lambda p, a: png_bytes)
            fig_items = [it for it in items if isinstance(it, Figure)]
            self.assertEqual(len(fig_items), 3)
            self.assertEqual(fig_items[0].caption, "그림 1")
            self.assertEqual(fig_items[1].caption, "①")
            self.assertEqual(fig_items[2].caption, "②")


if __name__ == "__main__":
    unittest.main()
