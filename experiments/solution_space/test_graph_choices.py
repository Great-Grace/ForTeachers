"""Unit tests for deterministic graph shape analysis and choice matching."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from graph_choices import GraphShape, match_choice, shape_of
from open_math import MathSyntaxError


class GraphChoicesTests(unittest.TestCase):
    def test_x_squared(self):
        # Given: f(x) = x^2 on [0, 1]
        expr, var, a, b = "x^2", "x", "0", "1"

        # When: shape is computed
        shape = shape_of(expr, var, a, b)

        # Then: start is zero, end is higher, monotonic increasing, concavity up
        self.assertEqual(
            shape,
            {
                "start": "zero",
                "end_vs_start": "higher",
                "monotonic": "increasing",
                "concavity": ["up"],
            },
        )

    def test_sqrt_x_plus_one(self):
        # Given: f(x) = sqrt(x) + 1 on [0, 4]
        # (Note: f'(0) is undefined, but sampling uses internal points)
        expr, var, a, b = "sqrt(x)+1", "x", "0", "4"

        # When: shape is computed
        shape = shape_of(expr, var, a, b)

        # Then: start is positive (1), end is higher (3), monotonic increasing, concavity down
        self.assertEqual(
            shape,
            {
                "start": "positive",
                "end_vs_start": "higher",
                "monotonic": "increasing",
                "concavity": ["down"],
            },
        )

    def test_x_cubed(self):
        # Given: f(x) = x^3 on [-1, 1]
        expr, var, a, b = "x^3", "x", "-1", "1"

        # When: shape is computed
        shape = shape_of(expr, var, a, b)

        # Then: start is negative, end is higher, monotonic increasing (0 is isolated), concavity down then up
        self.assertEqual(
            shape,
            {
                "start": "negative",
                "end_vs_start": "higher",
                "monotonic": "increasing",
                "concavity": ["down", "up"],
            },
        )

    def test_linear_decreasing(self):
        # Given: f(x) = 2 - x on [0, 1]
        expr, var, a, b = "2-x", "x", "0", "1"

        # When: shape is computed
        shape = shape_of(expr, var, a, b)

        # Then: start is positive (2), end is lower (1), monotonic decreasing, concavity line
        self.assertEqual(
            shape,
            {
                "start": "positive",
                "end_vs_start": "lower",
                "monotonic": "decreasing",
                "concavity": ["line"],
            },
        )

    def test_sin_x_on_zero_to_pi(self):
        # Given: f(x) = sin(x) on [0, pi]
        expr, var, a, b = "sin(x)", "x", "0", "pi"

        # When: shape is computed
        shape = shape_of(expr, var, a, b)

        # Then: start is zero, end is equal (0), non-monotonic, concavity down
        self.assertEqual(
            shape,
            {
                "start": "zero",
                "end_vs_start": "equal",
                "monotonic": "none",
                "concavity": ["down"],
            },
        )

    def test_trig_choice_matching(self):
        # Given: 5-4*cos(theta) on [0, pi/2] with var "theta"
        expr, var, a, b = "5-4*cos(theta)", "theta", "0", "pi/2"

        # When: shape is computed
        shape = shape_of(expr, var, a, b)

        # Then: f(0)=1 (positive), f(pi/2)=5 (higher), increasing, concavity ["up"]
        expected_shape: GraphShape = {
            "start": "positive",
            "end_vs_start": "higher",
            "monotonic": "increasing",
            "concavity": ["up"],
        }
        self.assertEqual(shape, expected_shape)

        # Given 5 choices where exactly one matches
        choices: list[GraphShape] = [
            {"start": "negative", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]},
            {"start": "positive", "end_vs_start": "lower", "monotonic": "decreasing", "concavity": ["down"]},
            {"start": "positive", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]},  # match: idx 2
            {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]},
            {"start": "positive", "end_vs_start": "higher", "monotonic": "none", "concavity": ["up"]},
        ]
        # Then: exactly one match returns index 2
        self.assertEqual(match_choice(shape, choices), 2)

        # Given duplicate matching choices
        duplicate_choices: list[GraphShape] = [
            expected_shape,
            expected_shape,
            {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]},
        ]
        # Then: 2 or more matches return None
        self.assertIsNone(match_choice(shape, duplicate_choices))

        # Given no matching choices
        no_match_choices: list[GraphShape] = [
            {"start": "negative", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]},
            {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]},
        ]
        # Then: 0 matches return None
        self.assertIsNone(match_choice(shape, no_match_choices))

    def test_syntax_errors_propagate(self):
        # Given: invalid formulas outside grammar whitelist
        for invalid in ("abcd", "__import__('os')", "eval(1)", "x" * 900):
            # When / Then: MathSyntaxError from open_math must propagate directly
            with self.assertRaises(MathSyntaxError, msg=invalid):
                shape_of(invalid, "x", "0", "1")

    def test_extra_free_symbols_raise_value_error(self):
        # Given: expression with free symbol y other than var x
        expr, var, a, b = "x + y", "x", "0", "1"

        # When / Then: ValueError must be raised
        with self.assertRaises(ValueError):
            shape_of(expr, var, a, b)

    def test_invalid_interval_raises_value_error(self):
        # Given: interval where a >= b
        with self.assertRaises(ValueError):
            shape_of("x^2", "x", "1", "0")
        with self.assertRaises(ValueError):
            shape_of("x^2", "x", "1", "1")


if __name__ == "__main__":
    unittest.main()
