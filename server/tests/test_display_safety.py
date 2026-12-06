"""What reaches the screen from the engine's own text: the one-line summary, claims used as labels, and formulas no
display can print."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from contracts import GenerationResult

from server.config import Config
from server.harness import GenerationInput, LiveHarness, checked_label
from server.models import Problem, User
from server.presentation import narration_markup


def step(step_id: str, claim: str, math: str) -> dict:
    return {"id": step_id, "move": "m", "claim": claim, "math": math, "depends_on": [],
            "checks": [{"kind": "identity", "parameters": {}, "source_fact_ids": []}]}


def solve(steps: list[dict], narration: list[dict], density: dict, document: dict | None = None,
          name: str = "이항하여 풀기", proof: bool = False):
    """The Solution the server builds from an engine result with these steps and narration rows."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        harness = LiveHarness(Config(data_path=Path(tmp_dir)), provider=MagicMock())
        try:
            result = GenerationResult(
                generation_id="run_1", state="draft_ready", teacher_id="teacher_test", policy_version=1,
                selected_path={"id": "p1", "name": name, "moves": ["m"], "steps": list(steps),
                               "final_answer": "proof" if proof else "4", "verified": True},
                narration=narration,
                document={"title": "일차방정식의 풀이", "frame": "standard", "concept": "", "mistakes": [], "check": "",
                          "teacher_points": "", **(document or {})},
                checks=[], provenance={"verification_level": "verified", "step_density": density, "audience": "m1s1",
                                       "open_mode": True})
            harness.pipeline.generate = MagicMock(return_value=result)
            return harness.generate(User(id="teacher_test", email="teacher@example.com"),
                                    GenerationInput(problem=Problem(id="prob_test", number="1", text="2*x + 3 = 11"),
                                                    key="k", frame="standard"))
        finally:
            harness.close()


def row(step_id: str, heading: str = "", explanation: str = "") -> dict:
    return {"source_step_id": step_id, "heading": heading, "explanation": explanation}


class SummaryTests(unittest.TestCase):
    STEPS = (step("s1", "Move the constant", "2*x = 8"), step("s2", "Divide by the coefficient", "x = 4"))

    def test_the_narrated_summary_is_the_solution_summary(self):
        solution = solve(self.STEPS, [row("s1"), row("s2")], {"s1": "fold", "s2": "fold"},
                         {"summary": "상수항을 이항한 뒤 $x$의 계수 2로 나누어 해를 구한다."})
        self.assertEqual(solution.summary, "상수항을 이항한 뒤 $x$의 계수 2로 나누어 해를 구한다.")

    def test_without_one_the_first_two_headings_are_joined_as_before(self):
        solution = solve(self.STEPS, [row("s1", "상수항을 이항한다.", "3을 우변으로 넘긴다."),
                                      row("s2", "계수로 나눈다.", "양변을 2로 나눈다.")], {"s1": "brief", "s2": "brief"})
        self.assertEqual(solution.summary, "상수항을 이항한다. → 계수로 나눈다.")

    def test_folded_steps_never_leave_bare_counters_in_the_summary(self):
        # Both opening steps are folded and their claims are English: the path's name says the approach
        folded = solve(self.STEPS, [row("s1"), row("s2")], {"s1": "fold", "s2": "fold"})
        self.assertEqual(folded.summary, "이항하여 풀기")
        # One of the two says something: that one alone, not "… → 풀이 2"
        half = solve(self.STEPS, [row("s1", "상수항을 이항한다.", "3을 우변으로 넘긴다."), row("s2")],
                     {"s1": "brief", "s2": "fold"})
        self.assertEqual(half.summary, "상수항을 이항한다.")
        # Nothing to say in the opening or the name: the first step further on that says anything
        steps = [*self.STEPS, step("s3", "Check", "2*4 + 3 = 11")]
        later = solve(steps, [row("s1"), row("s2"), row("s3", "원래 식에 대입한다.", "구한 값을 넣어 확인한다.")],
                      {"s1": "fold", "s2": "fold", "s3": "brief"}, name="Isolate and divide")
        self.assertEqual(later.summary, "원래 식에 대입한다.")
        # Nothing at all: empty rather than counters
        silent = solve(self.STEPS, [row("s1"), row("s2")], {"s1": "fold", "s2": "fold"}, name="Isolate and divide")
        self.assertEqual(silent.summary, "")
        for solution in (folded, half, later, silent):
            self.assertNotIn("풀이 1", solution.summary)
            self.assertNotIn("풀이 2", solution.summary)


