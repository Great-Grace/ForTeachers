"""The figure-theme problem set is internally consistent: every oracle agrees with two independent computations."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _path in (HERE.parents[2], HERE.parent):  # the repository (server/) and experiments/live_eval (figure_theme)
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from figure_theme import oracle_check

CASES = json.loads((HERE / "cases.json").read_text())


class CaseFileTest(unittest.TestCase):
    def test_twelve_trigonometry_and_eight_series_cases(self):
        ids = [case["id"] for case in CASES]
        self.assertEqual(len(ids), 20)
        self.assertEqual(len(set(ids)), 20)
        self.assertEqual(sum(case["id"].startswith("ft-T") for case in CASES), 12)
        self.assertEqual(sum(case["id"].startswith("ft-S") for case in CASES), 8)

    def test_case_fields(self):
        audiences = {"algebra", "calculus2"}
        for case in CASES:
            with self.subTest(case=case["id"]):
                self.assertIn(case["kind"], ("value", "ratio"))
                self.assertIn(case["audience"], audiences)
                self.assertIn(case["points"], (2, 3, 4))
                self.assertIsInstance(case["needs_figure"], bool)
                self.assertEqual(bool(case["figure_facts"]), case["needs_figure"],
                                 "a problem that needs its figure states what the figure shows")

    def test_every_case_has_two_computations_that_agree(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                first, second, oracle = oracle_check.check_case(case)
                self.assertTrue(oracle_check.agree(first, oracle), f"{case['id']}: first route != oracle")
                self.assertTrue(oracle_check.agree(second, oracle), f"{case['id']}: second route != oracle")

    def test_figures_are_drawable_scenes(self):
        from server.scene_drawing import SceneSpec, layout_scene

        for case in CASES:
            with self.subTest(case=case["id"]):
                layout = layout_scene(SceneSpec(**case["scene"]))
                self.assertEqual(layout.dropped, (), f"{case['id']}: a label could not be placed")


if __name__ == "__main__":
    unittest.main()
