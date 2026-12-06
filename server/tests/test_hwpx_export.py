"""HWPX export through python-hwpx: package validity, native equations, columns and editions."""

import io
import re
import unittest
import zipfile
from xml.etree import ElementTree

from hwpx import HwpxDocument

from server import hwpx_export
from server.export_document import DataTable, Figure, Run
from server.hwpx_export import HwpxWriter, build_hwpx
from server.models import APIError
from server.tests.test_docx_export import (
    PNG,
    draft_only_text,
    golden_worksheet,
    multiple_choice_worksheet,
    partial_worksheet,
    side_problem,
    squashed,
)


def section_xml(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml").decode()


def header_xml(data: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read("Contents/header.xml").decode()


HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"


def items_package(items: list) -> bytes:
    return HwpxWriter("t").build(items)


def section_root(data: bytes) -> ElementTree.Element:
    return ElementTree.fromstring(section_xml(data))


def texts(node: ElementTree.Element) -> list[str]:
    return [t.text for t in node.iter(f"{HP}t") if t.text]


def own_cells(table: ElementTree.Element) -> list[ElementTree.Element]:
    """The cells of this table's own rows, not those of tables nested in them."""
    return [cell for row in table.findall(f"{HP}tr") for cell in row.findall(f"{HP}tc")]


def table_breaks(data: bytes, marker: str) -> list[dict[str, str]]:
    """The break settings (keepWithNext, keepLines, ...) of each paragraph inside the table that holds `marker`."""
    xml, header = section_xml(data), header_xml(data)
    at = xml.index(marker)
    start = xml.rindex("<hp:tbl", 0, at)
    table = xml[start:xml.index("</hp:tbl>", at)]
    settings = []
    for ref in re.findall(r'<hp:p [^>]*paraPrIDRef="(\d+)"', table):
        para_pr = re.search(rf'<hh:paraPr [^>]*id="{ref}".*?</hh:paraPr>', header, re.DOTALL).group(0)
        attrs = re.search(r"<hh:breakSetting ([^/]*)/>", para_pr).group(1)
        settings.append(dict(re.findall(r'(\w+)="([^"]*)"', attrs)))
    return settings


def border_fills(header: str) -> list[str]:
    return re.findall(r"<hh:borderFill .*?</hh:borderFill>", header, re.DOTALL)


class HwpxExportTests(unittest.TestCase):
    def test_package_validates_with_equations_and_columns(self):
        # Given / When
        data = build_hwpx(golden_worksheet("mistakes", 3), "teacher")
        # Then
        self.assertTrue(data.startswith(b"PK"))
        self.assertEqual(zipfile.ZipFile(io.BytesIO(data)).read("mimetype"), b"application/hwp+zip")
        report = HwpxDocument.open(io.BytesIO(data)).validate()
        self.assertTrue(report.ok, report)
        xml = section_xml(data)
        self.assertGreater(len(re.findall("<hp:equation", xml)), 10)
        # one-column header, then the two-column body (quick answers included) with a tinted column line
        self.assertEqual(re.findall(r'colCount="(\d)"', xml), ["1", "2"])
        self.assertIn('<hp:colLine type="SOLID" width="0.12 mm" color="#A5CAC5"/>', xml)
        self.assertIn('sameGap="2551"', xml)  # 9 mm

    def test_preview_text_carries_the_title_and_problem_texts(self):
        # Given: one problem's formula written as LaTeX, and a long sheet past the preview limit
        def with_text(index: int, text: str):
            sheet = golden_worksheet("mistakes", 2)
            problems = list(sheet.problems)
            problems[index] = problems[index].model_copy(update={"text": text})
            return sheet.model_copy(update={"problems": problems})

        worksheet = with_text(1, "일차방정식 $2x+3=7$의 해를 구하시오.")
        long_sheet = with_text(0, "가" * 3000)
        # When
        preview = zipfile.ZipFile(io.BytesIO(build_hwpx(worksheet, "teacher"))).read("Preview/PrvText.txt")
        long_preview = zipfile.ZipFile(io.BytesIO(build_hwpx(long_sheet, "student"))).read("Preview/PrvText.txt")
        # Then
        lines = preview.decode("utf-8").split("\r\n")
        self.assertEqual(lines[0], worksheet.title)
        self.assertEqual(lines[1], f"1. {worksheet.problems[0].text}")
        self.assertEqual(lines[2], "2. 일차방정식 2x+3=7의 해를 구하시오.")
        self.assertLessEqual(len(long_preview.decode("utf-8")), hwpx_export.PREVIEW_CHARS + 2)
        self.assertGreater(len(long_preview), 1000)

    def test_student_edition_leaves_out_teacher_notes(self):
        # Given
        worksheet = golden_worksheet("mistakes", 2)
        # When
        teacher, student = (section_xml(build_hwpx(worksheet, e)) for e in ("teacher", "student"))
        # Then
        self.assertIn("교사용 · 지도 포인트", teacher)
        self.assertIn("답과 단계 수식 자동 검산", teacher)
        self.assertNotIn("교사용 · 지도 포인트", student)
        self.assertNotIn("자동 검산", student)
        self.assertIn("빠른 정답", student)

    def test_unconverted_formulas_stay_readable(self):
        xml = section_xml(build_hwpx(golden_worksheet("mistakes", 10), "teacher"))
        self.assertNotIn("\\mathbb", xml)
        self.assertIn("ℝ", xml)

    def test_problem_parts_follow_the_spec(self):
        # Given / When
        data = build_hwpx(golden_worksheet("mistakes", 3), "teacher")
        header, xml = header_xml(data), section_xml(data)
        # Then: accent colour only, Hancom fonts, chips and the answer icon as shaded runs
        self.assertNotIn("D9480F", header + xml)
        self.assertIn('textColor="#1F7A6D"', header)
        self.assertIn('face="함초롬돋움"', header)
        self.assertIn('face="함초롬바탕"', header)
        shades = set(re.findall(r'shadeColor="([^"]+)"', header))
        self.assertTrue({"#E9F2F0", "#E6E4DF", "#4A4A4A"} <= shades, shades)
        fills = border_fills(header)
        # dotted rule under problem heads, accent rule left of checks, grey teacher box
        self.assertTrue(any('<hh:bottomBorder type="DOT"' in f and "#7B7979" in f for f in fills))
        self.assertTrue(any('<hh:leftBorder type="SOLID" width="0.2 mm" color="#1F7A6D"' in f
                            and '<hh:rightBorder type="NONE"' in f for f in fills))
        self.assertTrue(any('faceColor="#F4F4F2"' in f for f in fills))
        self.assertIn('horizontal="RIGHT"', header)  # answer line

    def test_quick_answers_close_the_body_with_hairlines_and_zebra_rows(self):
        # Given: 7 problems, two rows of answers, some wider than one slot
        data = build_hwpx(golden_worksheet("mistakes", 7), "student")
        xml, fills = section_xml(data), {re.search(r'id="(\d+)"', f).group(1): f for f in border_fills(header_xml(data))}
        table = re.findall(r"<hp:tbl .*?</hp:tbl>", xml, re.DOTALL)[-1]
        # Then
        self.assertLess(xml.index("빠른 정답"), xml.index(table))
        self.assertIn('rowCnt="2"', table)
        self.assertTrue(any(int(span) > 1 for span in re.findall(r'colSpan="(\d+)"', table)))
        rows = re.findall(r"<hp:tr>.*?</hp:tr>", table, re.DOTALL)
        row_fills = [{fills[i] for i in re.findall(r'<hp:tc [^>]*borderFillIDRef="(\d+)"', row)} for row in rows]
        for row in row_fills:
            (fill,) = row
            self.assertIn('<hh:topBorder type="SOLID"', fill)
            self.assertIn('<hh:leftBorder type="NONE"', fill)
            self.assertIn('<hh:rightBorder type="NONE"', fill)
        self.assertNotIn("faceColor=\"#E9F2F0\"", next(iter(row_fills[0])))
        self.assertIn('faceColor="#E9F2F0"', next(iter(row_fills[1])))

    def test_footer_puts_the_page_number_on_the_outer_side(self):
        xml = section_xml(build_hwpx(golden_worksheet("mistakes", 1), "student"))
        self.assertIn('<hp:footer id="', xml)
        self.assertTrue(re.search(r'<hp:footer [^>]*applyPageType="ODD"', xml))
        self.assertTrue(re.search(r'<hp:footer [^>]*applyPageType="EVEN"', xml))
        self.assertIn("골든 해설지", xml)
        # Each footer numbers its page with the page field alone: python-hwpx also adds a positioned page control
        # (hp:pageNum), which crashed LibreOffice when the file was uploaded again.
        footers = re.findall(r"<hp:footer\b.*?</hp:footer>", xml, flags=re.DOTALL)
        self.assertTrue(footers)
        self.assertTrue(all('numType="PAGE"' in footer for footer in footers))
        self.assertNotIn("<hp:pageNum", xml)

    def test_multiple_choice_problem_has_points_panel_and_choice_cells_and_no_brand(self):
        for edition in ("teacher", "student"):
            with self.subTest(edition=edition):
                # Given / When
                data = build_hwpx(multiple_choice_worksheet(), edition)
                xml = section_xml(data)
                # Then
                report = HwpxDocument.open(io.BytesIO(data)).validate()
                self.assertTrue(report.ok, report)
                self.assertIn("3점", xml)
                self.assertNotIn("[3점]", xml)
                self.assertNotIn("ForTeachers", xml)
                self.assertIn("(가)", xml)
                tables = [t for t in re.findall(r"<hp:tbl .*?</hp:tbl>", xml, re.DOTALL) if "①" in t]
                self.assertEqual(len(tables), 1)
                self.assertEqual(len(re.findall(r"<hp:tc[ >]", tables[0])), 5)
                for mark in "①②③④⑤":
                    self.assertIn(mark, tables[0])
                self.assertIn("#F7F6F3", header_xml(data))

    def test_data_table_below_is_a_real_table_with_header_fill_and_rules(self):
        # Given
        table = DataTable(rows=[[[Run("x")], [Run("y")]], [[Run("1")], [Run("2")]], [[Run("3")], [Run("4")]]])
        # When
        data = items_package([*side_problem(table)[:2], table])
        root = section_root(data)
        # Then
        (tbl,) = [t for t in root.iter(f"{HP}tbl") if t.get("rowCnt") == "3"]
        self.assertEqual(tbl.get("colCnt"), "2")
        self.assertEqual([texts(cell) for cell in own_cells(tbl)], [["x"], ["y"], ["1"], ["2"], ["3"], ["4"]])
        fills = {re.search(r'id="(\d+)"', f).group(1): f for f in border_fills(header_xml(data))}
        cells = own_cells(tbl)
        head, body = fills[cells[0].get("borderFillIDRef")], fills[cells[2].get("borderFillIDRef")]
        self.assertIn('faceColor="#F2F2F2"', head)
        self.assertNotIn("faceColor", body)
        self.assertIn('<hh:leftBorder type="SOLID"', body)
        self.assertIn('<hh:bottomBorder type="SOLID"', body)
        self.assertIn('horizontal="CENTER"', header_xml(data))
        self.assertTrue(HwpxDocument.open(io.BytesIO(data)).validate().ok)

    def test_right_figure_sits_beside_the_question_text_above_the_choices(self):
        # Given
        figure = Figure(png=PNG, width_mm=30, height_mm=20, placement="right")
        # When
        data = items_package(side_problem(figure))
        root = section_root(data)
        # Then: text and picture are the two cells of one row; the choice grid follows it
        tables = list(root.iter(f"{HP}tbl"))
        (beside,) = [t for t in tables if t.get("colCnt") == "2"]
        (choices,) = [t for t in tables if t.get("colCnt") == "5"]
        left, right = own_cells(beside)
        self.assertEqual(len(beside.findall(f"{HP}tr")), 1)
        self.assertIn("그림을 보고 답하시오.", texts(left))
        self.assertFalse(list(left.iter(f"{HP}pic")))
        self.assertEqual(len(list(right.iter(f"{HP}pic"))), 1)
        self.assertLess(tables.index(beside), tables.index(choices))
        self.assertEqual(len(list(root.iter(f"{HP}pic"))), 1)
        self.assertIn("①", "".join(texts(choices)))
        self.assertTrue(HwpxDocument.open(io.BytesIO(data)).validate().ok)

    def test_right_data_table_is_nested_in_the_right_cell_beside_the_question_text(self):
        # Given
        table = DataTable(rows=[[[Run("a")], [Run("b")]], [[Run("5")], [Run("6")]]], placement="right")
        # When
        data = items_package(side_problem(table))
        root = section_root(data)
        # Then
        tables = list(root.iter(f"{HP}tbl"))
        (beside,) = [t for t in tables if t.get("colCnt") == "2" and t.get("rowCnt") == "1"]
        (choices,) = [t for t in tables if t.get("colCnt") == "5"]
        left, right = own_cells(beside)
        self.assertIn("그림을 보고 답하시오.", texts(left))
        (nested,) = [t for t in right.iter(f"{HP}tbl")]
        self.assertEqual([texts(cell) for cell in own_cells(nested)], [["a"], ["b"], ["5"], ["6"]])
        self.assertLess(tables.index(beside), tables.index(choices))
        self.assertTrue(HwpxDocument.open(io.BytesIO(data)).validate().ok)

    def test_worksheet_without_an_approved_problem_is_refused(self):
        worksheet = golden_worksheet(count=1)
        draft = worksheet.problems[0].model_copy(update={
            "solution": worksheet.problems[0].solution.model_copy(update={"status": "draft"})})
        with self.assertRaises(APIError) as caught:
            build_hwpx(worksheet.model_copy(update={"problems": [draft]}), "teacher")
        self.assertEqual(caught.exception.code, "not_exportable")

    def test_hangul_prints_a_boxed_blank_as_its_content_in_an_equation_and_keeps_the_jamo(self):
        # Given: the problem text and step formula of server/test_pdf_export.py HANGUL_QUESTION
        from server.tests.test_pdf_export import hangul_worksheet
        # When
        data = build_hwpx(hangul_worksheet(), "teacher")
        xml = section_xml(data)
        # Then: the 한글 equation editor has no frame, so each \boxed blank is an equation of its content; the jamo of
        # the 보기 labels are in equations too; no command name or dollar reaches the text
        scripts = re.findall(r"<hp:script>(.*?)</hp:script>", xml, flags=re.DOTALL)
        self.assertTrue(any("가" in script for script in scripts), scripts)
        self.assertTrue(any("나" in script for script in scripts), scripts)
        self.assertTrue(any("ㄱ" in script and "ㄴ" in script for script in scripts), scripts)
        for leak in ("boxed", "\\text", "$"):
            self.assertNotIn(leak, xml)
        self.assertTrue(HwpxDocument.open(io.BytesIO(data)).validate().ok)

    def test_partial_export_prints_approved_problems_and_marks_the_rest(self):
        # Given: one approved problem, one draft, one without an explanation
        worksheet = partial_worksheet()
        # When
        xml = section_xml(build_hwpx(worksheet, "teacher"))
        text = "".join(texts(section_root(build_hwpx(worksheet, "teacher"))))
        # Then: the draft and the missing explanation print as 해설 없음; the draft's text is nowhere in the file
        self.assertEqual(xml.count("해설 없음"), 2)
        self.assertEqual(text.count("교사용 · 지도 포인트"), 1)  # problem 1's note; the draft's does not print
        self.assertNotIn(draft_only_text(worksheet), squashed(text))

    def test_teacher_box_may_continue_in_the_next_column(self):
        # Given: a 지도 포인트 box. Its body paragraph flows (no 문단 보호), so a tall box breaks at the end of the
        # column instead of jumping away from its problem to the top of the next one (QA 2026-11-08); the chip
        # still keeps with the first body line.
        data = build_hwpx(golden_worksheet("mistakes", 1), "teacher")
        # When
        chip, body = table_breaks(data, "지도 포인트")[:2]
        # Then
        self.assertEqual(chip["keepWithNext"], "1")
        self.assertEqual(body["keepLines"], "0")


if __name__ == "__main__":
    unittest.main()
