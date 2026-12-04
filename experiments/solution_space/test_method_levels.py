"""Method catalog and per-step method classification: catalog integrity, level comparison, the classify output
contract, and the check inside the real pipeline (replayed stage outputs, no model calls)."""
import hashlib
import json
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import ContractError, GeneratedPath, GenerationRequest
from curriculum_levels import PRIOR, level_of
from method_levels import (
    CLASSIFY_SCHEMA,
    METHODS,
    check_classification,
    classify_context,
    method_level,
    method_reports,
)
from pipeline import HarnessPipeline
from stage_replay import StageReplayProvider


def path(path_id, *step_ids):
    return GeneratedPath.from_dict({"id": path_id, "name": "풀이", "moves": ["m"], "final_answer": "1", "steps": [
        {"id": s, "move": "m", "claim": "주장", "math": "", "depends_on": [], "checks": []} for s in step_ids]})


def fails(methods, audience):
    return [r.evidence for r in method_reports({("p1", "s1"): methods}, audience)]


class CatalogTests(unittest.TestCase):
    def test_every_entry_is_well_formed(self):
        ids = [m["id"] for m in METHODS]
        self.assertEqual(len(ids), len(set(ids)))
        for m in METHODS:
            self.assertRegex(m["id"], r"^[a-z][a-z0-9_]*$")
            self.assertTrue(m["name"] and m["hint"])
            if m["standard"] not in (None, PRIOR):
                level_of(m["standard"])  # a real 2022 standard code
            # Placements we decided ourselves, and methods outside the curriculum, say why
            self.assertEqual(m["basis"] == "judgment", m["standard"] is None or "note" in m, m["id"])
            self.assertEqual("note" in m, m["basis"] == "judgment", m["id"])

    def test_known_misplacements_from_the_judge_review_fail(self):
        # 중1-2 using the Pythagorean theorem, 중2-2 using the coordinate distance formula, 중3-2 using a circle
        # equation, 중3-1 using x=-b/(2a): all four were judge findings the operator-name check let through.
        self.assertEqual(len(fails(["pythagorean_theorem"], "m1s2")), 1)
        self.assertIn("중2-2", fails(["pythagorean_theorem"], "m1s2")[0])
        self.assertIn("공통수학2", fails(["coordinate_distance"], "m2s2")[0])
        self.assertIn("공통수학2", fails(["circle_equation"], "m3s2")[0])
        self.assertIn("공통수학1", fails(["vertex_formula"], "m3s1")[0])

    def test_methods_the_audience_has_learned_pass(self):
        self.assertEqual(fails(["pythagorean_theorem", "routine_calculation"], "m2s2"), [])
        self.assertEqual(fails(["quadratic_function_completing_square"], "m3s1"), [])
        self.assertEqual(fails(["coordinate_distance", "circle_equation"], "common2"), [])
        self.assertEqual(fails(["case_analysis"], "m1s1"), [])
        self.assertEqual(method_level("routine_calculation"), 0)

    def test_methods_outside_the_curriculum_always_fail(self):
        for audience in ("m3s2", "geometry"):
            self.assertIn("does not teach", fails(["power_of_point"], audience)[0])
        self.assertIsNone(method_level("eccentricity"))

    def test_the_classifier_sees_no_audience_or_levels(self):
        context = classify_context("문제", [path("p1", "s1")])
        text = json.dumps(context, ensure_ascii=False)
        self.assertNotIn("audience", text)
        self.assertNotIn("standard", text)
        self.assertIsNone(re.search(r"\[(9수|10공수|12)", text))
        self.assertEqual({tuple(sorted(m)) for m in context["method_catalog"]}, {("hint", "id", "name")})

    def test_senior_elective_entries_classify_at_the_grade_their_standard_sets(self):
        # Each case is a synthetic public-style problem and the step snippet a solver would write for it. The
        # entry is what CSAT senior-elective steps needed and the catalog lacked; before it existed the classify
        # contract rejected the id as unknown and the step had no grade.
        cases = [
            ("function_symmetry", "대수", "algebra", "common2",
             "함수 f(x)=x^3-x에 대하여 f(-x)의 값을 구하시오.",
             "f(-x)=-f(x)이므로 그래프는 원점에 대하여 대칭이다."),
            ("definite_integral_properties", "미적분Ⅰ", "calculus1", "common2",
             "기함수 f(x)에 대하여 정적분 \\int_{-1}^{1} f(x) dx의 값을 구하시오.",
             "구간을 나누고 대칭을 쓰면 정적분의 값이 0이다."),
            ("probability_density_function", "확률과 통계", "probability", "common2",
             "연속확률변수 X의 확률밀도함수가 f(x)=kx (0<=x<=2)일 때 k의 값을 구하시오.",
             "확률밀도함수의 정적분의 값이 1이므로 k를 구한다."),
            ("vector_triangle_inequality", "기하", "geometry", "calculus1",
             "두 벡터 a, b에 대하여 |a+b|의 최솟값을 구하시오.",
             "|a+b|는 |a|+|b| 이하이므로 등호가 성립할 때가 최솟값이다."),
        ]
        enum = CLASSIFY_SCHEMA["properties"]["steps"]["items"]["properties"]["methods"]["items"]["enum"]
        for method_id, course, has, has_not, problem, claim in cases:
            with self.subTest(method_id=method_id):
                paths = [GeneratedPath.from_dict({
                    "id": "p1", "name": "풀이", "moves": ["m"], "final_answer": "1",
                    "steps": [{"id": "s1", "move": "m", "claim": claim, "math": "", "depends_on": [],
                               "checks": []}]})]
                context = classify_context(problem, paths)
                self.assertEqual(context["problem_text"], problem)
                self.assertEqual(context["paths"][0]["steps"][0]["claim"], claim)
                self.assertIn(method_id, [m["id"] for m in context["method_catalog"]])
                self.assertIn(method_id, enum)  # the classifier may return it
                labels = check_classification(
                    {"steps": [{"path_id": "p1", "step_id": "s1", "methods": [method_id]}]}, paths)
                self.assertEqual(labels, {("p1", "s1"): [method_id]})
                self.assertEqual(fails([method_id], has), [])
                reports = fails([method_id], has_not)
                self.assertEqual(len(reports), 1, reports)
                self.assertIn(course, reports[0])


