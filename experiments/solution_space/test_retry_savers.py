"""Rejections the code now repairs itself instead of paying for another model call (2027 수능 round: retries were 31%
of the cost; 39 of 254 recorded narration rejections and 32 of 150 figure rejections were only these)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from latex_input import latex_to_open
from open_checks import check_statement
from open_stages import checkable, normalize_prose, plain_register, register_problems
from scene import check_scene, decoration_note


class IntegralNotationTests(unittest.TestCase):
    def test_a_written_integral_is_read_as_the_grammar_reads_it(self):
        cases = {
            r"\int_0^2 (x^2-2x+1)\,dx": "integrate((x^2-2x+1),x,0,2)",
            r"\int_0^{\pi} x\sin 2x\,dx": "integrate(x*sin(2x),x,0,pi)",
            r"\int u\sqrt{1+3u^2}\,du": "integrate(u*sqrt(1+3u^2),u)",
        }
        for latex, grammar in cases.items():
            with self.subTest(latex=latex):
                self.assertIn(grammar, checkable(latex))

    def test_the_value_of_a_written_integral_is_checked(self):
        self.assertEqual(check_statement(checkable(r"\int_0^1 x^2\,dx=\frac{1}{3}"))[0], "pass")
        self.assertEqual(check_statement(checkable(r"\int_0^1 x^2\,dx=\frac{1}{2}"))[0], "fail")

    def test_a_true_value_written_with_pi_or_a_root_sign_is_not_refused(self):
        # 2027 수능 round with DeepSeek explore: $\cos 2\pi=1$ was read as pi*cos(2)=1, and 2√3 as the name sqrt3
        self.assertEqual(check_statement(checkable(r"\cos 2\pi=1"))[0], "pass")
        self.assertEqual(check_statement("2√3=sqrt(12)")[0], "pass")
        self.assertEqual(check_statement("3√2*√2=6")[0], "pass")

    def test_a_function_after_a_letter_is_a_product(self):
        self.assertEqual(latex_to_open(r"x\sin 2x"), "x*sin(2x)")
        self.assertIsNone(latex_to_open(r"\int_0 x\,dx"))  # one limit only: not read


class RegisterTests(unittest.TestCase):
    def test_polite_endings_become_the_plain_register(self):
        cases = {"a=5를 구합니다.": "a=5를 구한다.", "이 값은 양수입니다.": "이 값은 양수이다.",
                 "두 식이 같습니다.": "두 식이 같다.", "근을 얻습니다.": "근을 얻는다.", "이미 구했습니다.": "이미 구했다.",
                 "$x=1$입니다.": "$x=1$이다.", "답이 아닙니다.": "답이 아니다.", "12가 됩니다!": "12가 된다!"}
        for polite, plain in cases.items():
            with self.subTest(polite=polite):
                self.assertEqual(plain_register(polite), plain)
                self.assertEqual(register_problems("s1", normalize_prose(polite)), [])

    def test_ahnida_is_already_plain(self):
        # 20 recorded narrations were sent back for "found '니다'" in 아니다
        self.assertEqual(register_problems("s1", "그러므로 불연속점이 아니다."), [])
        self.assertTrue(register_problems("s1", "구하세요."))


class LengthAndApproximationTests(unittest.TestCase):
    def test_an_optional_check_that_alone_overruns_the_total_is_left_out(self):
        from doc_narration import legacy_plan, validate_document
        from test_doc_narration import PATH, SOURCE, make_doc
        plan = {**legacy_plan("standard"), "check": "optional"}
        plan["hard"] = {"concept": [1, 3], "full": [1, 4], "brief": [1, 2], "total": 2}
        _, document = validate_document(make_doc(), PATH, SOURCE, "standard", plan=plan)
        self.assertEqual(document["check"], "")  # concept 1 + step 1 + check 1 = 3 > 2: the check goes
        plan["hard"]["total"] = 1
        from contracts import ContractError
        with self.assertRaises(ContractError):  # still over without the check: the model rewrites
            validate_document(make_doc(), PATH, SOURCE, "standard", plan=plan)

    def test_a_rounded_reading_of_a_computed_value_is_not_a_stray_number(self):
        from open_stages import text_problems
        self.assertEqual(text_problems("s1", "오른쪽 끝은 약 0.37이므로 $3/10$은 그 안에 있다.", "r=(sqrt(3)-1)/2")[0], [])
        self.assertTrue(text_problems("s1", "오른쪽 끝은 약 0.52이다.", "r=(sqrt(3)-1)/2")[0])


class DecorationTests(unittest.TestCase):
    def test_only_the_models_own_decoration_is_dropped_without_asking_again(self):
        self.assertTrue(decoration_note("dropped point C: no step names it or uses its value"))
        self.assertTrue(decoration_note("dropped segment OC: a point it joins is not drawn"))
        self.assertTrue(decoration_note("renamed F' to F as the steps name it"))
        # A drawn point no step names may be one the steps call by another name: that still goes back
        self.assertFalse(decoration_note("dropped point K: no step or the problem names it"))
        self.assertFalse(decoration_note("dropped point K: stage 2 does not name it"))

    def test_an_untied_auxiliary_point_leaves_only_decoration_notes(self):
        point = lambda n, x, y, aux=False: {"name": n, "x": x, "y": y, "aux": aux, "show_coordinates": False, "stage": 0}
        output = {"draw": True, "caption": "", "axes": False, "stages": [], "polygons": [], "circles": [], "curves": [],
                  "regions": [], "marks": [], "aux": [], "on_curves": [],
                  "points": [point("O", "0", "0"), point("A", "2", "0"), point("P", "3", "0"),
                             point("Q", "4", "0"), point("C", "0", "1", True)],
                  "segments": [{"from": a, "to": b, "aux": aux, "length": "", "stage": 0}
                               for a, b, aux in (("O", "A", False), ("O", "P", False),
                                                 ("P", "Q", False), ("O", "C", True))]}
        steps = ["$\\overrightarrow{OA}$와 $\\overrightarrow{OP}$의 내적을 구한다.", "$\\overrightarrow{PQ}$의 방향 조건을 세운다."]
        cleaned = check_scene(output, steps=steps, drop_untied=True)
        self.assertTrue(cleaned["dropped"])
        self.assertTrue(all(decoration_note(note) for note in cleaned["dropped"]), cleaned["dropped"])


if __name__ == "__main__":
    unittest.main()
