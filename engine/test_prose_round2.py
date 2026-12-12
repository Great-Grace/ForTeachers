"""Second judged round of 2027-09 (re-narrated v5): the page drops a check step that only substitutes the answer
back, a folded step keeps a short title, a caution whose wrong example is the solution's own formula is left out, the
standard frame checks only what no caution already shows, every figure carries a caption, the stage cap follows the
form, and the screen reads point names from the problem text like the page."""
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import GeneratedPath, GeneratedStep, GenerationResult
from doc_narration import (
    _repair_structure,
    density_instructions,
    explanation_plan,
    frame_instructions,
    plan_instructions,
    validate_document,
)
from open_verification import OPEN_CONTRACT
from scene import STAGE_CAPS, stage_cap

from server.config import Config
from server.harness import GenerationInput, LiveHarness
from server.models import Problem, User
from server.presentation import narration_markup

UNKNOWN = "ZZ-not-a-code"


def step(step_id, math, role="compute", key=False, claim="값을 구한다"):
    return GeneratedStep(id=step_id, move="compute", claim=claim, math=math, depends_on=[], checks=[],
                         standard=UNKNOWN, key=key, role=role)


def path(*steps, traps=None):
    return GeneratedPath(id="p1", name="풀이", moves=["compute"], steps=list(steps), final_answer="3",
                         traps=list(traps or []))


def raw(step_id, claim, math, role="compute"):
    return {"id": step_id, "move": "m", "claim": claim, "math": math, "depends_on": [], "role": role,
            "checks": [{"kind": "identity", "parameters": {}, "source_fact_ids": []}]}


def row(step_id, heading="", explanation=""):
    return {"source_step_id": step_id, "heading": heading, "explanation": explanation}