class ClassificationContractTests(unittest.TestCase):
    def setUp(self):
        self.paths = [path("p1", "s1", "s2")]

    def test_one_label_set_per_step(self):
        labels = check_classification({"steps": [
            {"path_id": "p1", "step_id": "s1", "methods": ["linear_equation", "linear_equation"]},
            {"path_id": "p1", "step_id": "s2", "methods": ["substitution_check"]}]}, self.paths)
        self.assertEqual(labels, {("p1", "s1"): ["linear_equation"], ("p1", "s2"): ["substitution_check"]})

    def test_each_defect_is_named_for_the_repair(self):
        bad = {"steps": [
            {"path_id": "p1", "step_id": "s1", "methods": ["not_a_method"]},
            {"path_id": "p1", "step_id": "s1", "methods": ["linear_equation"]},
            {"path_id": "p9", "step_id": "s1", "methods": ["linear_equation"]},
            {"path_id": "p1", "step_id": "s2", "methods": ["a", "b", "c", "d"]}]}
        with self.assertRaises(ContractError) as caught:
            check_classification(bad, self.paths)
        self.assertEqual(caught.exception.details, [
            "p1/s1: unknown methods ['not_a_method']", "p1/s1: labelled twice", "p9/s1: not a supplied step",
            "p1/s2: give one to three methods"])
        with self.assertRaises(ContractError) as caught:
            check_classification({"steps": []}, self.paths)
        self.assertEqual(caught.exception.details, ["p1/s1: missing", "p1/s2: missing"])


