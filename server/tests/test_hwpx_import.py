"""HWPX read from its own XML (server/hwpx_import.py): ForTeachers' exports come back as the problems they printed,
any other 한글 file is cut into problems at its numbers, and what cannot be read goes to the LibreOffice path."""

import io
import re
import unittest
import zipfile
from unittest import mock
from urllib.parse import quote

from PIL import Image

from server import hwpx_import, office
from server.export_document import Choices, question_parts
from server.hwpx_export import build_hwpx, eqedit
from server.models import APIError, Problem
from server.stage_contracts import Asset, SourceRef, TableBlock
from server.testing import RunningServer
from server.tests.test_docx_export import golden_worksheet
from server.uploads import extract_upload


def _png(colour: str = "red", size: tuple[int, int] = (40, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, format="PNG")
    return buffer.getvalue()


def _shape(text: str) -> tuple[str, list]:
    """What the export prints of a problem text: its points and its items, each formula as its 한글 script, so two
    texts that differ only in how the LaTeX is spaced print the same."""
    def runs(items) -> list:
        out = []
        for run in items:
            if run.formula:
                out.append(("formula", eqedit(run.text) or run.text))
            elif run.text.strip():
                out.append(("text", " ".join(run.text.split())))
        return out
    points, items = question_parts(text)
    return points, [("choices", [runs(option) for option in item.options]) if isinstance(item, Choices)
                    else (item.style, runs(item.runs)) for item in items]


SOURCE = SourceRef(sourceId="s0", documentHash="sha256:" + "0" * 64, page=1, crop=(0.0, 0.0, 1.0, 1.0))
FIGURE_PROBLEM = Problem(
    id="fig", number="7", confirmed=True, sourceRefs=[SOURCE],
    text="그림과 같이 좌표평면 위에 세 점 $A$, $B$, $C$가 있다. [3점]\n(가) $\\overline{AB} = 5$\n(나) $\\angle ABC = 90^{\\circ}$\n"
         "삼각형 $ABC$의 넓이를 구하시오.\n① $6$ ② $10$ ③ $12$ ④ $15$ ⑤ $20$",
    assets=[Asset(id="a1", problemId="fig", contentHash="sha256:" + "1" * 64, mediaType="image/png", source=SOURCE),
            Asset(id="a2", problemId="fig", contentHash="sha256:" + "2" * 64, mediaType="image/png", source=SOURCE)],
    figureLayout={"a1": "right", "a2": "below", "t1": "below"},
    blocks=[TableBlock(id="t1", kind="table", rows=[["$x$", "1", "2"], ["$P(X=x)$", "$\\frac{1}{3}$", "$\\frac{2}{3}$"]])])


def _with_figure_problem():
    worksheet = golden_worksheet("standard", 6)
    return worksheet.model_copy(update={"problems": [*worksheet.problems, FIGURE_PROBLEM]})


def _figures(problem, asset):
    return _png("red" if asset.id == "a1" else "blue")


class OwnExportTests(unittest.TestCase):
    def test_an_export_comes_back_as_the_problems_it_printed(self):
        for frame in ("standard", "mistakes", "lesson"):
            worksheet = golden_worksheet(frame, 20)
            for edition in ("teacher", "student"):
                with self.subTest(frame=frame, edition=edition):
                    # When
                    imported = hwpx_import.read_hwpx(build_hwpx(worksheet, edition), "upload1")
                    # Then: the same numbers, in order, and each problem prints as it did
                    self.assertEqual([p.number for p in imported.problems], [p.number for p in worksheet.problems])
                    for original, read in zip(worksheet.problems, imported.problems, strict=True):
                        self.assertEqual(_shape(read.text), _shape(original.text), original.number)
                        self.assertFalse(read.confirmed)
                        self.assertIsNone(read.solution)

    def test_the_explanation_stays_out_and_the_figures_and_tables_come_back(self):
        # Given: a problem with conditions, choices, a figure beside its text, one below it and a data table
        worksheet = _with_figure_problem()
        data = build_hwpx(worksheet, "teacher", figures=_figures)
        # When
        imported = hwpx_import.read_hwpx(data, "upload1")
        # Then
        problem = imported.problems[-1]
        self.assertEqual(problem.number, "7")
        self.assertEqual(_shape(problem.text), _shape(FIGURE_PROBLEM.text))
        self.assertEqual([problem.figureLayout[a.id] for a in problem.assets], ["right", "below"])
        self.assertEqual(len(imported.figures), 2)
        colours = [Image.open(io.BytesIO(imported.figures[a.source.page - 1])).getpixel((5, 5)) for a in problem.assets]
        self.assertEqual(colours, [(255, 0, 0), (0, 0, 255)])
        self.assertTrue(all(a.source.sourceId == "upload1" and a.source.crop == (0.0, 0.0, 1.0, 1.0) for a in problem.assets))
        self.assertEqual({a.source.documentHash for a in problem.assets}, {hwpx_import._fingerprint(data)})
        self.assertTrue(problem.needsFigure)
        table = next(b for b in problem.blocks if isinstance(b, TableBlock))
        self.assertEqual(table.rows[0], ["$x$", "1", "2"])
        self.assertEqual(problem.figureLayout[table.id], "below")
        # And: no step, answer or teacher note of the explanations came along
        steps = [b.body for p in worksheet.problems for b in (p.solution.document if p.solution else []) if b.body.strip()]
        text = "\n".join(p.text for p in imported.problems)
        self.assertTrue(steps)
        for step in steps:
            hangul = max(re.findall(r"[가-힣 ]{12,}", step) or [""], key=len).strip()
            if hangul and hangul not in "\n".join(p.text for p in worksheet.problems):
                self.assertNotIn(hangul, text)


def _hancom_file(paragraphs: list[str | tuple[str, str]], picture: bool = False) -> bytes:
    """A 한글 file as a teacher writes it: plain paragraphs, (text, equation script) pairs, and maybe a picture."""
    from hwpx import HwpxDocument

    document = HwpxDocument.new()
    for item in paragraphs:
        if isinstance(item, tuple):
            paragraph = document.add_paragraph(item[0])
            paragraph.add_equation(item[1])
        else:
            document.add_paragraph(item)
    if picture:
        document.add_picture(_png("green"), "png", width_mm=20, height_mm=15)
        document.add_paragraph("그림에서 색칠한 부분의 넓이를 구하시오.")
    return document.to_bytes()


class OtherHancomFileTests(unittest.TestCase):
    def test_a_teachers_file_is_cut_into_problems_at_its_numbers(self):
        # Given
        data = _hancom_file(["2학기 중간고사 대비", ("1. 다음 식의 값을 구하시오. ", "{1} over {2} + sqrt {2}"),
                             "2. 옳은 것은?", "① 1", "② 2", "③ 3", "④ 4", "⑤ 5", "3. 아래 그림을 보고 답하시오."],
                            picture=True)
        # When
        imported = hwpx_import.read_hwpx(data, "upload1")
        # Then: the title stays out, the equation is LaTeX, the options are on the last line
        self.assertEqual([p.number for p in imported.problems], ["1", "2", "3"])
        self.assertEqual(imported.problems[0].text, "다음 식의 값을 구하시오. $\\frac{1}{2} + \\sqrt{2}$")
        self.assertEqual(imported.problems[1].text, "옳은 것은?\n① 1 ② 2 ③ 3 ④ 4 ⑤ 5")
        self.assertEqual(len(imported.problems[2].assets), 1)
        self.assertIn("넓이를 구하시오", imported.problems[2].text)
        self.assertEqual(len(imported.figures), 1)

    def test_a_file_that_is_not_a_worksheet_is_left_to_the_page_images(self):
        for data in (_hancom_file(["회의록", "참석자 명단"]), _hancom_file([], picture=False),
                     _hancom_file(["1", "2", "3"])):
            with self.subTest(), self.assertRaises(hwpx_import.Unreadable):
                hwpx_import.read_hwpx(data, "upload1")


def _rezip(data: bytes, name: str, content: bytes) -> bytes:
    source, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for entry in source.infolist():
            target.writestr(entry, content if entry.filename == name else source.read(entry))
    return out.getvalue()


XXE = (b'<?xml version="1.0"?><!DOCTYPE hs:sec [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
       b'<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
       b'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"><hp:p><hp:run><hp:t>1. &x; ?</hp:t>'
       b"</hp:run></hp:p></hs:sec>")


class UploadTests(unittest.TestCase):
    def test_an_exported_hwpx_uploads_as_problems_with_their_figures(self):
        # Given
        data = build_hwpx(_with_figure_problem(), "teacher", figures=_figures)
        # When
        with mock.patch("server.uploads.office_to_pdf") as convert:
            upload = extract_upload(data, "application/octet-stream", "해설지-교사용.hwpx")
        # Then: no conversion, no page to read; each figure is a page the problem's assets point at
        convert.assert_not_called()
        self.assertEqual((upload.kind, upload.mime, upload.original), ("text", "application/hwp+zip", data))
        self.assertIsNone(upload.unreadable)
        self.assertEqual(len(upload.pages), 2)
        self.assertTrue(all(page.startswith(b"\x89PNG") for page in upload.pages))
        self.assertEqual(upload.problems[-1].assets[0].source.sourceId, upload.source_id)
        self.assertEqual(len(upload.problems), 7)

    def test_a_hwpx_the_xml_cannot_read_goes_to_the_converter(self):
        damaged = _rezip(_hancom_file(["1. 구하시오."]), "Contents/section0.xml", b"not xml")
        with mock.patch("server.uploads.office_to_pdf", side_effect=APIError(422, "office_failed", office.FAILED)) as convert, \
                self.assertRaises(APIError):
            extract_upload(damaged, "application/octet-stream", "깨진 파일.hwpx")
        convert.assert_called_once()

    def test_a_hwpx_declaring_a_dtd_is_refused_before_any_parser_or_converter(self):
        data = _rezip(_hancom_file(["1. 구하시오."]), "Contents/section0.xml", XXE)
        self.assertTrue(office.declares_dtd(data))
        with mock.patch("server.uploads.office_to_pdf") as convert, self.assertRaises(APIError) as raised:
            extract_upload(data, "application/octet-stream", "x.hwpx")
        convert.assert_not_called()
        self.assertEqual((raised.exception.status, raised.exception.code), (422, "office_failed"))
        self.assertNotIn("root:", raised.exception.message)

    def test_the_converter_refuses_a_document_declaring_a_dtd(self):
        data = _rezip(_hancom_file(["1. 구하시오."]), "Contents/section0.xml", XXE)
        with mock.patch.object(office, "soffice", return_value="/bin/false"), \
                mock.patch.object(office, "profile_template") as template, \
                mock.patch.object(office, "_run") as run, self.assertRaises(APIError) as raised:
            template.return_value.__truediv__.return_value.is_file.return_value = True
            office.office_to_pdf(data, "hwpx")
        run.assert_not_called()
        self.assertEqual(raised.exception.code, "office_failed")
        self.assertFalse(office.declares_dtd(office.minimal_docx(["1. 문제"])))

    def test_the_figures_of_an_uploaded_export_are_served(self):
        # Given
        running = RunningServer()
        self.addCleanup(running.close)
        browser = running.browser
        data = build_hwpx(_with_figure_problem(), "teacher", figures=_figures)
        # When
        worksheet = browser.worksheet()
        response = browser.request("POST", f"/api/worksheets/{worksheet['id']}/source", raw=data,
                                   headers={"Content-Type": "application/octet-stream", "X-File-Name": quote("해설지.hwpx")})
        # Then
        self.assertEqual(response.status, 200, response.data)
        uploaded = response.data
        self.assertEqual((uploaded["source"]["kind"], uploaded["source"]["pageCount"]), ("text", 1))
        problem = uploaded["problems"][-1]
        self.assertEqual(len(problem["assets"]), 2)
        served = browser.request("GET", f"/api/worksheets/{worksheet['id']}/problems/{problem['id']}/assets/"
                                        f"{problem['assets'][0]['id']}.png")
        self.assertEqual(served.status, 200)
        self.assertEqual(Image.open(io.BytesIO(served.body)).getpixel((5, 5))[:3], (255, 0, 0))


if __name__ == "__main__":
    unittest.main()
