"""Every move a path may carry has a Korean name; the open explore vocabulary is the curriculum catalog."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from catalog_contract import METHODS as CATALOG_MOVES
from method_levels import METHODS as CURRICULUM
from method_names import (
    explore_method_catalog,
    method_catalog,
    method_name,
    open_move_vocabulary,
)


class MethodNameTests(unittest.TestCase):
    def test_catalog_covers_curriculum_and_math_v1_moves_once_each(self):
        catalog = method_catalog()
        ids = [entry["id"] for entry in catalog]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {m["id"] for m in CURRICULUM} | CATALOG_MOVES)
        self.assertEqual(ids[:len(CURRICULUM)], [m["id"] for m in CURRICULUM])
        for entry in catalog:
            self.assertEqual(set(entry), {"id", "name", "hint"})
            self.assertTrue(entry["name"] and entry["hint"], entry)
        catalog[0]["name"] = "changed"
        self.assertNotEqual(method_catalog()[0]["name"], "changed")

    def test_names_reuse_the_curriculum_entry_for_an_equivalent_move(self):
        self.assertEqual(method_name("pythagorean"), method_name("pythagorean_theorem"))
        self.assertEqual(method_name("pythagorean"), "피타고라스 정리")
        self.assertEqual(method_name("distance_formula"), method_name("coordinate_distance"))
        self.assertEqual(method_name("midpoint_formula"), method_name("section_point"))
        self.assertEqual(method_name("similarity"), method_name("similarity_ratio"))
        self.assertEqual(method_name("check"), "검산")
        self.assertEqual(method_name("quadratic_formula"), "근의 공식")
        self.assertIsNone(method_name("teacher-new-move"))

    def test_open_vocabulary_resolves_ids_and_names_and_explore_sees_curriculum_only(self):
        vocabulary = open_move_vocabulary()
        self.assertEqual(vocabulary["피타고라스 정리"], "pythagorean_theorem")  # the curriculum id wins the shared name
        self.assertEqual(vocabulary["pythagorean"], "pythagorean")
        self.assertEqual(vocabulary["검산"], "check")
        explore = explore_method_catalog()
        self.assertEqual(list(explore), [m["id"] for m in CURRICULUM])
        self.assertEqual(explore["routine_calculation"], "수 계산·대입·식 정리")
        self.assertNotIn("equation", explore)


if __name__ == "__main__":
    unittest.main()