TEXT = "직각삼각형의 두 직각변의 길이가 2와 3일 때 빗변의 길이를 구하시오."
SOURCE = {"crop": [0, 0, 1, 1], "document_hash": hashlib.sha256(TEXT.encode()).hexdigest(), "image_ref": None,
          "page": 1, "text_span": None}


def explore(name, claim):
    return {"paths": [{"final_answer": "sqrt(13)", "id": "p1", "moves": ["solve"], "name": name, "steps": [
        {"checks": [{"kind": "reasoning", "parameters": {}, "source_fact_ids": ["f1"]}], "claim": claim,
         "depends_on": [], "id": "s1", "key": True, "math": "", "move": "solve", "standard": "PRIOR"}]}]}


COORDINATES = ("좌표로 거리 구하기", "두 점 (2,0), (0,3) 사이의 거리를 거리 공식으로 구한다.")
PYTHAGORAS = ("피타고라스 정리", "빗변의 제곱은 2의 제곱과 3의 제곱의 합이다.")


def stage_outputs(classify, explores):
    return {
        "extract": [{"audience": "m2s2", "goal": "빗변의 길이를 구한다.", "multiple_problems": False,
                     "problem_type": "open", "unknowns": [],
                     "facts": [{"evidence": "두 직각변의 길이가 2와 3", "id": "f1", "key": "condition",
                                "origin": "explicit_text", "source": SOURCE, "value": "legs 2 and 3"}]}],
        "crosscheck": [{"final_answer": "sqrt(13)"}],
        "explore": [explore(*e) for e in explores],
        "classify": classify,
        "narrate": [{"title": "빗변의 길이", "concept": "직각삼각형의 세 변 사이의 관계를 쓴다.", "mistakes": [],
                     "check": "", "teacher_points": "",
                     "steps": [{"source_step_id": "s1", "heading": "피타고라스 정리를 쓴다",
                                "explanation": "직각삼각형에서 두 직각변의 제곱의 합은 빗변의 제곱과 같으므로 직각변 2와 3을 넣어 빗변의 제곱을 구하고 양수인 제곱근을 택한다."}]}],
    }


def label(method):
    return {"steps": [{"path_id": "p1", "step_id": "s1", "methods": [method]}]}


def generate(classify, method_check=True, audience="m3s1", explores=(COORDINATES, PYTHAGORAS)):
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(stage_outputs(classify, explores))
        calls = []
        invoke = provider.invoke
        provider.invoke = lambda call: (calls.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out",
                                   method_check=method_check)
        try:
            result = pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=TEXT, direction={"audience": audience},
                mode="replay", teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="k"))
        finally:
            pipeline.store.close()
        return result, calls


