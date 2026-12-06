"""Plain-text math pass: minus signs, variables, powers and roots; words, units and ratios stay text."""

import unittest

from server.plain_math import MINUS, minus_signs, segments


def math_of(text: str) -> list[str]:
    return [value for kind, value in segments(text) if kind == "math"]


class PlainMathTests(unittest.TestCase):
    def test_hyphen_as_minus(self):
        self.assertEqual(minus_signs("x² - 4x + 4"), f"x² {MINUS} 4x + 4")
        self.assertEqual(minus_signs("x-1"), f"x{MINUS}1")
        self.assertEqual(minus_signs("-2와 (-x)"), f"{MINUS}2와 ({MINUS}x)")
        self.assertEqual(minus_signs("12 - 5 = 7"), f"12 {MINUS} 5 = 7")

    def test_hyphen_in_words_stays(self):
        for text in ("well-known", "AB-CD", "- 목록", "x-intercept"):
            with self.subTest(text=text):
                self.assertEqual(minus_signs(text), text)

    def test_variables_become_math(self):
        self.assertEqual(math_of("이차부등식 x² - 4x + 4 ≤ 0의 해"), ["x^(2)", "x"])
        self.assertEqual(math_of("x의 계수 a와 n"), ["x", "a", "n"])
        self.assertEqual(math_of("f(x)를 구하라"), ["f(x)"])

    def test_powers_and_roots(self):
        self.assertEqual(math_of("2^x를 하나의 식으로"), ["2^x"])
        self.assertEqual(math_of("sqrt(13)의 값"), ["sqrt(13)"])
        self.assertEqual(math_of("방정식 4ˣ - 5·2ˣ + 4 = 0"), ["4^(x)", "2^(x)"])
        self.assertEqual(minus_signs("4ˣ - 5"), f"4ˣ {MINUS} 5")

    def test_words_units_points_and_ratios_stay_text(self):
        for text in ("반지름 13 cm", "AB = 24, CD = 10", "3:5로 나눈다", "길이 5 m", "점 O에서", "e.g. 예시"):
            with self.subTest(text=text):
                self.assertEqual(math_of(text), [])

    def test_text_is_kept_in_order(self):
        self.assertEqual("".join(v for _, v in segments("값은 x-1이다")), f"값은 x{MINUS}1이다")


if __name__ == "__main__":
    unittest.main()
