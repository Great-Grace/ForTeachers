"""The figure-box comparison scores what it says: overlap, ink a crop keeps, the problem and placement it names."""

import unittest

from boxes import (
    color_rects,
    ink_rect,
    iou,
    kept,
    mask_colors,
    match,
    normalized,
    score,
)
from PIL import Image, ImageDraw
from run import from_answer


def truth_page(*figures):
    return {"page": 1, "figures": [{"id": f"f{index}", "problem": str(index + 1), "placement": placement, "ink": ink}
                                   for index, (ink, placement) in enumerate(figures)]}


class BoxTests(unittest.TestCase):
    def test_overlap_and_kept_ink(self):
        ink = (0.1, 0.1, 0.3, 0.3)
        self.assertAlmostEqual(iou(ink, ink), 1.0)
        self.assertAlmostEqual(iou(ink, (0.2, 0.1, 0.4, 0.3)), 1 / 3)
        # a box a hair inside the ink keeps it all once the product's crop margin is added; half a box keeps half
        self.assertAlmostEqual(kept(ink, (0.102, 0.102, 0.298, 0.298)), 1.0)
        self.assertAlmostEqual(kept(ink, (0.1, 0.1, 0.2 - 0.004, 0.3)), 0.5)

    def test_a_box_is_ordered_clamped_and_needs_area(self):
        self.assertEqual(normalized([50, 80, 10, 20], 100, 100), (0.1, 0.2, 0.5, 0.8))
        self.assertEqual(normalized([-10, 0, 120, 50], 100, 100), (0.0, 0.0, 1.0, 0.5))
        self.assertIsNone(normalized([10, 10, 10, 40], 100, 100))
        self.assertIsNone(normalized([1, 2, 3], 100, 100))

    def test_each_figure_takes_its_best_box_once(self):
        truth = [(0.1, 0.1, 0.3, 0.3), (0.6, 0.6, 0.9, 0.9)]
        predicted = [(0.62, 0.6, 0.9, 0.92), (0.8, 0.0, 0.9, 0.05), (0.1, 0.12, 0.31, 0.3)]
        self.assertEqual(match(truth, predicted), [(0, 2), (1, 0)])

    def test_score_counts_found_missed_extra_problem_and_placement(self):
        truth = [truth_page(((0.1, 0.1, 0.3, 0.3), "below"), ((0.6, 0.6, 0.9, 0.9), "right"))]
        predicted = [{"page": 1, "figures": [{"box": [0.1, 0.1, 0.3, 0.3], "problem": "2", "placement": "below"},
                                             {"box": [0.0, 0.9, 0.05, 1.0], "problem": "", "placement": "below"}]}]
        totals = score(truth, predicted)["totals"]
        self.assertEqual((totals["found"], totals["missed"], totals["extra"]), (1, ["f1"], 1))
        self.assertEqual((totals["mean_iou"], totals["full_keep"]), (1.0, 1))
        self.assertEqual((totals["problem_ok"], totals["placement_ok"]), (0.0, 1.0))

    def test_a_source_that_names_no_problem_is_not_judged_on_it(self):
        truth = [truth_page(((0.1, 0.1, 0.3, 0.3), "below"))]
        predicted = [{"page": 1, "figures": [{"box": [0.1, 0.1, 0.3, 0.3], "problem": None, "placement": None}]}]
        totals = score(truth, predicted)["totals"]
        self.assertEqual((totals["problem_ok"], totals["placement_ok"]), (None, None))


class TruthTests(unittest.TestCase):
    def test_colour_blocks_and_ink_are_found_on_a_page(self):
        colors = mask_colors(20)
        self.assertEqual(len(set(colors)), 20)
        self.assertTrue(all(len(set(color)) > 1 for color in colors))  # never grey
        mask = Image.new("RGB", (200, 100), "white")
        draw = ImageDraw.Draw(mask)
        draw.rectangle([10, 10, 59, 49], fill=colors[3])
        draw.rectangle([100, 20, 179, 89], fill=colors[4])
        draw.text((150, 5), "A", fill="black")  # text on the mask is not a figure
        self.assertEqual(color_rects(mask, colors), {3: (10.0, 10.0, 60.0, 50.0), 4: (100.0, 20.0, 180.0, 90.0)})
        page = Image.new("RGB", (200, 100), (243, 243, 243))
        ImageDraw.Draw(page).line([20, 30, 40, 30], fill="black", width=2)
        left, top, right, bottom = ink_rect(page, (10.0, 10.0, 60.0, 50.0))
        self.assertEqual((left, right), (20, 41))
        self.assertTrue(29 <= top <= 30 and 31 <= bottom <= 32)
        self.assertEqual(ink_rect(page, (100.0, 20.0, 180.0, 90.0)), (100.0, 20.0, 180.0, 90.0))  # blank: the block


class AnswerTests(unittest.TestCase):
    def test_pixel_and_thousandth_answers_become_page_boxes(self):
        output = {"figures": [{"box": [110, 156, 330, 470], "problem": "3", "placement": "right"},
                              {"box": [5, 5, 5, 9], "problem": "", "placement": "below"}]}
        self.assertEqual(from_answer(output, 1100, 1560, "px"),
                         [{"box": [0.1, 0.1, 0.3, 470 / 1560], "problem": "3", "placement": "right"}])
        self.assertEqual(from_answer({"figures": [{"box": [100, 200, 300, 400], "problem": "1", "placement": "below"}]},
                                     1100, 1560, "norm")[0]["box"], [0.1, 0.2, 0.3, 0.4])


if __name__ == "__main__":
    unittest.main()
