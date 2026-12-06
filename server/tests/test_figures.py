"""Tests for figure detection, labeling, and cropping."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from server.figures import (
    FigureBox,
    boxes_from_worker,
    crop_png,
    detect_figures,
    label_page,
    labelled_boxes,
)
from server.models import APIError


def _make_solid_png(width: int = 200, height: int = 200, color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class FigureDetectionTests(unittest.TestCase):
    def test_boxes_from_worker_normalization_and_clamping(self):
        # Given: worker payload with out-of-bound and standard pixel coordinates
        payload = {
            "pages": [
                [
                    {
                        "label": "image",
                        "score": 0.95,
                        "box": [-50, -30, 1050, 1020],
                        "width": 1000,
                        "height": 1000,
                    },
                    {
                        "label": "chart",
                        "score": 0.88,
                        "box": [100, 200, 400, 500],
                        "width": 1000,
                        "height": 1000,
                    },
                ]
            ]
        }

        # When
        pages = boxes_from_worker(payload)

        # Then: coordinates are clamped within [0, 1]
        self.assertEqual(len(pages), 1)
        boxes = pages[0]
        self.assertEqual(len(boxes), 2)
        # Clamped box
        clamped = next(b for b in boxes if b.label == "image")
        self.assertEqual(clamped.crop, (0.0, 0.0, 1.0, 1.0))
        # Standard normalized box
        standard = next(b for b in boxes if b.label == "chart")
        self.assertAlmostEqual(standard.crop[0], 0.1)
        self.assertAlmostEqual(standard.crop[1], 0.2)
        self.assertAlmostEqual(standard.crop[2], 0.4)
        self.assertAlmostEqual(standard.crop[3], 0.5)

    def test_boxes_from_worker_discards_degenerate_and_unwanted_boxes(self):
        # Given: payload with inverted coordinates, zero area, low score, and unsupported label
        payload = {
            "pages": [
                [
                    {"label": "image", "score": 0.9, "box": [500, 100, 200, 400], "width": 1000, "height": 1000},
                    {"label": "image", "score": 0.9, "box": [100, 400, 300, 400], "width": 1000, "height": 1000},
                    {"label": "image", "score": 0.45, "box": [100, 100, 300, 300], "width": 1000, "height": 1000},
                    {"label": "header_image", "score": 0.95, "box": [100, 100, 300, 300], "width": 1000, "height": 1000},
                    {"label": "table", "score": 0.95, "box": [70, 160, 930, 970], "width": 1000, "height": 1000},
                    {"label": "text", "score": 0.95, "box": [100, 100, 300, 300], "width": 1000, "height": 1000},
                ]
            ]
        }

        # When
        pages = boxes_from_worker(payload)

        # Then: invalid boxes, other labels, a page-sized "table" (a page frame) and text are not regions
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0], [])

    def test_tables_are_regions_named_apart_and_placed_beside_text_when_text_shares_their_height(self):
        # Given: a two-column page with a small table right of a text line, and a figure under text
        def item(label, box):
            return {"label": label, "score": 0.9, "box": box, "width": 1000, "height": 1000}

        payload = {"pages": [[
            item("text", [520, 100, 760, 160]), item("table", [780, 110, 930, 200]),
            item("text", [60, 100, 480, 200]), item("image", [150, 230, 400, 420]),
            item("text", [60, 260, 140, 300]),  # a text line in the left column, but left of the figure: beside it
        ]]}
        # When
        boxes = boxes_from_worker(payload)[0]
        # Then
        self.assertEqual([(name, box.label, box.placement) for name, box in labelled_boxes(boxes)],
                         [("그림1", "image", "right"), ("표1", "table", "right")])
        payload["pages"][0].pop()
        self.assertEqual([box.placement for box in boxes_from_worker(payload)[0]], ["below", "right"])

    def test_boxes_from_worker_two_column_reading_order(self):
        # Given: 4 boxes on a 1000x1000 page across two columns (col split at cx=0.5)
        # Box 1: Right col, top
        # Box 2: Left col, bottom
        # Box 3: Left col, top
        # Box 4: Right col, bottom
        payload = {
            "pages": [
                [
                    {"label": "image", "score": 0.9, "box": [600, 100, 800, 200], "width": 1000, "height": 1000},
                    {"label": "image", "score": 0.9, "box": [100, 600, 300, 800], "width": 1000, "height": 1000},
                    {"label": "chart", "score": 0.9, "box": [100, 100, 300, 200], "width": 1000, "height": 1000},
                    {"label": "chart", "score": 0.9, "box": [600, 600, 800, 800], "width": 1000, "height": 1000},
                ]
            ]
        }

        # When
        pages = boxes_from_worker(payload)

        # Then: reading order is left column top-to-bottom, then right column top-to-bottom
        boxes = pages[0]
        self.assertEqual(len(boxes), 4)
        crops = [b.crop for b in boxes]
        # Box 3 (Left-top)
        self.assertEqual(crops[0], (0.1, 0.1, 0.3, 0.2))
        # Box 2 (Left-bottom)
        self.assertEqual(crops[1], (0.1, 0.6, 0.3, 0.8))
        # Box 1 (Right-top)
        self.assertEqual(crops[2], (0.6, 0.1, 0.8, 0.2))
        # Box 4 (Right-bottom)
        self.assertEqual(crops[3], (0.6, 0.6, 0.8, 0.8))

    def test_label_page_adds_red_outline_and_preserves_dimensions(self):
        # Given: 200x200 solid white image and a figure box in normalized coords (0.1, 0.1, 0.5, 0.5)
        png = _make_solid_png(200, 200, color=(255, 255, 255))
        box = FigureBox(label="image", score=0.9, crop=(0.1, 0.1, 0.5, 0.5))

        # When
        labeled = label_page(png, [box])

        # Then: output retains exact dimensions and contains red border pixels
        with Image.open(io.BytesIO(labeled)) as img:
            self.assertEqual(img.size, (200, 200))
            # x0 = round(0.1 * 200) = 20, y0 = 20, x1 = 100, y1 = 100
            # Outline width is 3px: test pixel on the left vertical edge (x=20, y=50)
            pixel = img.getpixel((20, 50))
            # Outline is red (255, 0, 0)
            self.assertEqual(pixel[:3], (255, 0, 0))

    def test_crop_png_applies_margin_and_clamps(self):
        # Given: 1000x1000 image
        png = _make_solid_png(1000, 1000)

        # When: crop within interior with a 0.4% page margin
        # (0.2, 0.2, 0.4, 0.4) -> expanded by 0.004: (0.196, 0.196, 0.404, 0.404) -> 208 x 208
        cropped_interior = crop_png(png, (0.2, 0.2, 0.4, 0.4))

        # When: crop at page boundaries (0.0, 0.0, 0.5, 0.5) -> clamped at 0.0
        # (0.0, 0.0, 0.504, 0.504) -> 504 x 504
        cropped_boundary = crop_png(png, (0.0, 0.0, 0.5, 0.5))

        # Then
        with Image.open(io.BytesIO(cropped_interior)) as img:
            self.assertEqual(img.size, (208, 208))

        with Image.open(io.BytesIO(cropped_boundary)) as img:
            self.assertEqual(img.size, (504, 504))

    def test_detect_figures_raises_503_on_worker_failure(self):
        # Given: worker fails with non-zero exit code
        fail_cmd = [sys.executable, "-c", "import sys; sys.exit(1)"]
        with mock.patch("server.figures._worker_command", return_value=fail_cmd):
            # When / Then
            with self.assertRaises(APIError) as ctx:
                detect_figures([b"not-real-png"], cache_dir=Path("/tmp"))
            self.assertEqual(ctx.exception.status, 503)
            self.assertEqual(ctx.exception.code, "figure_detection_unavailable")

    def test_detect_figures_time_limit_grows_with_the_page_count(self):
        # Review risk: uploads take 60 pages but the whole detection had 300 s (5 s a page). The limit keeps 300 s for
        # a short sheet and grows with the pages, so a long PDF on a loaded machine is not cut off.
        limits: list[float] = []

        class Recording(threading.Timer):
            def __init__(self, interval, function, *args, **kwargs):
                limits.append(interval)
                super().__init__(interval, function, *args, **kwargs)

        fail_cmd = [sys.executable, "-c", "import sys; sys.exit(1)"]
        with mock.patch("server.figures._worker_command", return_value=fail_cmd), \
                mock.patch("server.figures.threading.Timer", Recording):
            for pages in (1, 60):
                with self.assertRaises(APIError):
                    detect_figures([b"not-real-png"] * pages, cache_dir=Path("/tmp"))
        self.assertEqual(limits[0], 300)
        self.assertGreaterEqual(limits[1], 60 * 10)

    def test_detect_figures_raises_503_on_invalid_output(self):
        # Given: worker outputs non-JSON garbage
        invalid_cmd = [sys.executable, "-c", "import sys; sys.stdout.write('invalid json\\n')"]
        with mock.patch("server.figures._worker_command", return_value=invalid_cmd):
            # When / Then
            with self.assertRaises(APIError) as ctx:
                detect_figures([b"not-real-png"], cache_dir=Path("/tmp"))
            self.assertEqual(ctx.exception.status, 503)
            self.assertEqual(ctx.exception.code, "figure_detection_unavailable")

    def test_detect_figures_empty_pages_returns_empty_list(self):
        # Given / When
        boxes = detect_figures([], cache_dir=Path("/tmp"))
        # Then
        self.assertEqual(boxes, [])

    @unittest.skipUnless(os.environ.get("FORTEACHERS_FIGURE_LIVE"), "FORTEACHERS_FIGURE_LIVE not set")
    def test_detect_figures_live_synthetic_chart(self):
        # Given: synthetic page with a drawn chart rectangle
        img = Image.new("RGB", (800, 1000), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        # Draw chart axes and bars in the center
        draw.rectangle([200, 300, 600, 700], outline=(0, 0, 0), width=2)
        draw.rectangle([250, 450, 320, 690], fill=(100, 100, 100))
        draw.rectangle([360, 400, 430, 690], fill=(100, 100, 100))
        draw.rectangle([470, 350, 540, 690], fill=(100, 100, 100))

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page_png = buf.getvalue()

        # When
        with tempfile.TemporaryDirectory(prefix="live-figure-cache-") as cache_tmp:
            results = detect_figures([page_png], cache_dir=Path(cache_tmp), timeout=300)

        # Then: figure detection executed and returned a list of FigureBoxes
        self.assertEqual(len(results), 1)
        self.assertTrue(all(isinstance(b, FigureBox) for b in results[0]))
