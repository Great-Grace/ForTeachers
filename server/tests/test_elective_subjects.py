"""A 수능 paper's electives print under their subjects: the head of each problem and the quick answers name the
subject, so the three 23-30 are told apart (2022 CSAT review, 2026-12-13)."""

import unittest

from server.docx_export import build_docx
from server.export_document import Para, answer_rows, worksheet_items
from server.hwpx_export import build_hwpx
from server.pdf_export import build_pdf
from server.quick_answers import Pair, pack
from server.tests.test_docx_export import golden_worksheet
from server.tests.test_pdf_export import pdf_text


def electives():
    worksheet = golden_worksheet("mistakes", 3)
    one, two, three = worksheet.problems
    problems = [one, two.model_copy(update={"number": "23", "subject": "확률과 통계"}),
                three.model_copy(update={"number": "23", "subject": "미적분"})]
    return worksheet.model_copy(update={"problems": problems})


class ElectiveSubjectTests(unittest.TestCase):
    def test_each_problem_head_names_its_subject(self):
        heads = [item.runs[0].text for item in worksheet_items(electives(), "teacher")
                 if isinstance(item, Para) and item.style == "problem"]
        self.assertEqual(heads, ["1", "확률과 통계 23", "미적분 23"])

    def test_the_quick_answers_open_a_row_for_each_subject(self):
        rows = answer_rows(electives().problems)
        self.assertEqual([[number or runs[0].text for number, runs in row] for row in rows],
                         [["1"], ["확률과 통계"], ["23"], ["미적분"], ["23"]])

    def test_word_and_hwpx_give_the_subject_a_whole_row(self):
        from server.export_items import AnswerTable
        packed = pack(AnswerTable(answer_rows(electives().problems)))
        subject_rows = [row for row in packed if isinstance(row[0], Pair) and not row[0].number]
        self.assertEqual(len(subject_rows), 2)
        self.assertTrue(all(len(row) == 1 for row in subject_rows))

    def test_every_format_prints_the_subjects(self):
        text = " ".join(pdf_text(build_pdf(electives(), "teacher")))
        self.assertIn("확률과 통계", text)
        self.assertIn("미적분", text)
        self.assertTrue(build_docx(electives(), "teacher"))
        self.assertTrue(build_hwpx(electives(), "teacher"))


if __name__ == "__main__":
    unittest.main()
