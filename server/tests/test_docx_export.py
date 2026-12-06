"""DOCX export from golden-set solutions: package parts, editions, equations and the approval gate."""

import io
import json
import re
import unittest
import zipfile
from pathlib import Path
from xml.dom import minidom

from server.docx_export import build_docx, document_xml
from server.export_document import Choices, DataTable, Figure, Para, Run
from server.models import APIError, Problem, Solution, Worksheet

ROOT = Path(__file__).resolve().parents[2]
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def golden_worksheet(frame: str = "mistakes", count: int = 2) -> Worksheet:
    texts = {case["id"]: case["text"] for case in json.loads((ROOT / "experiments/live_eval/cases.json").read_text())}
    rows = [json.loads(line) for line in (ROOT / f"experiments/golden/v1/{frame}.jsonl").read_text().splitlines()]
    problems = [Problem(id=row["id"], number=str(index + 1), text=texts[row["id"]], confirmed=True,
                        solution=Solution.model_validate({**row["solution"], "status": "approved"}))
                for index, row in enumerate(r for r in rows if r.get("solution"))][:count]
    return Worksheet(id="w1", title="골든 해설지", revision=1, frame=frame, problems=problems, updatedAt="")


def partial_worksheet() -> Worksheet:
    """Three golden problems: 1 approved, 2 still a draft, 3 without any explanation (a failed generation)."""
    worksheet = golden_worksheet("mistakes", 3)
    one, two, three = worksheet.problems
    two = two.model_copy(update={"solution": two.solution.model_copy(update={"status": "draft"})})
    three = three.model_copy(update={"solution": None})
    return worksheet.model_copy(update={"problems": [one, two, three]})


def draft_only_text(worksheet: Worksheet) -> str:
    """A piece of the draft's explanation (problem 2's first step), which no export may print. Hangul only and
    without spaces, to be looked up in squashed() text: a PDF's text layer wraps lines and spaces out variables."""
    step = next(b for b in worksheet.problems[1].solution.document if b.kind == "step" and b.body.strip())
    return squashed(max(re.findall(r"[가-힣][가-힣 ]{8,}[가-힣]", step.body), key=len))


def squashed(text: str) -> str:
    return re.sub(r"\s+", "", text)


