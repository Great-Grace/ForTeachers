"""The locate stage turns the reader's pixel boxes into page fractions and sends a broken answer back."""
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contracts import ContractError
from page_figures import MAX_EDGE, check_regions, page_image
from PIL import Image


def region(kind="figure", box=(100, 200, 300, 400), problem="3", placement="below"):
    return {"kind": kind, "box": list(box), "problem": problem, "placement": placement}


class CheckRegionsTests(unittest.TestCase):
    def test_pixel_boxes_become_ordered_page_fractions(self):
        found = check_regions({"regions": [region(box=(300, 400, 100, 200)), region("table", placement="right")]},
                              1000, 2000)
        self.assertEqual(found[0], {"kind": "figure", "crop": (0.1, 0.1, 0.3, 0.2), "problem": "3",
                                    "placement": "below"})
        self.assertEqual((found[1]["kind"], found[1]["placement"]), ("table", "right"))

    def test_a_box_rounded_just_past_the_edge_is_clamped(self):
        found = check_regions({"regions": [region(box=(-5, 0, 1010, 100))]}, 1000, 1000)
        self.assertEqual(found[0]["crop"], (0.0, 0.0, 1.0, 0.1))

    def test_an_empty_page_has_no_regions(self):
        self.assertEqual(check_regions({"regions": []}, 1000, 1000), [])

    def test_broken_regions_are_rejected_with_every_reason(self):
        with self.assertRaises(ContractError) as rejected:
            check_regions({"regions": [region(box=(0, 0, 3000, 100)), region(box=(10, 10, 12, 500)),
                                       region(kind="photo"), region(box=(1, 2, 3))]}, 1000, 1000)
        reasons = " ".join(rejected.exception.details)
        for expected in ("region 1", "region 2", "region 3", "region 4"):
            self.assertIn(expected, reasons)

    def test_regions_must_be_a_list(self):
        with self.assertRaises(ContractError):
            check_regions({"regions": None}, 1000, 1000)


class PageImageTests(unittest.TestCase):
    def png(self, width, height):
        buffer = io.BytesIO()
        Image.new("RGB", (width, height), "white").save(buffer, "PNG")
        return buffer.getvalue()

    def test_a_large_page_is_shown_at_most_max_edge_on_its_long_side(self):
        _, width, height = page_image(self.png(1191, 1684))
        self.assertEqual(max(width, height), MAX_EDGE)
        self.assertAlmostEqual(width / height, 1191 / 1684, places=2)

    def test_a_small_page_keeps_its_size(self):
        _, width, height = page_image(self.png(800, 600))
        self.assertEqual((width, height), (800, 600))


if __name__ == "__main__":
    unittest.main()
