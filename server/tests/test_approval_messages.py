"""An approval that cannot go through names the problems and what is still pending for each (2022 수능 dogfood: the
refusals came one at a time with no problem named, and an unused source condition was called a misreading)."""

from __future__ import annotations

import unittest

from server.models import APIError, Problem, ProofReviewItem
from server.testing import draft
from server.worksheets import BLOCKED_LENGTH, reconcile_solution, reconciled


def problem(identifier: str, number: str, *, review=(), subject: str | None = None, **fields) -> Problem:
    solution = draft().model_copy(update={
        "sourceReview": [ProofReviewItem(id=item, text="확인해 주세요.") for item in review]})
    return Problem(id=identifier, number=number, text="문제", confirmed=True, subject=subject, solution=solution,
                   **fields)


def approving(made: Problem) -> Problem:
    return made.model_copy(update={"solution": made.solution.model_copy(update={"status": "approved"})})


def refused(problems: list[Problem]) -> APIError:
    try:
        reconciled([approving(each) for each in problems], {each.id: each for each in problems})
    except APIError as error:
        return error
    raise AssertionError("the approval went through")


class ApprovalMessageTests(unittest.TestCase):
    def test_an_unused_condition_is_named_as_one_and_the_problem_with_it(self):
        error = refused([problem("p1", "29", review=["unused-f9"])])
        self.assertEqual((error.status, error.code), (422, "source_unconfirmed"))
        self.assertEqual(error.message, "29번: 풀이에 쓰이지 않은 원문 조건을 원문과 비교해 확인해야 승인할 수 있어요.")

    def test_a_reading_that_differs_from_the_print_keeps_its_wording(self):
        error = refused([problem("p1", "7", review=["source-f2"])])
        self.assertEqual(error.message, "7번: 원문과 다르게 읽은 곳을 원문과 비교해 확인해야 승인할 수 있어요.")

    def test_everything_pending_for_one_problem_comes_at_once(self):
        made = problem("p1", "3", review=["unused-f1", "figure-s2"], needsFigure=True, figureFacts=["$AB=3$"])
        error = refused([made])
        self.assertEqual(error.code, "figure_unconfirmed")
        for words in ("3번: 그림에서 읽은 조건", "풀이에 쓰이지 않은 원문 조건", "해설 그림과 맞지 않는 길이 관계"):
            self.assertIn(words, error.message)

    def test_every_blocked_problem_is_named_and_a_repeated_number_takes_its_subject(self):
        error = refused([problem("p1", "3", needsFigure=True, figureFacts=["$AB=3$"]),
                         problem("p2", "29", review=["unused-f9"], subject="미적분"),
                         problem("p3", "29", review=["unused-f2"], subject="기하"),
                         problem("p4", "30")])
        self.assertEqual(error.code, "figure_unconfirmed")  # the first blocked problem's, as before
        self.assertEqual(error.message, "3번: 그림에서 읽은 조건을 그림과 비교해 확인해야 승인할 수 있어요. "
                                        "미적분 29번, 기하 29번: 풀이에 쓰이지 않은 원문 조건을 원문과 비교해 확인해야 "
                                        "승인할 수 있어요.")

    def test_only_what_is_missing_is_asked_for(self):
        made = problem("p1", "5")
        unanswered = made.model_copy(update={"solution": made.solution.model_copy(update={"finalAnswer": " "})})
        with self.assertRaises(APIError) as caught:
            reconcile_solution(approving(unanswered), unanswered)
        self.assertEqual(caught.exception.code, "approval_blocked")
        self.assertEqual(caught.exception.message, "정답 입력을 마쳐야 승인할 수 있어요.")

    def test_a_long_list_stays_short(self):
        error = refused([problem(f"p{n}", str(n), review=["unused-f1"]) for n in range(1, 47)])
        self.assertLessEqual(len(error.message), BLOCKED_LENGTH)
        self.assertIn("6번 외 40문항: ", error.message)

    def test_a_save_with_nothing_blocked_goes_through(self):
        made = problem("p1", "1")
        self.assertEqual(reconciled([approving(made)], {"p1": made})[0].solution.status, "approved")


if __name__ == "__main__":
    unittest.main()
