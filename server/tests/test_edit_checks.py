"""Tests for CAS-based solution edit checks and acknowledgment workflows."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from server.models import APIError, Check, DocBlock, Problem, Solution, SolutionReference, Step
from server.presentation import reference_answer
from server.worksheets import reconcile_solution


class EditChecksTests(unittest.TestCase):
    def setUp(self):
        self.ref = SolutionReference(answer="x = 2", steps={"s1": "x + 10 = 12"})
        self.original_solution = Solution(
            title="일차방정식",
            summary="이항 후 정리합니다.",
            steps=[Step(id="s1", heading="이항", body="양변에서 10을 뺍니다.", latex="x + 10 = 12")],
            finalAnswer="x = 2",
            checks=[Check(id="c1", status="pass", message="초기 검산 완료")],
            status="draft",
            document=[
                DocBlock(id="s1", kind="step", heading="이항", body="양변에서 10을 뺍니다.", latex="x + 10 = 12"),
                DocBlock(id="ans", kind="answer", body="x = 2"),
            ],
            reference=self.ref,
        )
        self.original_problem = Problem(
            id="p1", number="1", text="x + 10 = 12", confirmed=True, solution=self.original_solution,
        )

    def test_step_latex_equivalent_passes(self):
        # Given: s1 with reference formula 'x + 10 = 12'
        new_doc = [
            DocBlock(id="s1", kind="step", heading="이항", body="양변에서 10을 뺍니다.", latex="x = 12 - 10"),
            DocBlock(id="ans", kind="answer", body="x = 2"),
        ]
        new_solution = self.original_solution.model_copy(update={"document": new_doc})
        new_problem = self.original_problem.model_copy(update={"solution": new_solution})

        # When: teacher changes s1 to equivalent formula 'x = 12 - 10'
        result = reconcile_solution(new_problem, self.original_problem)

        # Then: check passes with same solutions message
        self.assertTrue(any(c.status == "pass" and "해가 같아요" in c.message for c in result.solution.checks))

    def test_step_latex_non_equivalent_fails(self):
        # Given: s1 with reference formula 'x + 10 = 12'
        new_doc = [
            DocBlock(id="s1", kind="step", heading="이항", body="양변에서 10을 뺍니다.", latex="x + 10 = 13"),
            DocBlock(id="ans", kind="answer", body="x = 2"),
        ]
        new_solution = self.original_solution.model_copy(update={"document": new_doc})
        new_problem = self.original_problem.model_copy(update={"solution": new_solution})

        # When: teacher changes s1 to different formula 'x + 10 = 13'
        result = reconcile_solution(new_problem, self.original_problem)

        # Then: check fails with different solutions message
        self.assertTrue(any(c.status == "fail" and "해가 원래 풀이와 달라요" in c.message for c in result.solution.checks))

    def test_numeric_identity_step_passes_on_holding_alone(self):
        # Given: a reference step that is a numeric identity (no variable to compare solution sets with)
        ref = SolutionReference(answer="48 pi", steps={"s1": "2 * 9 pi + 30 pi = 48 pi"})
        original = self.original_solution.model_copy(update={
            "finalAnswer": "$48 \\pi$", "reference": ref,
            "steps": [Step(id="s1", heading="겉넓이", body="밑넓이 둘과 옆넓이를 더한다.", latex="2 \\cdot 9 \\pi + 30 \\pi = 48 \\pi")],
            "document": [DocBlock(id="s1", kind="step", heading="겉넓이", body="밑넓이 둘과 옆넓이를 더한다.",
                                  latex="2 \\cdot 9 \\pi + 30 \\pi = 48 \\pi"),
                         DocBlock(id="ans", kind="answer", body="$48 \\pi$")]})
        original_problem = self.original_problem.model_copy(update={"solution": original})
        for latex, status, phrase in (("18 \\pi + 30 \\pi = 48 \\pi", "pass", "계산이 맞아요"),
                                      ("18 \\pi + 30 \\pi = 50 \\pi", "fail", "성립하지 않아요")):
            edited = original.model_copy(update={"document": [
                DocBlock(id="s1", kind="step", heading="겉넓이", body="밑넓이 둘과 옆넓이를 더한다.", latex=latex, edited=True),
                DocBlock(id="ans", kind="answer", body="$48 \\pi$")]})
            # When: the teacher rewrites the identity, correctly and then wrongly
            result = reconcile_solution(original_problem.model_copy(update={"solution": edited}), original_problem)
            # Then: holding alone decides; no "could not compare" warning
            checks = [(c.status, c.message) for c in result.solution.checks]
            self.assertTrue(any(c[0] == status and phrase in c[1] for c in checks), checks)
            self.assertFalse(any("비교하지 못했어요" in c[1] for c in checks), checks)

    def test_earlier_saved_edit_stays_rechecked_on_next_edit(self):
        # Given: a saved edit of s1 that failed the recheck
        wrong = DocBlock(id="s1", kind="step", heading="이항", body="양변에서 10을 뺍니다.", latex="x + 10 = 13", edited=True)
        answer = DocBlock(id="ans", kind="answer", body="x = 2")
        first = reconcile_solution(self.original_problem.model_copy(update={"solution": self.original_solution.model_copy(
            update={"document": [wrong, answer]})}), self.original_problem)
        added = DocBlock(id="s2", kind="step", heading="정리", body="", latex="x = 2", edited=True)
        # When: the teacher adds another step and saves again
        second = reconcile_solution(first.model_copy(update={"solution": first.solution.model_copy(
            update={"document": [wrong, added, answer]})}), first)
        # Then: the earlier failure is still reported
        assert second.solution is not None
        self.assertTrue(any(c.status == "fail" and c.message.startswith("1단계") for c in second.solution.checks))

    def test_teacher_notes_follow_rechecked_checks(self):
        # Given: a generated note copied from the passing check c1
        note = DocBlock(id="c1", kind="teacher_note", edition="teacher", heading="확인", body="초기 검산 완료")
        wrong = DocBlock(id="s1", kind="step", heading="이항", body="양변에서 10을 뺍니다.", latex="x + 10 = 13", edited=True)
        answer = DocBlock(id="ans", kind="answer", body="x = 2")
        previous = self.original_problem.model_copy(update={"solution": self.original_solution.model_copy(
            update={"document": [*self.original_solution.document, note]})})
        # When
        result = reconcile_solution(previous.model_copy(update={"solution": previous.solution.model_copy(
            update={"document": [wrong, answer, note]})}), previous)
        # Then: the stale pass note is gone and the failure is shown to the teacher
        assert result.solution is not None
        notes = [block.body for block in result.solution.document if block.kind == "teacher_note"]
        self.assertNotIn("초기 검산 완료", notes)
        self.assertTrue(any("해가 원래 풀이와 달라요" in body for body in notes), notes)

    def test_final_answer_mismatch_fails_and_blocks_approval(self):
        # Given: original solution with answer 'x = 2'
        new_solution = self.original_solution.model_copy(update={"finalAnswer": "$x = 3$"})
        new_problem = self.original_problem.model_copy(update={"solution": new_solution})

        # When: teacher edits final answer to '$x = 3$'
        edited = reconcile_solution(new_problem, self.original_problem)

        # Then: check fails with mismatch message
        self.assertTrue(any(c.status == "fail" and "정답이 검증된 정답과 달라요" in c.message for c in edited.solution.checks))

        # When: teacher attempts to approve without acknowledging the fail check
        approve_attempt = edited.model_copy(
            update={"solution": edited.solution.model_copy(update={"status": "approved"})}
        )

        # Then: approval is blocked with 422 approval_blocked
        with self.assertRaises(APIError) as cm:
            reconcile_solution(approve_attempt, edited)
        self.assertEqual(cm.exception.status, 422)
        self.assertEqual(cm.exception.code, "approval_blocked")

    def test_acknowledged_checks_allow_approval(self):
        # Given: edited problem with failing check on answer '$x = 3$'
        new_solution = self.original_solution.model_copy(update={"finalAnswer": "$x = 3$"})
        edited = reconcile_solution(
            self.original_problem.model_copy(update={"solution": new_solution}),
            self.original_problem,
        )
        fail_ids = [c.id for c in edited.solution.checks if c.status == "fail" and c.id is not None]
        self.assertTrue(len(fail_ids) > 0)

        # When: teacher puts failing check IDs into acknowledgedChecks and requests approval
        ack_solution = edited.solution.model_copy(
            update={"status": "approved", "acknowledgedChecks": fail_ids}
        )
        approved = reconcile_solution(
            edited.model_copy(update={"solution": ack_solution}),
            edited,
        )

        # Then: solution is successfully approved and acknowledgedChecks preserved
        self.assertEqual(approved.solution.status, "approved")
        self.assertEqual(approved.solution.acknowledgedChecks, fail_ids)

    def test_unparseable_latex_gives_warning(self):
        # Given: original problem
        new_doc = [
            DocBlock(id="s1", kind="step", heading="적분", body="수식", latex=r"x \oplus 2"),
            DocBlock(id="ans", kind="answer", body="x = 2"),
        ]
        new_solution = self.original_solution.model_copy(update={"document": new_doc})
        new_problem = self.original_problem.model_copy(update={"solution": new_solution})

        # When: teacher enters unsupported LaTeX
        result = reconcile_solution(new_problem, self.original_problem)

        # Then: warning check emitted about uninterpreted formula
        self.assertTrue(any(c.status == "warning" and "해석하지 못해" in c.message for c in result.solution.checks))

    def test_newly_added_false_step_fails(self):
        # Given: original problem
        new_doc = list(self.original_solution.document) + [
            DocBlock(id="s2", kind="step", heading="새 단계", body="거짓 식", latex=r"2 \times 3 = 7")
        ]
        new_solution = self.original_solution.model_copy(update={"document": new_doc})
        new_problem = self.original_problem.model_copy(update={"solution": new_solution})

        # When: teacher adds a new step with false arithmetic relation '2 \times 3 = 7'
        result = reconcile_solution(new_problem, self.original_problem)

        # Then: check fails indicating the relation does not hold
        self.assertTrue(any(c.status == "fail" and "성립하지 않아요" in c.message for c in result.solution.checks))

    def test_reference_answer_unit(self):
        # Given / When / Then: roots format
        self.assertEqual(reference_answer([1, 2], "linear_equation", "x"), "x = 1 or x = 2")
        self.assertIsNone(reference_answer([], "linear_equation", "x"))

        # Given / When / Then: coordinates format
        self.assertEqual(reference_answer([3, 4], "vertex", "x"), "(3, 4)")

        # Given / When / Then: intervals (-1 closed to 3 open)
        interval_data = {"intervals": [{"lower": -1, "upper": 3, "lower_closed": True, "upper_closed": False}]}
        self.assertEqual(reference_answer(interval_data, "quadratic_inequality", "x"), "-1 <= x < 3")

    def test_locking_a_block_keeps_approval(self):
        # Given: an approved solution
        approved = self.original_problem.model_copy(update={"solution": self.original_solution.model_copy(
            update={"status": "approved"})})
        locked = [block.model_copy(update={"locked": True}) for block in self.original_solution.document]
        # When: the teacher only locks the blocks
        result = reconcile_solution(approved.model_copy(update={"solution": approved.solution.model_copy(
            update={"document": locked})}), approved)
        # Then
        assert result.solution is not None
        self.assertEqual(result.solution.status, "approved")
        self.assertTrue(all(block.locked for block in result.solution.document))

    def test_reference_is_server_owned_and_preserved(self):
        # Given: original problem with server reference
        fake_ref = SolutionReference(answer="fake", steps={"s1": "fake"})
        client_solution = self.original_solution.model_copy(
            update={"reference": fake_ref, "summary": "수정된 요약"}
        )
        client_problem = self.original_problem.model_copy(update={"solution": client_solution})

        # When: client attempts to overwrite reference
        result = reconcile_solution(client_problem, self.original_problem)

        # Then: server reference is preserved and client reference ignored
        self.assertEqual(result.solution.reference, self.original_solution.reference)
        self.assertNotEqual(result.solution.reference, fake_ref)

    def test_timeout_gives_warning(self):
        # Given: original problem
        new_doc = [
            DocBlock(id="s1", kind="step", heading="이항", body="수식 변경", latex="x = 12 - 10"),
            DocBlock(id="ans", kind="answer", body="x = 2"),
        ]
        new_solution = self.original_solution.model_copy(update={"document": new_doc})
        new_problem = self.original_problem.model_copy(update={"solution": new_solution})

        # When: open_checks.bounded times out and returns None
        with patch("open_checks.bounded", return_value=None):
            result = reconcile_solution(new_problem, self.original_problem)

        # Then: check has timeout warning
        self.assertTrue(any(c.status == "warning" and "시간이 초과" in c.message for c in result.solution.checks))


if __name__ == "__main__":
    unittest.main()
