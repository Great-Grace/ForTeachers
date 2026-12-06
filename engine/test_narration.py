import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contracts import ContractError, GeneratedPath, GeneratedStep
from pipeline import HarnessPipeline

STEP = GeneratedStep(id="s1", move="isolate_term", claim="상수항을 이항한다", math="2*x = 8", depends_on=[], checks=[])
PATH = GeneratedPath(id="p1", name="이항", moves=["isolate_term"], steps=[STEP], final_answer="4")
SOURCE = "방정식 2x + 3 = 11의 해를 구하시오."


def narrate(text, source=SOURCE):
    return HarnessPipeline._narration({"steps": [{"source_step_id": "s1", "explanation": text}]}, PATH, source)


QUAD = GeneratedPath(id="p2", name="근의 공식", moves=["quadratic_formula"], final_answer="[-2, 0.5]", steps=[
    GeneratedStep(id="a", move="discriminant", claim="판별식을 계산한다", math="3^2-4*2*(-2)=25", depends_on=[], checks=[]),
    GeneratedStep(id="b", move="quadratic_formula", claim="해를 정리한다", math="[-2,0.5]", depends_on=["a"], checks=[])])


def narrate_quad(first, second):
    rows = [{"source_step_id": "a", "explanation": first}, {"source_step_id": "b", "explanation": second}]
    return HarnessPipeline._narration({"steps": rows}, QUAD, "이차방정식 2x² + 3x - 2 = 0의 해를 구하시오.")


class NarrationTests(unittest.TestCase):
    def test_numbers_from_earlier_steps_are_allowed(self):
        self.assertEqual(len(narrate_quad("판별식은 25입니다", "판별식 25의 제곱근을 써서 정리합니다")), 2)

    def test_numbers_from_later_steps_are_rejected(self):
        with self.assertRaises(ContractError):
            narrate_quad("두 해는 0.5와 음수입니다", "정리합니다")

    def test_numbers_from_problem_text_are_allowed(self):
        self.assertEqual(len(narrate("양변에서 3을 빼서 11에서 3을 덜어 낸다")), 1)

    def test_numbers_absent_from_problem_and_step_are_rejected(self):
        with self.assertRaises(ContractError):
            narrate("양변을 17로 나눈다")

    def test_problem_numbers_rejected_without_source_text(self):
        with self.assertRaises(ContractError):
            narrate("양변에서 11을 뺀다", source="")

    def test_equations_still_rejected(self):
        with self.assertRaises(ContractError):
            narrate("2x = 8 이 된다")


if __name__ == "__main__":
    unittest.main()