def solve(steps, narration, density, frame="standard", answer="3", document=None, text="2*x + 3 = 9",
          traps=None):
    """The Solution the server builds from an engine result with these steps and narration rows."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        harness = LiveHarness(Config(data_path=Path(tmp_dir)), provider=MagicMock())
        try:
            result = GenerationResult(
                generation_id="run_1", state="draft_ready", teacher_id="teacher_test", policy_version=1,
                selected_path={"id": "p1", "name": "이항하여 풀기", "moves": ["m"], "steps": list(steps),
                               "final_answer": answer, "verified": True, "traps": list(traps or [])},
                narration=narration,
                document={"title": "일차방정식의 풀이", "frame": frame, "concept": "", "mistakes": [], "check": "",
                          "teacher_points": "", **(document or {})},
                checks=[], provenance={"verification_level": "verified", "step_density": density,
                                       "audience": "m1s1", "open_mode": True})
            harness.pipeline.generate = MagicMock(return_value=result)
            return harness.generate(User(id="teacher_test", email="teacher@example.com"),
                                    GenerationInput(problem=Problem(id="prob_test", number="1", text=text),
                                                    key="k", frame=frame))
        finally:
            harness.close()


def step_blocks(solution):
    return [block for block in solution.document if block.kind == "step"]


class CheckStepAssemblyTests(unittest.TestCase):
    STEPS: ClassVar[list] = [raw("s1", "상수항을 이항한다", "2*x = 6"), raw("s2", "계수로 나눈다", "x = 6/2 = 3"),
             raw("s3", "답을 원래 식에 넣어 확인한다", "2*3 + 3 = 9", role="check")]
    ROWS: ClassVar[list] = [row("s1", "상수항을 이항한다.", "3을 우변으로 넘긴다."), row("s2", "계수로 나눈다.", "양변을 2로 나눈다."),
            row("s3", "구한 값을 대입해 확인한다.", "원래 식에 넣어 본다.")]
    DENSITY: ClassVar[dict] = {"s1": "brief", "s2": "brief", "s3": "brief"}

    def test_the_standard_page_leaves_out_a_step_that_only_substitutes_the_answer_back(self):
        solution = solve(self.STEPS, self.ROWS, self.DENSITY)
        self.assertEqual([block.id for block in step_blocks(solution)], ["s1", "s2"])
        # the engine's check stays: the recheck reference still holds the step
        self.assertIn("s3", solution.reference.steps)

    def test_the_lesson_and_mistakes_pages_keep_it(self):
        for frame in ("lesson", "mistakes"):
            with self.subTest(frame=frame):
                solution = solve(self.STEPS, self.ROWS, self.DENSITY, frame=frame)
                self.assertEqual([block.id for block in step_blocks(solution)], ["s1", "s2", "s3"])

    def test_a_check_step_that_reaches_the_answer_is_kept(self):
        # Before this round every step was shown; a check step is often where the answer is computed
        steps = [raw("s1", "상수항을 이항한다", "2*x = 6"), raw("s2", "계수로 나누어 답을 얻는다", "x = 6/2 = 3", role="check")]
        solution = solve(steps, self.ROWS[:2], {"s1": "brief", "s2": "brief"})
        self.assertEqual([block.id for block in step_blocks(solution)], ["s1", "s2"])

    def test_a_check_step_with_a_trap_or_a_caution_is_kept(self):
        trap = [{"kind": "extraneous_root", "note": "음수 근은 버린다", "step_id": "s3"}]
        self.assertEqual(len(step_blocks(solve(self.STEPS, self.ROWS, self.DENSITY, traps=trap))), 3)
        caution = {"mistakes": [{"step_id": "s3", "category": "condition", "text": "대입을 빠뜨리지 않는다.",
                                 "wrong_math": ""}]}
        self.assertEqual(len(step_blocks(solve(self.STEPS, self.ROWS, self.DENSITY, document=caution))), 3)


class FoldedTitleTests(unittest.TestCase):
    def test_a_folded_step_takes_its_written_title_or_its_checked_claim(self):
        steps = [raw("s1", "상수항을 이항한다", "2*x = 6"), raw("s2", "계수로 나눈다", "x = 6/2 = 3")]
        written = solve(steps, [row("s1", "상수항을 이항한다.", "3을 넘긴다."), row("s2", "양변을 나눈다.")],
                        {"s1": "brief", "s2": "fold"})
        self.assertEqual(step_blocks(written)[1].heading, "양변을 나눈다.")
        self.assertFalse(step_blocks(written)[1].body)
        claimed = solve(steps, [row("s1", "상수항을 이항한다.", "3을 넘긴다."), row("s2")], {"s1": "brief", "s2": "fold"})
        self.assertEqual(step_blocks(claimed)[1].heading, "계수로 나눈다")

    def test_a_title_that_fails_the_checks_is_not_shown(self):
        # Before: always empty. Now still empty when neither the title nor the claim passes the label checks
        steps = [raw("s1", "상수항을 이항한다", "2*x = 6"), raw("s2", "Divide by 2", "x = 6/2 = 3")]
        solution = solve(steps, [row("s1", "상수항을 이항한다.", "3을 넘긴다."), row("s2", "양변에 37을 곱한다.")],
                         {"s1": "brief", "s2": "fold"})
        self.assertEqual(step_blocks(solution)[1].heading, "")

    def test_the_engine_keeps_a_fold_title_and_empties_its_explanation(self):
        selected = path(step("s1", "x+1=4, x=3"), step("s2", "y=x+2=5"))
        output = {"steps": [row("s1", "더한 수를 뺀다.", "양변에서 1을 뺀다."), row("s2", "값을 더한다.", "2를 더한다.")]}
        _repair_structure(output, selected, {"s1": "brief", "s2": "fold"})
        self.assertEqual(output["steps"][1], row("s2", "값을 더한다.", ""))


class CautionTests(unittest.TestCase):
    SOURCE = "어떤 수에 1을 더하면 4가 된다. 그 수를 구하시오."

    def doc(self, wrong_math):
        return {"title": "더하기를 되돌리는 풀이", "concept": "더한 수는 빼서 되돌린다.", "check": "",
                "teacher_points": "더하기와 빼기의 관계를 짚도록 지도한다.",
                "steps": [row("s1", "더한 수를 뺀다.", "양변에서 1을 뺀다.")],
                "mistakes": [{"step_id": "s1", "category": "arithmetic", "text": "1을 더하는 실수를 한다.",
                              "wrong_math": wrong_math}]}

    def run_doc(self, wrong_math):
        selected = path(step("s1", "x+1=4, x=3"), traps=[{"kind": "sign_condition", "note": "부호", "step_id": "s1"}])
        plan = explanation_plan(selected, "standard", "short", {"s1": "full"})
        return validate_document(self.doc(wrong_math), selected, self.SOURCE, "standard", {"s1": "full"}, plan)[1]

    def test_a_wrong_example_that_is_the_solutions_own_formula_drops_the_caution(self):
        self.assertEqual(self.run_doc("x = 3")["mistakes"], [])

    def test_a_wrong_example_that_differs_keeps_the_caution(self):
        mistakes = self.run_doc("x = 5")["mistakes"]
        self.assertEqual([m["wrong_math"] for m in mistakes], ["x = 5"])
        self.assertEqual(len(self.run_doc("")["mistakes"]), 1)


class CheckPlanTests(unittest.TestCase):
    def plan(self, frame, depth, traps):
        selected = path(step("s1", "x=1"), step("s2", "x=2"), step("s3", "x=3"))
        return explanation_plan(selected, frame, depth, {"s1": "full", "s2": "full", "s3": "full"}, traps=traps)

    def test_the_standard_frame_does_not_check_what_a_caution_already_shows(self):
        trap = [{"kind": "extraneous_root", "note": "버린다", "step_id": "s2"}]
        plan = self.plan("standard", "deep", trap)
        self.assertEqual(([c["step_id"] for c in plan["cautions"]], plan["check"]), (["s2"], "optional"))

    def test_an_unshown_check_trap_still_requires_it(self):
        traps = [{"kind": "sign_condition", "note": "a", "step_id": "s1"},
                 {"kind": "extraneous_root", "note": "b", "step_id": "s2"}]
        self.assertEqual(self.plan("standard", "short", traps)["check"], "required")

    def test_lesson_and_mistakes_keep_their_required_check(self):
        trap = [{"kind": "extraneous_root", "note": "버린다", "step_id": "s2"}]
        self.assertEqual(self.plan("lesson", "deep", trap)["check"], "required")
        self.assertEqual(self.plan("mistakes", "deep", trap)["check"], "required")


class InstructionTests(unittest.TestCase):
    def test_the_explanation_says_where_each_new_number_comes_from(self):
        text = frame_instructions("standard")
        self.assertIn("first appears in a step's formula", text)
        for term in ("법선", "홀수 차수", "신발끈"):
            self.assertIn(term, text)
        self.assertIn("법선", OPEN_CONTRACT["step_math"])

    def test_a_check_and_a_caution_add_something(self):
        selected = path(step("s1", "x=1"), traps=[{"kind": "sign_condition", "note": "부호", "step_id": "s1"}])
        text = plan_instructions(explanation_plan(selected, "standard", "deep", {"s1": "full"}))
        self.assertIn("never a formula of the solution", text)
        self.assertIn("never repeats a caution", frame_instructions("standard"))
        self.assertIn("short Korean title", density_instructions({}))

    def test_the_instructions_say_what_the_2022_dogfood_run_had_to_guess(self):
        # 2026-12-13: how sentences are counted, the formula_shown exception, which ids a move uses, which form the
        # encoded fields take, how a printed blank is written and when a figure is needed
        from contracts import JSON_VALUE
        from doc_narration import _sentence_count
        from open_stages import CROSSCHECK_SCHEMA
        from page_transcription import TRANSCRIBE_TASK
        selected = path(step("s1", "x=1"))
        text = plan_instructions(explanation_plan(selected, "standard", "standard", {"s1": "full"}))
        self.assertIn("A sentence ends at . ! or ? followed by a space or the end of the field", text)
        self.assertIn("title, headings, teacher_points and summary are not counted", text)
        self.assertEqual(_sentence_count("값은 $x=1.5$이다. 따라서 답이다! 끝"), 3)  # as the instruction says
        self.assertIn("The one exception is a step marked formula_shown false", frame_instructions("standard"))
        self.assertIn("method_catalog", OPEN_CONTRACT["moves"])
        self.assertIn("allowed_methods", OPEN_CONTRACT["moves"])
        self.assertIn("② 800", OPEN_CONTRACT["final_answer"])
        self.assertIn("② 800", CROSSCHECK_SCHEMA["properties"]["final_answer"]["description"])
        for example in ("fact.value", "check.parameters: {}", "final_answer"):
            self.assertIn(example, JSON_VALUE["description"])
        self.assertIn(r"$\boxed{(가)}$", TRANSCRIBE_TASK)
        self.assertIn("only shows where things are", TRANSCRIBE_TASK)


class FigureTests(unittest.TestCase):
    def test_stage_caps_follow_the_form(self):
        # Standard stays at three: two folded three recorded scenes into a rejection (aux elements judged against
        # the earlier step's text), and a cap must never add a rejection
        self.assertEqual(STAGE_CAPS, {"standard": 3, "mistakes": 3, "lesson": 5})
        self.assertEqual((stage_cap("standard"), stage_cap("lesson"), stage_cap("lesson", 2)), (3, 5, 2))

    def test_the_pipeline_passes_the_form_to_every_scene_check(self):
        import pipeline

        # The pipeline calls check_scene and salvage_scene in one place: the bound pair below
        source = (Path(__file__).resolve().parent / "pipeline.py").read_text(encoding="utf-8")
        self.assertEqual((source.count("check_scene("), source.count("salvage_scene(")), (1, 1))
        seen = []
        facts = MagicMock(facts=[MagicMock(value="x^2/4 + y^2 = 1")])
        selected = MagicMock(steps=[MagicMock(id="s1", math="y = 2x")])
        with unittest.mock.patch.object(pipeline, "check_scene", lambda *a, **k: seen.append(k)), \
                unittest.mock.patch.object(pipeline, "salvage_scene", lambda *a, **k: seen.append(k)):
            check, salvage = pipeline._scene_checks(selected, facts, "", ["s"], frame="lesson", max_frames=5)
            check({}, drop_untied=True)
            salvage({})
        # both pass the form and the conics the problem states (a conic drawn from its equation, 2026-11-21)
        self.assertEqual([(k["frame"], bool(k["conics"]), k["max_frames"]) for k in seen], [("lesson", True, 5)] * 2)


class ScreenPointTests(unittest.TestCase):
    def test_the_screen_reads_point_names_from_the_problem(self):
        problem = "삼각형 ABC에서 선분 BC의 길이를 구하시오."
        self.assertIn("\\overline{BC}", narration_markup("길이는 $B C = 6$이다.", problem))
        # without the problem text the sentence alone names no point: as before
        self.assertNotIn("\\overline", narration_markup("길이는 $B C = 6$이다."))


if __name__ == "__main__":
    unittest.main()