def document(data: bytes) -> minidom.Document:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = set(package.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"} <= names, names
        return minidom.parseString(package.read("word/document.xml"))


def text_of(dom: minidom.Document) -> str:
    return "".join(node.firstChild.data for node in dom.getElementsByTagNameNS(W, "t") if node.firstChild)


class DocxExportTests(unittest.TestCase):
    def test_teacher_edition_has_equations_and_teacher_notes(self):
        # Given
        worksheet = golden_worksheet()
        # When
        dom = document(build_docx(worksheet, "teacher"))
        # Then
        equations = dom.getElementsByTagNameNS(M, "oMath")
        self.assertGreater(len(equations), 5)
        notes = [b.body for p in worksheet.problems for b in p.solution.document if b.edition == "teacher" and b.body]
        self.assertTrue(notes)
        self.assertIn(notes[0][:15], text_of(dom))
        self.assertIn("교사용", text_of(dom))

    def test_student_edition_leaves_out_teacher_only_blocks(self):
        # Given
        worksheet = golden_worksheet()
        teacher_only = [b.body for p in worksheet.problems for b in p.solution.document
                        if b.edition == "teacher" and b.body.strip()]
        # When
        text = text_of(document(build_docx(worksheet, "student")))
        # Then
        self.assertIn("학생용", text)
        for body in teacher_only:
            self.assertNotIn(body[:20], text)

    def test_worksheet_without_an_approved_problem_is_refused(self):
        # Given: the only problem is still a draft
        worksheet = golden_worksheet(count=1)
        draft = worksheet.problems[0].model_copy(update={
            "solution": worksheet.problems[0].solution.model_copy(update={"status": "draft"})})
        # When / Then
        with self.assertRaises(APIError) as caught:
            build_docx(worksheet.model_copy(update={"problems": [draft]}), "teacher")
        self.assertEqual(caught.exception.code, "not_exportable")
        self.assertIn("승인한 문항이 없어요", caught.exception.message)

    def test_partial_export_prints_approved_problems_and_marks_the_rest(self):
        # Given: one approved problem, one draft, one without an explanation
        worksheet = partial_worksheet()
        # When
        text = text_of(document(build_docx(worksheet, "teacher")))
        # Then: every problem is printed; only the approved explanation is, the others say 해설 없음
        self.assertEqual(text.count("해설 없음"), 2)
        self.assertEqual(text.count("교사용 · 지도 포인트"), 1)  # problem 1's note; the draft's does not print
        self.assertNotIn(draft_only_text(worksheet), squashed(text))
        for problem in worksheet.problems:  # every question prints (the start of each, before any typeset formula)
            self.assertIn(problem.text[:5], text)

    def test_teacher_box_body_may_continue_in_the_next_column(self):
        # Given: a 지도 포인트 box (QA 2026-11-08: kept on one page, a tall box jumped away from its problem)
        dom = document(build_docx(golden_worksheet("mistakes", 1), "teacher"))
        paragraphs = dom.getElementsByTagNameNS(W, "p")
        chip_at = next(i for i, p in enumerate(paragraphs) if "지도 포인트" in "".join(
            t.firstChild.data for t in p.getElementsByTagNameNS(W, "t") if t.firstChild))
        chip, body = paragraphs[chip_at], paragraphs[chip_at + 1]
        # Then: the chip keeps with the body; the body itself may break
        self.assertTrue(chip.getElementsByTagNameNS(W, "keepNext"))
        self.assertFalse(body.getElementsByTagNameNS(W, "keepLines"))

    def test_every_frame_builds(self):
        for frame in ("standard", "lesson", "mistakes"):
            with self.subTest(frame=frame):
                dom = document(build_docx(golden_worksheet(frame, count=10), "teacher"))
                self.assertTrue(dom.getElementsByTagNameNS(M, "oMath"))

    def test_header_section_then_two_column_body_with_rule_holding_the_quick_answers(self):
        # Given
        worksheet = golden_worksheet(count=2)
        # When
        dom = document(build_docx(worksheet, "teacher"))
        # Then: one-column header, then the two-column body; the quick answers close the body in its columns
        sect_prs = dom.getElementsByTagNameNS(W, "sectPr")
        self.assertEqual(len(sect_prs), 2)
        self.assertEqual(dom.getElementsByTagNameNS(W, "body")[0].lastChild.nodeName, "w:sectPr")
        cols = [s.getElementsByTagNameNS(W, "cols")[0] for s in sect_prs]
        self.assertEqual([c.getAttribute("w:num") for c in cols], ["1", "2"])
        self.assertEqual(cols[1].getAttribute("w:sep"), "1")
        self.assertEqual(cols[1].getAttribute("w:space"), "510")  # 9 mm
        self.assertEqual(sect_prs[0].parentNode.getElementsByTagNameNS(W, "pStyle")[0].getAttribute("w:val"),
                         "FtMeta")  # the header section ends on its meta line, with no empty paragraph
        margins = sect_prs[1].getElementsByTagNameNS(W, "pgMar")[0]
        self.assertEqual([margins.getAttribute(f"w:{side}") for side in ("top", "bottom", "left", "right")],
                         ["1020", "1134", "794", "794"])
        self.assertTrue(all(s.getElementsByTagNameNS(W, "type")[0].getAttribute("w:val") == "continuous"
                            for s in sect_prs))
        body = dom.getElementsByTagNameNS(W, "body")[0]
        self.assertIs(quick_answer_table(dom).parentNode, body)

    def test_quick_answers_have_five_pairs_hairlines_and_zebra_rows(self):
        # Given: 7 problems, so the table has more than one row
        worksheet = golden_worksheet(count=7)
        # When
        table = quick_answer_table(document(build_docx(worksheet, "teacher")))
        # Then: 10 grid columns, every row spans them (long answers take following slots), first number 1
        self.assertEqual(len(table.getElementsByTagNameNS(W, "gridCol")), 10)
        rows = table.getElementsByTagNameNS(W, "tr")
        self.assertGreater(len(rows), 1)
        for row in rows:
            spans = [int((c.getElementsByTagNameNS(W, "gridSpan") or [None])[0].getAttribute("w:val"))
                     if c.getElementsByTagNameNS(W, "gridSpan") else 1 for c in row.getElementsByTagNameNS(W, "tc")]
            self.assertEqual(sum(spans), 10)
        self.assertEqual(rows[0].getElementsByTagNameNS(W, "t")[0].firstChild.data, "1")
        borders = table.getElementsByTagNameNS(W, "tblBorders")[0]
        edge = {child.localName: child.getAttribute("w:val") for child in borders.childNodes}
        self.assertEqual(edge, {"top": "single", "bottom": "single", "insideH": "single",
                                "left": "nil", "right": "nil", "insideV": "nil"})
        fills = [{s.getAttribute("w:fill") for s in row.getElementsByTagNameNS(W, "shd")} for row in rows]
        self.assertEqual(fills[0], set())
        self.assertEqual(fills[1], {"E9F2F0"})

    def test_answer_line_is_right_aligned_with_a_dark_answer_icon(self):
        # Given
        worksheet = golden_worksheet(count=2)
        # When
        answers = paragraphs(document(build_docx(worksheet, "teacher")), "FtAnswer")
        # Then: one answer line per problem, opening with a white 답 on a dark shaded run
        self.assertEqual(len(answers), len(worksheet.problems))
        for answer in answers:
            icon = answer.getElementsByTagNameNS(W, "r")[0]
            self.assertEqual(icon.getElementsByTagNameNS(W, "t")[0].firstChild.data.strip(), "답")
            self.assertEqual(icon.getElementsByTagNameNS(W, "shd")[0].getAttribute("w:fill"), "4A4A4A")
            self.assertEqual(icon.getElementsByTagNameNS(W, "color")[0].getAttribute("w:val"), "FFFFFF")

    def test_problem_parts_follow_the_spec(self):
        # Given
        data = build_docx(golden_worksheet("mistakes", 3), "teacher")
        dom, styles = document(data), part(data, "word/styles.xml")
        # Then: accent colour only, Word fonts, dotted problem head rule, chips, check rule, grey teacher box
        self.assertNotIn("D9480F", part(data, "word/document.xml") + styles)
        self.assertIn('w:eastAsia="맑은 고딕"', styles)
        self.assertIn('w:eastAsia="바탕"', styles)
        self.assertIn('<w:lang w:val="en-US" w:eastAsia="ko-KR"/>', styles)
        self.assertIn('<w:bottom w:val="dotted"', styles)
        self.assertEqual(paragraphs(dom, "FtProblem")[0].getElementsByTagNameNS(W, "t")[0].firstChild.data, "1")
        chips = [s.getAttribute("w:fill") for p in paragraphs(dom, "FtChip") for s in p.getElementsByTagNameNS(W, "shd")
                 if s.parentNode.localName == "rPr"]
        self.assertIn("E9F2F0", chips)
        self.assertIn("E6E4DF", chips)  # teacher chip
        lefts = [b.getAttribute("w:color") for b in dom.getElementsByTagNameNS(W, "left") if b.parentNode.localName == "pBdr"]
        self.assertIn("1F7A6D", lefts)
        fills = {s.getAttribute("w:fill") for s in dom.getElementsByTagNameNS(W, "shd") if s.parentNode.localName == "pPr"}
        self.assertIn("F4F4F2", fills)
        steps = paragraphs(dom, "FtStep")
        self.assertEqual(steps[0].getElementsByTagNameNS(W, "t")[0].firstChild.data, "1.")
        displays = [p for p in paragraphs(dom, "FtDisplay") if p.getElementsByTagNameNS(M, "oMathPara")]
        self.assertTrue(displays)
        self.assertTrue(all(p.getElementsByTagNameNS(M, "jc")[0].getAttribute("m:val") == "left" for p in displays))

    def test_footer_puts_the_page_number_on_the_outer_side(self):
        data = build_docx(golden_worksheet(count=1), "student")
        self.assertIn("<w:evenAndOddHeaders/>", part(data, "word/settings.xml"))
        odd, even = part(data, "word/footer1.xml"), part(data, "word/footer2.xml")
        self.assertIn('<w:jc w:val="right"/>', odd)
        self.assertIn('<w:jc w:val="left"/>', even)
        self.assertIn("골든 해설지", odd)
        self.assertIn("PAGE", even)

    def test_student_edition_has_answer_table(self):
        # Given
        worksheet = golden_worksheet(count=2)
        # When
        dom = document(build_docx(worksheet, "student"))
        # Then
        self.assertIsNotNone(quick_answer_table(dom))
        self.assertIn("빠른 정답", text_of(dom))

    def test_check_copies_are_replaced_by_one_verification_line(self):
        # Given: golden solutions carry teacher notes copied from their checks
        worksheet = golden_worksheet(count=1)
        copied = [c.message for c in worksheet.problems[0].solution.checks]
        # When
        text = text_of(document(build_docx(worksheet, "teacher")))
        # Then
        self.assertNotIn("CAS", text)
        self.assertTrue(all(message not in text for message in copied))
        self.assertIn("답과 단계 수식 자동 검산", text)
        self.assertNotIn("교사용 · 검산", text)

    def test_multiple_choice_problem_has_points_panel_and_choice_cells_and_no_brand(self):
        # Given / When
        for edition in ("teacher", "student"):
            with self.subTest(edition=edition):
                data = build_docx(multiple_choice_worksheet(), edition)
                dom = document(data)
                text = text_of(dom)
                # Then
                self.assertIn("3점", text)
                self.assertNotIn("[3점]", text)
                self.assertNotIn("ForTeachers", text)
                self.assertIn("골든 해설지", part(data, "word/footer1.xml"))
                self.assertNotIn("ForTeachers", part(data, "word/footer1.xml"))
                self.assertNotIn("ForTeachers", part(data, "docProps/core.xml"))
                self.assertIn("(가)", text)
                tables = [t for t in dom.getElementsByTagNameNS(W, "tbl")
                          if "①" in "".join(n.firstChild.data for n in t.getElementsByTagNameNS(W, "t") if n.firstChild)]
                self.assertEqual(len(tables), 1)
                cells = tables[0].getElementsByTagNameNS(W, "tc")
                self.assertEqual(len(cells), 5)
                for mark, cell in zip("①②③④⑤", cells):
                    self.assertIn(mark, "".join(n.firstChild.data for n in cell.getElementsByTagNameNS(W, "t")
                                                if n.firstChild))
                    self.assertEqual(cell.getElementsByTagNameNS(W, "shd")[0].getAttribute("w:fill"), "F7F6F3")
                fills = {s.getAttribute("w:fill") for s in dom.getElementsByTagNameNS(W, "shd")}
                self.assertTrue({"F7F6F3", "E6E4DF"} <= fills, fills)
                self.assertNotIn("303832", fills)  # the brand mark is not printed

    def test_word_prints_a_boxed_hangul_blank_as_an_equation_border_and_keeps_the_jamo(self):
        # Given: the problem text and step formula of server/test_pdf_export.py HANGUL_QUESTION (lazy import: that
        # module imports this one)
        from server.tests.test_pdf_export import hangul_worksheet
        # When
        data = build_docx(hangul_worksheet(), "teacher")
        xml = part(data, "word/document.xml")
        text = text_of(document(data))
        # Then: a border box per \boxed (two in the question, one in the step), the Hangul kept, no source text
        self.assertGreaterEqual(xml.count("<m:borderBox>"), 3)
        for hangul in ("<m:t>가</m:t>", "<m:t>나</m:t>", "<m:t>ㄱ, ㄴ</m:t>"):
            self.assertIn(hangul, xml)
        for leak in ("boxed", "\\text", "$"):
            self.assertNotIn(leak, text)

    def test_data_table_below_is_a_real_table_with_header_shade_and_rules(self):
        # Given
        table = DataTable(rows=[[[Run("x")], [Run("y")]], [[Run("1")], [Run("2")]], [[Run("3")], [Run("4")]]])
        # When
        dom = items_document([Para("problem", [Run("1", bold=True), Run("")]), Para("question", [Run("표를 보고 답하시오.")]),
                              table])
        # Then
        (tbl,) = dom.getElementsByTagNameNS(W, "tbl")
        self.assertEqual(cell_texts(tbl), ["x", "y", "1", "2", "3", "4"])
        rows = tbl.getElementsByTagNameNS(W, "tr")
        self.assertEqual([len(r.getElementsByTagNameNS(W, "tc")) for r in rows], [2, 2, 2])
        self.assertEqual({s.getAttribute("w:fill") for s in rows[0].getElementsByTagNameNS(W, "shd")}, {"F2F2F2"})
        self.assertFalse(rows[1].getElementsByTagNameNS(W, "shd"))
        borders = tbl.getElementsByTagNameNS(W, "tblBorders")[0]
        self.assertEqual({(c.getAttribute("w:val"), c.getAttribute("w:sz")) for c in borders.childNodes},
                         {("single", "4")})
        self.assertEqual(tbl.getElementsByTagNameNS(W, "tblPr")[0].getElementsByTagNameNS(W, "jc")[0]
                         .getAttribute("w:val"), "center")
        self.assertTrue(all(j.getAttribute("w:val") == "center" for j in tbl.getElementsByTagNameNS(W, "jc")
                            if j.parentNode.localName == "pPr"))

    def test_right_figure_sits_beside_the_question_text_above_the_choices(self):
        # Given
        figure = Figure(png=PNG, width_mm=30, height_mm=20, placement="right")
        # When
        dom = items_document(side_problem(figure), {id(figure): ("rId5", 1)})
        # Then: question text and picture are two cells of one row; the choice table follows that row
        body = dom.getElementsByTagNameNS(W, "body")[0]
        tables = [n for n in body.childNodes if n.localName == "tbl"]
        self.assertEqual(len(tables), 2)
        beside, choices = tables
        (row,) = beside.getElementsByTagNameNS(W, "tr")
        left, right = row.getElementsByTagNameNS(W, "tc")
        self.assertIn("그림을 보고", "".join(n.firstChild.data for n in left.getElementsByTagNameNS(W, "t")))
        self.assertFalse(left.getElementsByTagNameNS(W, "drawing"))
        self.assertEqual(len(right.getElementsByTagNameNS(W, "drawing")), 1)
        self.assertEqual(right.getElementsByTagNameNS(A, "blip")[0].getAttribute("r:embed"), "rId5")
        self.assertIn("①", cell_texts(choices)[0])
        self.assertEqual(choices.previousSibling, beside)

    def test_right_data_table_is_nested_in_the_right_cell_beside_the_question_text(self):
        # Given
        table = DataTable(rows=[[[Run("a")], [Run("b")]], [[Run("5")], [Run("6")]]], placement="right")
        # When
        dom = items_document(side_problem(table))
        # Then
        body = dom.getElementsByTagNameNS(W, "body")[0]
        beside, choices = [n for n in body.childNodes if n.localName == "tbl"]
        (row,) = [r for r in beside.getElementsByTagNameNS(W, "tr") if r.parentNode is beside]
        left, right = [c for c in row.childNodes if c.localName == "tc"]
        self.assertIn("그림을 보고", "".join(n.firstChild.data for n in left.getElementsByTagNameNS(W, "t")))
        (nested,) = right.getElementsByTagNameNS(W, "tbl")
        self.assertEqual(cell_texts(nested), ["a", "b", "5", "6"])
        self.assertEqual(right.lastChild.localName, "p")  # a cell never ends on a table
        self.assertIn("①", cell_texts(choices)[0])


CHOICE_TEXT = ("다음 조건을 만족시키는 함수의 개수는? [3점]\n(가) $f(1)=2$\n(나) $f(2)=3$\n$x^2+1=0$\n"
               "① $1$  ② $2$  ③ $3$  ④ $4$  ⑤ $5$")


def multiple_choice_worksheet() -> Worksheet:
    worksheet = golden_worksheet(count=1)
    return worksheet.model_copy(update={"problems": [worksheet.problems[0].model_copy(update={"text": CHOICE_TEXT})]})


PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")


def side_problem(side) -> list:
    """Items of one multiple-choice problem with `side` set beside its question text (the order problem_items gives)."""
    return [Para("problem", [Run("1", bold=True), Run("")]), Para("question", [Run("그림을 보고 답하시오.")]),
            Choices([[Run("1")], [Run("2")], [Run("3")], [Run("4")], [Run("5")]]), side]


def items_document(items: list, figure_map: dict | None = None) -> minidom.Document:
    return minidom.parseString(document_xml(items, figure_map))


def cell_texts(table: minidom.Element) -> list[str]:
    return ["".join(n.firstChild.data for n in cell.getElementsByTagNameNS(W, "t") if n.firstChild)
            for cell in table.getElementsByTagNameNS(W, "tc")]


def quick_answer_table(dom: minidom.Document) -> minidom.Element:
    return next(t for t in dom.getElementsByTagNameNS(W, "tbl")
                if t.getElementsByTagNameNS(W, "tblLayout")[0].getAttribute("w:type") == "fixed")


def paragraphs(dom: minidom.Document, style: str) -> list[minidom.Element]:
    return [p for p in dom.getElementsByTagNameNS(W, "p")
            if any(s.getAttribute("w:val") == style for s in p.getElementsByTagNameNS(W, "pStyle"))]


def part(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


if __name__ == "__main__":
    unittest.main()
