"""The construction prototype on the failure kinds the QA rounds recorded (no model, no cost)."""

import sys
import unittest
from pathlib import Path

import sympy as sp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "solution_space"))
sys.path.insert(0, str(HERE.parents[1]))

from construct import ConstructionError, angle, build, length, to_scene_points


class ConstructionTests(unittest.TestCase):
    def test_a_confirmed_length_holds_by_construction(self):
        # A recorded rejection: "the confirmed condition OA=2 does not hold for your points (2.82843)"
        points = build([{"point": "O", "at": ["0", "0"]}, {"point": "A", "polar": ["O", "2", "45"]}])
        self.assertEqual(length(points, "O", "A"), 2)
        self.assertEqual(points["A"], (sp.sqrt(2), sp.sqrt(2)))

    def test_a_triangle_by_two_sides_and_the_angle_between_them_with_its_altitude_and_median(self):
        points = build([
            {"point": "A", "at": ["0", "0"]},
            {"point": "B", "polar": ["A", "5", "0"]},
            {"point": "C", "polar": ["A", "3", "60"]},
            {"point": "H", "foot": ["C", "A", "B"]},
            {"point": "M", "midpoint": ["B", "C"]},
        ])
        self.assertEqual(length(points, "B", "C"), sp.sqrt(19))  # the law of cosines, exactly
        self.assertEqual(angle(points, "B", "A", "C"), 60)
        self.assertEqual(angle(points, "C", "H", "A"), 90)
        self.assertEqual(length(points, "C", "H"), sp.Rational(3, 2) * sp.sqrt(3))

    def test_a_point_on_a_curve_lies_on_it(self):
        # Recorded: "point B: not on curve 0 within its range"
        points = build([{"point": "B", "on_curve": ["x^2-2*x", "3"]}])
        self.assertEqual(points["B"], (3, 3))

    def test_a_line_meets_a_circle_where_the_construction_says(self):
        points = build([
            {"point": "O", "at": ["0", "0"]}, {"point": "P", "at": ["-5", "0"]}, {"point": "Q", "at": ["5", "0"]},
            {"point": "T", "on_circle": ["O", "3", ["P", "Q"], 2]},
            {"point": "R", "rotate": ["T", "O", "90"]},
        ])
        self.assertEqual(points["T"], (3, 0))
        self.assertEqual(points["R"], (0, 3))
        self.assertEqual(length(points, "O", "R"), 3)

    def test_two_lines_meet_in_one_point(self):
        points = build([
            {"point": "A", "at": ["0", "0"]}, {"point": "B", "at": ["4", "0"]}, {"point": "C", "at": ["0", "4"]},
            {"point": "M", "midpoint": ["B", "C"]}, {"point": "N", "midpoint": ["A", "C"]},
            {"point": "G", "meet": [["A", "M"], ["B", "N"]]},
        ])
        self.assertEqual(points["G"], (sp.Rational(4, 3), sp.Rational(4, 3)))  # the centroid

    def test_only_names_the_problem_and_steps_use(self):
        # Recorded most often: "an auxiliary point no step names or uses"
        with self.assertRaises(ConstructionError):
            build([{"point": "O", "at": ["0", "0"]}, {"point": "R1", "polar": ["O", "1", "0"]}], allowed={"O", "A"})
        with self.assertRaises(ConstructionError):
            build([{"point": "A", "midpoint": ["B", "C"]}])  # used before it is constructed

    def test_the_products_own_coordinate_parser_reads_the_exact_values(self):
        from scene import _number
        points = build([{"point": "A", "at": ["0", "0"]}, {"point": "C", "polar": ["A", "3", "60"]}])
        records = {p["name"]: p for p in to_scene_points(points)}
        self.assertAlmostEqual(_number(records["C"]["x"]), 1.5)
        self.assertAlmostEqual(_number(records["C"]["y"]), 3 * 3 ** 0.5 / 2)


if __name__ == "__main__":
    unittest.main()
