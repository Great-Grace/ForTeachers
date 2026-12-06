"""A multiple-choice answer names its choice: the number is written when one printed choice equals the value."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from open_verification import choice_for, number_choices, printed_choices

TEXT = "$f(2)$의 값은? [3점]\n① $2$ ② $4$ ③ $8$ ④ $\\dfrac{1}{2}$ ⑤ $\\sqrt{2}$"


class ChoiceNumberTests(unittest.TestCase):
    def test_choices_are_read_only_when_one_to_five_are_printed_once_in_order(self):
        self.assertEqual([label for label, _ in printed_choices(TEXT)], list("①②③④⑤"))
        self.assertEqual(printed_choices(TEXT)[3], ("④", "$\\dfrac{1}{2}$"))
        self.assertEqual(printed_choices("$x$의 값을 구하시오."), [])
        self.assertEqual(printed_choices("[그림 선지]\n선지 ①, ②는 그림이다. 차례로 ①, ②이다."), [])
        self.assertEqual(printed_choices(TEXT + "\n①을 고르면"), [])

    def test_a_bare_value_gets_the_number_of_the_one_choice_it_equals(self):
        self.assertEqual(choice_for(TEXT, "8"), "③")
        self.assertEqual(choice_for(TEXT, "1/2"), "④")
        self.assertEqual(choice_for(TEXT, "sqrt(2)"), "⑤")

    def test_no_number_is_guessed(self):
        self.assertIsNone(choice_for(TEXT, "③ 8"))  # already named
        self.assertIsNone(choice_for(TEXT, "16"))  # no choice equals it
        self.assertIsNone(choice_for("옳은 것은?\n① ㄱ ② ㄴ ③ ㄱ, ㄴ ④ ㄴ, ㄷ ⑤ ㄱ, ㄴ, ㄷ", "3"))  # not values
        self.assertIsNone(choice_for("값은?\n① $2$ ② $2$ ③ $3$ ④ $4$ ⑤ $5$", "2"))  # two choices equal it
        self.assertIsNone(choice_for("$x$의 값을 구하시오.", "8"))

    def test_paths_are_numbered_in_place_and_the_rest_reported(self):
        output = {"paths": [{"id": "p1", "final_answer": "8"}, {"id": "p2", "final_answer": "⑤ sqrt(2)"},
                            {"id": "p3", "final_answer": "16"}, {"id": "p4", "final_answer": "proof"}]}
        left = number_choices(output, TEXT)
        self.assertEqual([path["final_answer"] for path in output["paths"]], ["③ 8", "⑤ sqrt(2)", "16", "proof"])
        self.assertEqual(len(left), 1)
        self.assertTrue(left[0].startswith("p3:"))
        self.assertEqual(number_choices({"paths": [{"id": "p1", "final_answer": "8"}]}, "값을 구하시오."), [])


if __name__ == "__main__":
    unittest.main()
