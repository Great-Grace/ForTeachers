"""Proofs (2026-10-19 decision): released with a per-step checklist the teacher must confirm before approval."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from server.config import Config
from server.export_document import exportable
from server.harness import GenerationInput, LiveHarness
from server.models import APIError, Problem, User, Worksheet
from server.worksheets import reconcile_solution

STEPS = [{"id": "s1", "claim": "가정에서 두 삼각형이 합동이다.", "math": "", "checks": []},
         {"id": "s2", "claim": "대응각이 같으므로 결론이 성립한다.", "math": "", "checks": []}]


def generated(answer="proof", checks=(), pending=()):
    return SimpleNamespace(
        state="needs_review", checks=list(checks), document={}, narration=[], extracted={},
        human_review_pending=list(pending),
        selected_path={"id": "a", "name": "증명", "final_answer": answer, "steps": STEPS},
        provenance={"verification_level": "needs_review", "provider_results": [], "open_mode": True})


class ProofReleaseTests(unittest.TestCase):
    def generate(self, result):
        with tempfile.TemporaryDirectory() as tmp:
            harness = LiveHarness(Config(data_path=Path(tmp)), provider=MagicMock(is_dev=False))
            self.addCleanup(harness.close)
            harness.pipeline.generate = MagicMock(return_value=result)
            problem = Problem(id="p1", number="1", text="삼각형에서 두 각이 같음을 증명하시오.", confirmed=True)
            return harness.generate(User(id="t", email="t@example.com"),
                                    GenerationInput(problem=problem, key="job:p1", frame="standard"))

    def test_a_proof_is_released_with_one_unchecked_item_per_step(self):
        solution = self.generate(generated())
        self.assertEqual([(i.id, i.confirmed) for i in solution.proofReview], [("s1", False), ("s2", False)])
        self.assertEqual(solution.verification, "needs_review")
        self.assertTrue(any("증명은 자동으로 검증하지 않아요" in c.message for c in solution.checks))

    def test_other_unverified_solutions_stay_unreleased(self):
        for result in (generated(answer="7"),                                            # not a proof
                       generated(checks=[{"status": "fail", "target": "s1", "evidence": "x"}]),  # a failing check
                       generated(pending=["derived_source_conditions"])):               # guessed conditions
            with self.assertRaises(APIError) as caught:
                self.generate(result)
            self.assertEqual(caught.exception.code, "unverified_solution")


class ProofApprovalTests(unittest.TestCase):
    def setUp(self):
        self.solution = ProofReleaseTests.generate(self, generated())
        self.problem = Problem(id="p1", number="1", text="증명하시오.", confirmed=True, solution=self.solution)

    def edit(self, **update):
        return reconcile_solution(self.problem.model_copy(update={"solution": self.solution.model_copy(update=update)}),
                                  self.problem).solution

    def tick(self, ids):
        return [i.model_copy(update={"confirmed": i.id in ids}) for i in self.solution.proofReview]

    def test_approval_waits_for_every_step(self):
        with self.assertRaises(APIError) as caught:
            self.edit(status="approved", proofReview=self.tick({"s1"}))
        self.assertEqual(caught.exception.code, "proof_unconfirmed")
        approved = self.edit(status="approved", proofReview=self.tick({"s1", "s2"}))
        self.assertEqual(approved.status, "approved")

    def test_the_teacher_ticks_items_but_cannot_rewrite_or_drop_them(self):
        forged = [i.model_copy(update={"text": "아무거나", "confirmed": True}) for i in self.solution.proofReview][:1]
        kept = self.edit(proofReview=forged)
        self.assertEqual([(i.text, i.confirmed) for i in kept.proofReview],
                         [(self.solution.proofReview[0].text, True), (self.solution.proofReview[1].text, False)])

    def test_the_quick_answer_table_says_proof(self):
        from server.export_document import AnswerTable, worksheet_items
        worksheet = Worksheet(id="w", title="t", revision=1, updatedAt="", problems=[self.problem])
        table = next(item for item in worksheet_items(worksheet, "teacher", preview=True) if isinstance(item, AnswerTable))
        self.assertEqual([run.text for _, runs in table.rows[0] for run in runs], ["증명"])

    def test_export_refuses_an_unconfirmed_proof(self):
        approved_unticked = self.solution.model_copy(update={"status": "approved"})
        worksheet = Worksheet(id="w", title="t", revision=1, updatedAt="", problems=[
            self.problem.model_copy(update={"solution": approved_unticked})])
        with self.assertRaises(APIError):
            exportable(worksheet)


if __name__ == "__main__":
    unittest.main()


class TeacherWrittenTests(unittest.TestCase):
    def test_a_teacher_can_write_an_explanation_without_a_draft_but_cannot_claim_verification(self):
        from server.models import Check, Solution, Step
        from server.worksheets import TEACHER_WRITTEN
        bare = Problem(id="p1", number="1", text="3+4의 값을 구하시오.", confirmed=True)
        claimed = Solution(title="직접", summary="", steps=[Step(heading="더한다", body="3과 4를 더한다.", latex="3+4=7")],
                           finalAnswer="$7$", checks=[Check(status="pass", message="검증됨")], status="approved",
                           model="gpt", verification="verified")
        solution = reconcile_solution(bare.model_copy(update={"solution": claimed}), bare).solution
        self.assertEqual([(c.status, c.message) for c in solution.checks], [("warning", TEACHER_WRITTEN)])
        self.assertEqual((solution.model, solution.verification, solution.status), (None, None, "approved"))
        # Notes copied from the client's own checks are replaced by the server's
        from server.models import DocBlock
        noted = claimed.model_copy(update={"checks": [Check(id="c1", status="warning", message="수정한 해설입니다.")],
                                           "document": [DocBlock(id="c1", kind="teacher_note", edition="teacher",
                                                                 body="수정한 해설입니다.")]})
        document = reconcile_solution(bare.model_copy(update={"solution": noted}), bare).solution.document
        self.assertEqual([b.body for b in document if b.kind == "teacher_note"], [TEACHER_WRITTEN])


class SourceReviewTests(unittest.TestCase):
    """A misprint read as meant (user decision 2026-11-25): released, with the reading for the teacher to confirm."""

    def setUp(self):
        result = SimpleNamespace(
            state="draft_ready", checks=[], document={}, narration=[], human_review_pending=["derived_source_conditions"],
            extracted={"facts": [{"id": "f9", "key": "misprint", "origin": "derived", "evidence": "$m_p+M_p$",
                                  "value": "$m_p+M_q$"}]},
            selected_path={"id": "a", "name": "판별식", "final_answer": "③",
                           "steps": [{"id": "s1", "claim": "판별식을 쓴다.", "math": "", "checks": []}]},
            provenance={"verification_level": "cross_checked", "provider_results": [], "open_mode": True})
        self.problem = Problem(id="p1", number="9", text="... $m_p+M_p$의 값은?", confirmed=True)
        self.solution = ProofReleaseTests.generate(self, result)

    def edit(self, **update):
        return reconcile_solution(self.problem.model_copy(update={"solution": self.solution.model_copy(update=update)}),
                                  self.problem.model_copy(update={"solution": self.solution})).solution

    def test_the_reading_comes_with_the_draft_unticked(self):
        self.assertEqual([(i.id, i.confirmed) for i in self.solution.sourceReview], [("source-f9", False)])
        self.assertIn("$m_p+M_p$", self.solution.sourceReview[0].text)
        self.assertIn("$m_p+M_q$", self.solution.sourceReview[0].text)

    def test_a_bare_reading_renders_as_math_and_asks_the_teacher(self):
        # Given: the shape the live reader returned for one QA problem (evidence with trailing words, value without $)
        from server.solution_builder import source_review
        items = source_review({"facts": [{"id": "f7", "origin": "derived", "evidence": "$m_p+M_p$의 값은",
                                          "value": "m_p+M_q"}]})
        # Then: no broken particle, the meant reading is math, and the sentence asks rather than claims
        self.assertEqual(items[0].text, "원문 표기: $m_p+M_p$의 값은 → 읽은 조건: $m_p+M_q$. "
                                        "오타를 바로잡아 읽은 것이 맞는지 확인해 주세요.")

    def test_a_condition_the_released_solution_never_uses_becomes_a_review_item(self):
        # Given: the pipeline recorded a given condition no step cites (a condition read into the question)
        from server.solution_builder import source_review
        extracted = {"facts": [{"id": "f1", "origin": "explicit_text", "evidence": "x > 0", "value": "x > 0"},
                               {"id": "f2", "origin": "explicit_text", "evidence": "y = 2x", "value": "y = 2x"}]}
        # When
        items = source_review(extracted, ["f1"])
        # Then: one unticked item naming the unused condition as math, asking the teacher to compare
        self.assertEqual([(i.id, i.confirmed) for i in items], [("unused-f1", False)])
        self.assertEqual(items[0].text, "풀이에 쓰이지 않은 원문 조건: $x > 0$. 조건과 질문을 맞게 나누어 읽었는지 "
                                        "원문과 비교해 확인해 주세요.")
        self.assertEqual(source_review(extracted, None), [])

    def test_approval_waits_for_the_teacher_to_compare_it_with_the_original(self):
        with self.assertRaises(APIError) as caught:
            self.edit(status="approved")
        self.assertEqual(caught.exception.code, "source_unconfirmed")
        ticked = [i.model_copy(update={"confirmed": True}) for i in self.solution.sourceReview]
        self.assertEqual(self.edit(status="approved", sourceReview=ticked).status, "approved")


class FigureReviewTests(unittest.TestCase):
    def test_a_step_the_figure_does_not_bear_out_becomes_an_item_to_tick(self):
        from server.solution_builder import figure_review
        items = figure_review([{"step": "s2", "math": "AB=5", "figure": "4 ≠ 5"}, "junk"], {"s1": 1, "s2": 2})
        self.assertEqual([item.id for item in items], ["figure-s2"])
        self.assertIn("2단계", items[0].text)
        self.assertIn("$AB=5$", items[0].text)
        self.assertFalse(items[0].confirmed)
        self.assertEqual(figure_review(None, {}), [])