class ClaimLabelTests(unittest.TestCase):
    def test_a_claim_is_a_label_only_when_it_passes_the_narration_checks(self):
        seen, source = "2*x = 8", "2*x + 3 = 11"
        self.assertEqual(checked_label("상수항을 이항한다", seen, source), "상수항을 이항한다")
        # A polite ending is rewritten in the plain register rather than refused
        self.assertEqual(checked_label("상수항을 이항합니다", seen, source), "상수항을 이항한다")
        # A formula in it is put in dollars, checked true and shown as display LaTeX
        self.assertEqual(checked_label("$2*x=8$로 정리한다", seen, source), "$2 x = 8$로 정리한다")
        for refused in ("Expand log2 720 = 4 + 2 log2 3",          # English
                        "t<=3이면 a*r^2/4=4보다 작다",              # grammar outside dollars
                        "s1의 결과를 정리한다",                      # an internal id
                        "양변에 37을 더한다",                        # a number from nowhere
                        "$2+2=5$임을 이용한다",                      # a false formula
                        "$x \\oplus 2$로 정리한다",                  # notation no check or display reads
                        "양변을 3sqrt(7)로 나눈다",                  # a grammar function in the sentence
                        "상수항을 이항하세요",                       # register
                        "식을 정리한다.}",                           # a stray brace
                        ""):
            with self.subTest(claim=refused):
                self.assertIsNone(checked_label(refused, seen, source))

    def test_a_formula_check_that_cannot_run_refuses_the_label(self):
        with patch("open_checks.bounded", return_value=None):
            self.assertIsNone(checked_label("$2*x=8$로 정리한다", "2*x = 8", "2*x + 3 = 11"))

    def test_a_proof_checklist_names_a_folded_step_by_its_checked_claim_or_a_neutral_label(self):
        steps = [step("s1", "양변에서 3을 뺀다", "2*x = 8"), step("s2", "$2+2=5$를 쓴다", "x = 4")]
        solution = solve(steps, [row("s1"), row("s2")], {"s1": "fold", "s2": "fold"}, proof=True)
        self.assertEqual([item.text for item in solution.proofReview],
                         ["1단계 · 양변에서 3을 뺀다: 근거와 논리가 맞다", "2단계 · 풀이 2: 근거와 논리가 맞다"])

    def test_an_unchecked_path_name_is_not_the_title(self):
        steps = [step("s1", "Move the constant", "2*x = 8")]
        solution = solve(steps, [row("s1")], {"s1": "fold"}, {"title": ""}, name="$2+2=5$로 풀기")
        self.assertEqual(solution.title, "풀이")


class UnreadableFormulaTests(unittest.TestCase):
    def test_grammar_mixed_into_latex_is_shown_in_the_reading_that_was_checked(self):
        self.assertEqual(narration_markup(r"값은 $\cos(A)=2sqrt(3)/5$이다."),
                         r"값은 $\cos {A} = \frac{2 \sqrt{3}}{5}$이다.")

    def test_a_closing_brace_without_a_partner_is_dropped(self):
        self.assertEqual(narration_markup("$x^2}$을 전개한다."), "$x^{2}$을 전개한다.")
        self.assertEqual(narration_markup(r"$\overline{AB}=3}$이다."), r"$\overline{AB}=3$이다.")

    def test_what_no_display_can_print_is_plain_text_without_dollars(self):
        for raw, shown in ((r"$\sqrt{2$", "sqrt2"), ("$vec(a).vec(b)$", "vec(a).vec(b)"), ("$x->oo$", "x->oo")):
            with self.subTest(raw=raw):
                self.assertEqual(narration_markup(f"식 {raw} 을 본다."), f"식 {shown} 을 본다.")

    def test_display_latex_stays_as_written(self):
        for kept in (r"$\frac{1}{2}x$", r"$P(A\cap B)$", r"$\triangle ABC$", r"$\angle A=90^\circ$", r"$\le$",
                     r"$x \in \mathbb{R}$", r"$\int_{0}^{1} x^{2}\, dx = \frac{1}{3}$", "$ABCD$"):
            with self.subTest(kept=kept):
                self.assertEqual(narration_markup(kept), kept)

    def test_markup_already_made_is_not_changed_by_a_second_pass(self):
        for text in ("$C(5,2)=10$", "$log(5,10)~=0.70$", "$integrate(x^2,x,0,1)=1/3$", "$x<=3 or x>=5$",
                     "$sum(k^2,k,1,n)$", "$limit(1/x,x,oo)=0$", "$|x-1|<3$"):
            with self.subTest(text=text):
                once = narration_markup(text)
                self.assertEqual(narration_markup(once), once)

    def test_stray_braces_in_a_sentence_are_not_printed(self):
        self.assertEqual(narration_markup("양변을 정리한다.}"), "양변을 정리한다.")
        self.assertEqual(narration_markup("값을 구한다.{} 따라서 $x=2$이다."), "값을 구한다. 따라서 $x = 2$이다.")
        self.assertEqual(narration_markup("집합 {1, 2, 3}의 원소이다."), "집합 {1, 2, 3}의 원소이다.")


if __name__ == "__main__":
    unittest.main()
