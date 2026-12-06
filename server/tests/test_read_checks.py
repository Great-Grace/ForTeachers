"""Rule checks on what was read into each problem (QA 2026-11-09: merged problems, footers, misread numbers)."""

from __future__ import annotations

import unittest

from server.models import Problem, Worksheet
from server.read_checks import read_issues, with_read_issues

CHOICES = "① $1$  ② $2$  ③ $3$  ④ $4$  ⑤ $5$"


def problem(number: str, text: str, **fields) -> Problem:
    return Problem(id=f"p{number}-{len(text)}-{fields.get('subject', '')}", number=number, text=text, **fields)


class ReadCheckTests(unittest.TestCase):
    def issues(self, *problems: Problem) -> dict[str, list[str]]:
        return {p.number: read_issues(list(problems)).get(p.id, []) for p in problems}

    def test_a_clean_run_of_problems_has_nothing_to_check(self):
        found = self.issues(problem("1", f"$x+1=3$일 때 $x$의 값은? [2점]\n{CHOICES}"),
                            problem("2", "$f(x)=x^2$일 때 $f(3)$의 값을 구하시오. [3점]"),
                            problem("3", f"$\\lim_{{x\\to 2}} x$의 값은? [3점]\n{CHOICES}"))
        self.assertEqual(found, {"1": [], "2": [], "3": []})

    def test_a_condition_box_the_reading_skipped_is_flagged(self):
        skipped = problem("15", f"이차함수 $f(x)$가 다음 조건을 만족시킬 때, $f(2)$의 값은? [4점]\n{CHOICES}")
        after = problem("16", "함수 $f(x)$가 다음 조건을 만족시킨다.\n(가) $f(0)=1$\n(나) $f(1)=3$\n$f(2)$의 값을 구하시오. [3점]")
        before = problem("17", f"(가) $f(0)=1$\n(나) $f(1)=3$\n함수 $f(x)$가 다음 조건을 만족시킬 때, $f(2)$의 값은? [4점]\n{CHOICES}")
        found = self.issues(skipped, after, before)
        self.assertIn("조건이 보이지 않아요", found["15"][0])
        self.assertEqual((found["16"], found["17"]), ([], []))

    def test_a_skipped_statement_box_or_question_is_flagged(self):
        picks = "① ㄱ  ② ㄴ  ③ ㄱ, ㄴ  ④ ㄴ, ㄷ  ⑤ ㄱ, ㄴ, ㄷ"
        no_box = problem("11", f"점 P의 속도가 $v(t)=t^2-2t$이다. <보기>에서 옳은 것만을 있는 대로 고른 것은? [4점]\n{picks}")
        with_box = problem("12", "점 P의 속도가 $v(t)=t^2-2t$이다. <보기>에서 옳은 것만을 있는 대로 고른 것은? [4점]\n"
                                 f"ㄱ. $v(0)=0$\nㄴ. $v(1)<0$\nㄷ. $v(3)>0$\n{picks}")
        no_ask = problem("13", f"그림과 같이 곡선 $y=x^2$과 직선 $y=x+2$로 둘러싸인 영역을 $A$, 직선 $x=k$까지의 영역을 $B$라 하자.\n{CHOICES}",
                         needsFigure=True)
        found = self.issues(no_box, with_box, no_ask)
        self.assertIn("보기 상자", found["11"][0])
        self.assertEqual(found["12"], [])
        self.assertIn("무엇을 구하라는", found["13"][0])

    def test_school_wording_is_not_flagged(self):
        # 내신 QA 2026-11-22: 찾으시오 asks, and a <보기> of (가), (나) steps holds its items
        found_it = problem("15", f"다음 중 그래프에 대한 설명으로 옳은 것을 찾으시오. 오븐의 온도를 $y$라 하자.\n{CHOICES}")
        steps = problem("3", "<보기>의 두 가지 이동에 대하여 직선 $l$을 (가) → (나) 순으로 이동한 도형을 $l_1$이라 할 때, "
                             f"두 직선 사이의 거리는?\n(가) $x$축의 방향으로 $-2$만큼 평행이동한다.\n{CHOICES}")
        found = self.issues(steps, found_it)
        self.assertEqual((found["3"], found["15"]), ([], []))

    def test_a_table_the_text_names_but_the_reading_lacks_is_flagged(self):
        found = self.issues(problem("27", f"$P(X \\ge 1)$의 값을 오른쪽 표준정규분포표를 이용하여 구한 것은? [3점]\n{CHOICES}"),
                            problem("28", f"$y=x^2$의 그래프를 나타낸 것은? [3점]\n{CHOICES}"))
        self.assertIn("붙은 표가 없어요", found["27"][0])
        self.assertEqual(found["28"], [])

    def test_two_problems_read_as_one_show_two_points_marks_and_two_choice_runs(self):
        merged = f"$f(1)$의 값은? [2점]\n{CHOICES}\n$g(2)$의 값은? [3점]\n{CHOICES}"
        found = self.issues(problem("23", merged))["23"]
        self.assertEqual(len(found), 2)
        self.assertIn("배점 표시가 2번", found[0])
        self.assertIn("선지 번호", found[1])

    def test_a_missing_choice_is_named(self):
        found = self.issues(problem("5", "값은? [3점]\n① $1$  ② $2$  ④ $4$  ⑤ $5$"))["5"]
        self.assertEqual(found, ["선지 ③이(가) 보이지 않아요. 선지가 빠졌는지 확인해 주세요."])

    def test_a_footer_left_in_a_problem_is_flagged(self):
        found = self.issues(problem("8", "값을 구하시오. [4점]\n이 문제지에 관한 저작권은 한국교육과정평가원에 있습니다."))["8"]
        self.assertEqual(found, ["문제지의 꼬리말이나 안내문이 섞였어요. 본문에서 지워 주세요."])

    def test_a_number_that_falls_or_repeats_is_flagged_but_a_section_starting_over_is_not(self):
        text = "$x$의 값을 구하시오. [3점]"
        found = self.issues(problem("17", text + " ㄱ"), problem("1", text + " ㄴ"), problem("19", text + " ㄷ"))
        self.assertIn("이어지지 않아요", found["1"][0])  # 18번 read as 1번
        self.assertEqual(found["19"], [])
        found = self.issues(problem("20", text + " ㄱ"), problem("1", text + " ㄴ"), problem("2", text + " ㄷ"))
        self.assertEqual(found["1"], [])  # 서술형 starts over
        found = self.issues(problem("23", text + " ㄱ"), problem("23", text + " ㄴ"))
        self.assertIn("번호가 같아요", found["23"][0])
        # the electives of a 수능 paper each start at 23: another section's numbers are not compared
        found = self.issues(problem("30", text + " ㄱ", subject="확률과 통계"), problem("23", text + " ㄴ", subject="미적분"))
        self.assertEqual(found["23"], [])

    def test_the_same_text_twice_and_an_overlong_text_are_flagged(self):
        text = "함수 $f(x)=x^3-3x$의 극댓값을 구하시오. [4점] 단, 계산 과정을 쓴다."
        first, second = problem("3", text), problem("4", text)
        found = read_issues([first, second])
        self.assertNotIn(first.id, found)
        self.assertIn("3번과 본문이 똑같아요", found[second.id][0])
        self.assertIn("유난히 길어요", self.issues(problem("9", "가" * 2001))["9"][0])

    def test_a_figure_named_in_the_text_without_a_figure_is_flagged_until_the_problem_says_so(self):
        text = "그림과 같이 반지름의 길이가 $2$인 원이 있다. 넓이를 구하시오. [3점]"
        self.assertIn("그림이 나오는데", self.issues(problem("12", text))["12"][0])
        self.assertEqual(self.issues(problem("12", text, needsFigure=True))["12"], [])

    def test_a_confirmed_problem_and_an_empty_placeholder_carry_no_issue(self):
        merged = f"값은? [2점]\n{CHOICES}\n값은? [3점]\n{CHOICES}"
        self.assertEqual(self.issues(problem("23", merged, confirmed=True))["23"], [])
        self.assertEqual(self.issues(problem("1", ""))["1"], [])

    def test_saving_sets_the_issues_and_ignores_what_a_client_sent(self):
        claimed = problem("1", "$x$의 값을 구하시오. [3점]").model_copy(update={"readIssues": ["made up"]})
        merged = problem("2", f"값은? [2점]\n{CHOICES}\n값은? [3점]\n{CHOICES}")
        sheet = with_read_issues(Worksheet(id="w", title="t", revision=1, updatedAt="now", problems=[claimed, merged]))
        self.assertEqual(sheet.problems[0].readIssues, [])
        self.assertEqual(len(sheet.problems[1].readIssues), 2)
        self.assertIs(with_read_issues(sheet), sheet)


class SecondFormTests(unittest.TestCase):
    def test_the_second_form_of_a_paper_printed_twice_is_left_out(self):
        from server.uploads import second_form_pages
        pages = [["수학 영역", "홀수형", "1. 값은?"], ["홀수형", "5. 값은?"], ["수학 영역", "짝수형", "1. 값은?"], ["짝 수 형", "5."]]
        self.assertEqual(second_form_pages(pages), {"kept": "홀수형", "skipped": "짝수형", "pages": [3, 4]})

    def test_a_paper_in_one_form_or_none_is_read_whole(self):
        from server.uploads import second_form_pages
        self.assertIsNone(second_form_pages([["홀수형", "1."], ["홀수형", "5."]]))
        self.assertIsNone(second_form_pages([["1. 값은?"], ["5. 값은?"]]))


if __name__ == "__main__":
    unittest.main()
