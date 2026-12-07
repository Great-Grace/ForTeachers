"""Tests for figure detection, labeling, and cropping."""

from __future__ import annotations

import io
import unittest

from PIL import Image

from server.figures import (
    FigureBox,
    boxes_from_regions,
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
    def test_regions_become_boxes_in_reading_order_with_kind_placement_and_problem(self):
        # Given: the reader's regions on a two-column page, out of reading order
        regions = [
            {"kind": "figure", "crop": [0.6, 0.1, 0.8, 0.2], "problem": "3", "placement": "below"},
            {"kind": "table", "crop": [0.1, 0.6, 0.3, 0.8], "problem": "2", "placement": "right"},
            {"kind": "figure", "crop": [0.1, 0.1, 0.3, 0.2], "problem": "1", "placement": "right"},
            {"kind": "figure", "crop": [0.5, 0.5, 0.5, 0.7], "problem": "", "placement": "below"},  # no width
        ]
        # When
        boxes = boxes_from_regions(regions)
        # Then: left column top to bottom, then the right column; tables named apart
        self.assertEqual([(name, box.label, box.placement, box.problem) for name, box in labelled_boxes(boxes)],
                         [("그림1", "image", "right", "1"), ("표1", "table", "right", "2"),
                          ("그림2", "image", "below", "3")])
        self.assertEqual(boxes[0].crop, (0.1, 0.1, 0.3, 0.2))

    def test_detect_figures_asks_the_reader_for_each_page_and_reports_as_it_goes(self):
        pages = [b"page-1", b"page-2", b"page-3"]
        asked, seen, done = [], [], []

        def locate(index, png):
            asked.append((index, png))
            return [{"kind": "figure", "crop": [0.1, 0.1, 0.4, 0.4], "problem": str(index + 1), "placement": "below"}]

        found = detect_figures(pages, locate=locate, progress=done.append,
                               on_page=lambda index, boxes: seen.append(index), workers=2)
        self.assertEqual(sorted(asked), list(enumerate(pages)))
        self.assertEqual([[box.problem for box in page] for page in found], [["1"], ["2"], ["3"]])
        self.assertEqual((sorted(seen), sorted(done)), ([0, 1, 2], [1, 2, 3]))

    def test_without_a_reader_no_page_has_figures(self):
        self.assertEqual(detect_figures([b"a", b"b"]), [[], []])
        self.assertEqual(detect_figures([], locate=lambda index, png: []), [])

    def test_an_error_out_of_the_reader_ends_the_search(self):
        def locate(index, png):
            raise APIError(503, "agent_missing", "에이전트가 없어요.")

        with self.assertRaises(APIError):
            detect_figures([b"a"], locate=locate)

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