class PipelineMethodCheckTests(unittest.TestCase):
    def test_a_path_above_the_audience_is_repaired_with_the_reason(self):
        result, calls = generate([label("coordinate_distance"), label("pythagorean_theorem")])
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.selected_path["name"], "피타고라스 정리")
        self.assertEqual(result.provenance["step_methods"], {"p1/s1": ["pythagorean_theorem"]})
        # crosscheck is asked on a background thread while explore runs (ADR-010), so when it lands among the calls
        # is a scheduling fact; what must hold is how many calls each stage made (one classify per explore attempt).
        self.assertEqual(Counter(c.stage for c in calls),
                         Counter({"extract": 1, "crosscheck": 1, "explore": 2, "classify": 2,
                                  "narrate": 1, "illustrate": 1}))
        # The first explore is rejected as above the audience; the second carries that reason back to the model.
        explores = [(json.loads(c.payload["input"][1]["content"][0]["text"]), c.input_hash)
                    for c in calls if c.stage == "explore"]
        repairs = [context["repair_feedback"] for context, _ in explores if "repair_feedback" in context]
        self.assertEqual(len(repairs), 1)
        self.assertTrue(any("coordinate_distance" in d and "공통수학2" in d for d in repairs[0]["details"]), repairs[0])
        self.assertEqual([r["failure_code"] for r in result.stage_records if r["stage"] == "explore"],
                         ["above_audience", None])
        # The explore records keep the explore call's own input, not the nested classify call's
        explore_hashes = {input_hash for _, input_hash in explores}
        records = [r for r in result.stage_records if r["stage"] == "explore"]
        self.assertEqual(len(records), 2)
        self.assertTrue(all(r["input_hash"] in explore_hashes for r in records), records)

    def test_a_method_added_for_the_electives_is_above_a_lower_audience(self):
        # 정적분의 성질 is 미적분Ⅰ (고2-2) work; a 고1 audience must not be given it, and the repair names the course.
        # (A 고2-1 class may: its ceiling is the end of 고2, ADR-006 amendment 3.)
        result, calls = generate([label("definite_integral_properties"), label("pythagorean_theorem")],
                                 audience="h1s2",
                                 explores=(("정적분의 성질", "정적분의 성질로 값을 구한다."), PYTHAGORAS))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.selected_path["name"], "피타고라스 정리")
        self.assertEqual(result.provenance["step_methods"], {"p1/s1": ["pythagorean_theorem"]})
        contexts = [json.loads(c.payload["input"][1]["content"][0]["text"])
                    for c in calls if c.stage == "explore"]
        repairs = [context["repair_feedback"] for context in contexts if "repair_feedback" in context]
        self.assertEqual(len(repairs), 1)
        details = json.dumps(repairs[0], ensure_ascii=False)
        self.assertIn("definite_integral_properties", details)
        self.assertIn("미적분Ⅰ", details)

    def test_a_failed_classification_lets_the_paths_through_and_says_so(self):
        broken = {"steps": []}
        result, calls = generate([broken, broken, label("pythagorean_theorem")])
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.selected_path["name"], "좌표로 거리 구하기")
        self.assertIn("method_check_unavailable", result.human_review_pending)
        # crosscheck runs on a background thread while explore asks (ADR-010), so where its call lands is scheduling.
        # Grade joins it before the method check, so it is always before the first classify; the rest is main-thread
        # order. (a triangle: drawn (F8))
        stages = [c.stage for c in calls]
        self.assertEqual(stages.count("crosscheck"), 1)
        self.assertLess(stages.index("crosscheck"), stages.index("classify"))
        self.assertEqual([s for s in stages if s != "crosscheck"],
                         ["extract", "explore", "classify", "classify", "narrate", "illustrate"])

    def test_only_grade_failures_after_the_repair_stop_as_above_audience(self):
        result, calls = generate([label("coordinate_distance"), label("coordinate_distance")],
                                 explores=(COORDINATES, COORDINATES))
        self.assertEqual((result.state, result.failure_code), ("needs_clarification", "above_audience"), result.reason)
        self.assertNotIn("narrate", [c.stage for c in calls])

    def test_an_answer_the_audience_cannot_write_is_above_it(self):
        # 중2-2 has the Pythagorean theorem but not square roots, so a hypotenuse of sqrt(13) is 중3 work,
        # however the steps are written (the 10-20 run dodged the step checks through similar triangles)
        result, calls = generate([], method_check=False, audience="m2s2", explores=(PYTHAGORAS, PYTHAGORAS))
        self.assertEqual((result.state, result.failure_code), ("needs_clarification", "above_audience"), result.reason)
        repair = json.loads([c for c in calls if c.stage == "explore"][1].payload["input"][1]["content"][0]["text"])
        self.assertIn("p1/answer audience: final answer uses sqrt which 중2-2 has not learned",
                      repair["repair_feedback"]["details"])

    def test_off_by_default_makes_no_classify_call(self):
        result, calls = generate([], method_check=False)
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertNotIn("classify", [c.stage for c in calls])
        self.assertNotIn("step_methods", result.provenance)


if __name__ == "__main__":
    unittest.main()
