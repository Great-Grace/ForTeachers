"""What a teacher's cross-check of the 2022 수능 worksheet asked of a verified solution (2026-12-13): a method the
class has learned, every quantity made by a formula a student can follow, a sentence that says what its formula
does, and a much shorter route shown beside the textbook one. Every problem and number here is made up for the
test; none is the exam's."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from audience import audience_reports
from contracts import CheckSpec, ExtractedFacts, GeneratedPath, GeneratedStep, GenerationRequest
from method_levels import move_reports
from open_verification import underived_quantities
from pipeline import HarnessPipeline
from problem_profile import alternative_for
from prose_checks import text_problems
from stage_replay import StageReplayProvider


def facts(*values):
    source = {"document_hash": "h", "page": 1, "crop": [0, 0, 1, 1], "text_span": None, "image_ref": None}
    return ExtractedFacts.from_dict({"problem_type": "open", "goal": "Find all real roots of the equation.",
                                     "unknowns": [], "multiple_problems": False,
                                     "facts": [{"id": f"f{i}", "key": "condition", "value": value,
                                                "origin": "explicit_text", "evidence": value, "source": source}
                                               for i, value in enumerate(values, 1)]})


def path(steps, path_id="p1", answer="2"):
    """steps: (math, role, claim, move)"""
    built = [GeneratedStep(f"s{i}", move, claim, math, [], [CheckSpec("reasoning", {}, ["f1"])], role=role)
             for i, (math, role, claim, move) in enumerate(steps, 1)]
    return GeneratedPath(path_id, "풀이", list(dict.fromkeys(s.move for s in built)), built, answer)


class MethodLevelTests(unittest.TestCase):
    def test_a_move_taught_after_the_class_is_refused_with_a_request_for_the_class_route(self):
        vectors = path([("vec(a)·vec(b)=3*4*cos(theta)", "key", "내적의 정의를 쓴다.", "dot_product")])
        failed = [r for r in audience_reports(vectors, "h2s1") if r.status == "fail"]
        self.assertIn(("p1/s1", "audience_method"), [(r.target, r.kind) for r in failed])
        self.assertTrue(any("method the class has learned" in r.evidence for r in failed), failed)

    def test_a_self_label_the_curriculum_leaves_out_is_left_to_the_classify_stage(self):
        # Recorded paths labelled the parabola's own definition 이심률; the path's label alone refuses nothing
        parabola = path([("x_A+p=3*p, x_A=2*p", "key", "포물선의 정의로 초점까지의 거리를 쓴다.", "eccentricity")])
        self.assertEqual(move_reports(parabola, "h3"), [])

    def test_a_move_taught_after_the_class_is_refused_and_one_taught_before_passes(self):
        vectors = path([("vec(a)·vec(b)=3*4*cos(theta)", "key", "내적의 정의를 쓴다.", "dot_product")])
        self.assertEqual([r.kind for r in move_reports(vectors, "h1s1")], ["audience_method"])
        self.assertEqual(move_reports(vectors, "h3"), [])
        # A move outside the curriculum catalog (math-v1, or a model's own word) is not judged
        own = path([("2*x=4, x=2", "compute", "푼다.", "solve")])
        self.assertEqual(move_reports(own, "m1s1"), [])


class UnderivedQuantityTests(unittest.TestCase):
    PROBLEM = "방정식 $9^x-10\\cdot 3^x+9=0$의 모든 실근의 합을 구하시오."

    def test_a_substitution_said_only_in_words_is_asked_for_in_the_math(self):
        skipped = path([("t^2-10*t+9=0", "key", "3^x=t로 놓으면 t에 대한 이차방정식이다.", "substitution"),
                        ("(t-1)*(t-9)=0, t=1 or t=9", "compute", "인수분해한다.", "factorization")])
        lines = underived_quantities(facts("9^x-10*3^x+9=0"), skipped, self.PROBLEM)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("p1/s1: t is used before", lines[0])
        shown = path([("t=3^x, t^2-10*t+9=0", "key", "3^x=t로 놓는다.", "substitution"),
                      ("(t-1)*(t-9)=0, t=1 or t=9", "compute", "인수분해한다.", "factorization")])
        self.assertEqual(underived_quantities(facts("9^x-10*3^x+9=0"), shown, self.PROBLEM), [])

    def test_a_setup_step_may_name_an_unknown(self):
        unknown = path([("x^3-3*x^2+5-k=(x-a)^2*(x-b)", "setup", "중근을 a라 놓는다.", "double_root_condition")])
        self.assertEqual(underived_quantities(facts("f(x)=x^3-3*x^2+5"), unknown, "f(x)=x^3-3x^2+5"), [])

    def test_vector_values_without_the_vectors_are_asked_for(self):
        # A direction vector's squared length and a dot product written as bare numbers, the vectors never written
        bare = path([("|vec(u)|^2=29", "compute", "방향벡터의 크기의 제곱이다.", "dot_product"),
                     ("vec(u)·vec(v)=-17", "compute", "두 방향벡터의 내적이다.", "dot_product")])
        lines = underived_quantities(facts("A(1, 0, 2)", "B(3, 5, 2)"), bare, "두 점 A(1, 0, 2), B(3, 5, 2)")
        self.assertTrue(any("p1/s1: u is used before" in line for line in lines), lines)
        self.assertTrue(any("p1/s2: v is used before" in line for line in lines), lines)
        written = path([("vec(u)=vec(AB)=(3-1, 5-0, 2-2)=(2, 5, 0)", "setup", "직선 AB의 방향벡터를 잡는다.",
                          "position_vector"),
                        ("|vec(u)|^2=2^2+5^2+0^2=29", "compute", "크기의 제곱을 구한다.", "dot_product")])
        self.assertEqual(underived_quantities(facts("A(1, 0, 2)", "B(3, 5, 2)"), written,
                                              "두 점 A(1, 0, 2), B(3, 5, 2)"), [])

    def test_a_vector_given_as_a_bare_candidate_is_asked_to_be_derived(self):
        guessed = path([("vec(n)=(2, 1, 2)", "key", "법선벡터의 후보를 먼저 잡으면 조건을 만족한다.", "vector_line_plane")])
        lines = underived_quantities(facts("A(1, 0, 0)"), guessed, "점 A(1, 0, 0)")
        self.assertTrue(any("candidate" in line for line in lines), lines)
        self.assertTrue(any("n is given a bare value" in line for line in lines), lines)
        # The critical points as candidates for an extreme value are ordinary words
        critical = path([("f'(x)=3*x^2-12=0, x=-2 or x=2", "key", "극값의 후보는 f'(x)=0인 x이다.", "derivative_sign")])
        self.assertEqual(underived_quantities(facts("f(x)=x^3-12*x"), critical, "f(x)=x^3-12x"), [])

    def test_a_value_from_a_computation_in_numbers_is_not_asked(self):
        counted = path([("C(8,3)=56", "compute", "8개에서 3개를 고른다.", "combination"),
                        ("56-10=46", "compute", "뺀다.", "routine_calculation")], answer="46")
        self.assertEqual(underived_quantities(facts("8 cards"), counted, "카드 8장 중 3장을 고른다."), [])


class SubstitutionSentenceTests(unittest.TestCase):
    def test_a_sentence_that_substitutes_a_letter_no_formula_gives_a_value_is_caught(self):
        seen = "양변을 x에 대하여 미분한다. g'(x)=2*x+3"
        problems, _, _ = text_problems("s2", "이 식에 $b$를 대입하면 $g'(x)=2x+3$이다.", seen, "g(x)=x^2+3x+b")
        self.assertTrue(any("says to substitute b" in problem for problem in problems), problems)
        problems, _, _ = text_problems("s2", "구한 $b$의 값을 대입하면 된다.", "b=4 g(1)=8", "g(x)=x^2+3x+b")
        self.assertFalse(any("substitute" in problem for problem in problems), problems)
        problems, _, _ = text_problems("s2", "$x$에 $2$를 대입하면 된다.", "g(2)=14", "g(x)=x^2+3x+4")
        self.assertFalse(any("substitute" in problem for problem in problems), problems)


class ShorterRouteTests(unittest.TestCase):
    def test_a_markedly_shorter_verified_route_is_shown_at_any_depth(self):
        cubic = path([(f"x={i}", "compute", "계산", "factor_theorem") for i in range(5)], "p1")
        symmetry = path([("6*x-x^2=9-(x-3)^2", "key", "대칭축 x=3", "quadratic_vertex"),
                         ("3+3=6", "compute", "계산", "routine_calculation")], "p2")
        self.assertEqual(alternative_for(cubic, [cubic, symmetry], "short").id, "p2")
        self.assertEqual(alternative_for(cubic, [cubic, symmetry], "standard").id, "p2")
        # A route about as long is still shown only in a deep explanation
        other = path([(f"y={i}", "compute", "계산", "coordinate_distance") for i in range(4)], "p3")
        self.assertIsNone(alternative_for(cubic, [cubic, other], "standard"))
        self.assertEqual(alternative_for(cubic, [cubic, other], "deep").id, "p3")


# ---- the explore stage asks once (a made-up exponential equation, its numbers changed)
EQUATION = "방정식 4^x-10·2^x+16=0의 모든 실근의 합을 구하시오."


def explore(first_math, *, second=False):
    steps = [{"id": "s1", "move": "substitution", "claim": "2^x를 t로 놓으면 t에 대한 이차방정식이다.", "math": first_math,
              "role": "key", "key": True},
             {"id": "s2", "move": "factorization", "claim": "인수분해한다.", "math": "(t-2)*(t-8)=0, t=2 or t=8",
              "role": "compute", "key": False},
             {"id": "s3", "move": "exponential_equation", "claim": "지수를 비교한다.",
              "math": "2^x=2 or 2^x=8, x=1 or x=3", "role": "compute", "key": False},
             {"id": "s4", "move": "routine_calculation", "claim": "두 근을 더한다.", "math": "1+3=4", "role": "check",
              "key": False}]
    for step in steps:
        step.update({"depends_on": [], "standard": "PRIOR",
                     "checks": [{"kind": "reasoning", "parameters": {}, "source_fact_ids": ["f1"]}]})
    paths = [{"id": "p1", "name": "치환", "moves": [], "final_answer": "4", "traps": [], "steps": steps}]
    if second:
        paths.append({"id": "p2", "name": "근과 계수의 관계", "moves": [], "final_answer": "4", "traps": [], "steps": [
            {"id": "s1", "move": "root_coefficient_relation", "claim": "두 근의 곱으로 지수의 합을 얻는다.",
             "math": "2^(x_1)*2^(x_2)=16, x_1+x_2=4", "role": "key", "key": True, "depends_on": [], "standard": "PRIOR",
             "checks": [{"kind": "reasoning", "parameters": {}, "source_fact_ids": ["f1"]}]}]})
    return {"paths": paths}


NARRATE = {"title": "지수방정식", "concept": "치환하여 이차방정식으로 푼다.", "mistakes": [], "check": "", "teacher_points": "",
           "alternative": {"path_id": "", "explanation": ""},
           "steps": [{"source_step_id": f"s{i}", "heading": heading, "explanation": text} for i, (heading, text) in
                     enumerate([("치환한다", "$2^x$를 $t$로 놓으면 $t$에 대한 이차방정식이 된다."),
                                ("인수분해한다", "인수분해하여 $t$의 값을 구한다."),
                                ("지수를 비교한다", "밑이 같으므로 지수를 비교한다."),
                                ("근을 더한다", "두 근을 더한다.")], 1)]}


def generate(explores, shortcut=""):
    source = {"crop": [0, 0, 1, 1], "document_hash": hashlib.sha256(EQUATION.encode()).hexdigest(), "image_ref": None,
              "page": 1, "text_span": None}
    outputs = {
        "extract": [{"audience": "h2s1", "goal": "모든 실근의 합", "multiple_problems": False, "problem_type": "open",
                     "unknowns": [], "facts": [{"evidence": "4^x-10·2^x+16=0", "id": "f1", "key": "condition",
                                                "origin": "explicit_text", "source": source,
                                                "value": "4^x-10*2^x+16=0"}]}],
        "crosscheck": [{"final_answer": "4", "shortcut": shortcut}] * 2,
        "explore": explores,
        "narrate": [NARRATE, NARRATE],
    }
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(outputs)
        calls = []
        invoke = provider.invoke
        provider.invoke = lambda call: (calls.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out")
        try:
            result = pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=EQUATION, direction={"audience": "h2s1"},
                mode="replay", teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="k"))
        finally:
            pipeline.store.close()
        return result, [call for call in calls if call.stage == "explore"]


def feedback_of(call):
    return json.loads(call.payload["input"][1]["content"][0]["text"])["repair_feedback"]


class ExploreAsksOnceTests(unittest.TestCase):
    def test_a_substitution_in_words_only_is_asked_for_once(self):
        result, explores = generate([explore("t^2-10*t+16=0"), explore("t=2^x, t^2-10*t+16=0")])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 2), result.reason)
        feedback = feedback_of(explores[1])
        self.assertIn("without the formula that makes it", feedback["error"])
        self.assertTrue(any("p1/s1: t is used before" in line for line in feedback["details"]), feedback)
        self.assertEqual(result.selected_path["steps"][0]["math"], "t=2^x, t^2-10*t+16=0")

    def test_a_repair_that_still_skips_it_keeps_the_verified_solution(self):
        result, explores = generate([explore("t^2-10*t+16=0"), explore("t^2-10*t+16=0")])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 2), result.reason)

    def test_a_shorter_route_the_independent_solver_took_is_asked_for_once(self):
        result, explores = generate([explore("t=2^x, t^2-10*t+16=0"), explore("t=2^x, t^2-10*t+16=0", second=True)],
                                    shortcut="두 근의 곱 16에서 지수의 합 4가 바로 나온다.")
        self.assertEqual(len(explores), 2, result.reason)
        feedback = feedback_of(explores[1])
        self.assertIn("shorter route", feedback["error"])
        self.assertTrue(any("두 근의 곱" in line for line in feedback["details"]), feedback)

    def test_no_shortcut_and_a_written_substitution_cost_no_second_call(self):
        result, explores = generate([explore("t=2^x, t^2-10*t+16=0")])
        self.assertEqual((result.state, len(explores)), ("draft_ready", 1), result.reason)


if __name__ == "__main__":
    unittest.main()
