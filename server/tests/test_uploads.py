"""Splitting extracted text into problems."""

from __future__ import annotations

import unittest

from server.uploads import regions


def text_upload(*args, **kwargs):
    """extract_upload on the text-layer route (Config.text_problems), which these tests are about: since
    2026-11-22 a text PDF's pages are read from their images unless the operator turns that route back on."""
    from server.uploads import extract_upload
    return extract_upload(*args, text_problems=True, **kwargs)


class RegionsTests(unittest.TestCase):
    def test_a_page_title_before_the_first_number_is_not_a_problem(self):
        problems = regions("2학기 중간 대비 문제지\n1. 2x+3=11의 해를 구하시오.\n2. 꼭짓점을 구하시오.", 1)
        self.assertEqual([p.number for p in problems], ["1", "2"])

    def test_a_question_before_the_first_number_is_kept(self):
        problems = regions("다음 식의 값을 구하시오.\n1. 3+4\n2. 5+6", 1)
        self.assertEqual([p.number for p in problems], ["1", "1", "2"])

    def test_unnumbered_text_is_one_problem(self):
        self.assertEqual(len(regions("x+1=3을 푸시오.", 1)), 1)

    def test_a_table_of_bare_numbers_stays_in_its_problem(self):
        problems = regions("1. 다음 표를 보고 평균을 구하시오.\n점수\n70\n80\n90\n2. 꼭짓점을 구하시오.", 1)
        self.assertEqual([p.number for p in problems], ["1", "2"])
        self.assertTrue(all(p.text.strip() for p in problems))
        self.assertIn("90", problems[0].text)

    def test_a_bare_answer_line_stays_in_its_problem(self):
        problems = regions("1. 다음 계산의 결과를 쓰시오.\n3 × 4 =\n12\n2. 이차방정식의 해를 구하시오.\n"
                           "3. 방정식 3x - 5 = 10의 해를 구하시오.", 1)
        self.assertEqual([p.number for p in problems], ["1", "2", "3"])
        self.assertTrue(all(p.text.strip() for p in problems))
        self.assertIn("12", problems[0].text)

    def test_a_text_upload_keeps_bare_body_numbers_in_their_problem(self):
        extract_upload = text_upload

        text = "1. 다음 표를 보고 평균을 구하시오.\n점수\n70\n80\n90\n2. 꼭짓점을 구하시오."
        problems = extract_upload(text.encode(), "text/plain", "scores.txt").problems
        self.assertEqual([p.number for p in problems], ["1", "2"])
        self.assertTrue(all(p.text.strip() for p in problems))


if __name__ == "__main__":
    unittest.main()


class PdfTextTests(unittest.TestCase):
    def test_superscripts_and_math_letters_survive_extraction(self):
        import tempfile

        import pdfplumber
        import typst

        from server.pdf_export import font_paths
        from server.uploads import page_text, plain_math_letters
        self.assertEqual(plain_math_letters("𝑦 = 𝑥2 −4𝑥"), "y = x2 -4x")
        self.assertEqual(plain_math_letters("\ue0ea\ue044\ue0fc\ue045\ue047\ue0fc^\ue035\ue046\ue035\ue0fc"), "f(x)=x^2-2x")
        self.assertEqual(plain_math_letters("\ue05b^x (\ue0eb(\ue0f8)-\ue0ea(\ue0f8))\ue0e8\ue0f8"), "∫^x (g(t)-f(t))dt")
        source = '#set text(font: "Pretendard")\n1. 이차함수 $y=x^2-4x+3$의 꼭짓점을 구하시오.'
        with tempfile.NamedTemporaryFile(suffix=".pdf") as handle:
            handle.write(typst.compile(source.encode(), font_paths=font_paths()))
            handle.flush()
            with pdfplumber.open(handle.name) as pdf:
                text = page_text(pdf.pages[0])
        self.assertIn("x^2", text.replace(" ", ""))
        self.assertNotIn("𝑥", text)

    def test_a_table_of_bare_numbers_stays_in_its_problem_in_a_pdf(self):
        import typst

        from server.pdf_export import font_paths
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 15mm)\n#set text(font: "Pretendard", size: 10pt)\n'
                  '1. 다음 표는 학생 세 명의 점수이다. 점수의 평균을 구하시오.\n\n'
                  '#table(columns: 1, [점수], [70], [80], [90])\n\n'
                  '2. 이차방정식 $x^2 - 9 = 0$의 해를 구하시오.\n\n'
                  '3. 방정식 $3x - 5 = 10$의 해를 구하시오.\n')
        data = typst.compile(source.encode(), font_paths=font_paths())
        problems = extract_upload(data, "application/pdf", "table.pdf").problems
        self.assertEqual([p.number for p in problems], ["1", "2", "3"])
        self.assertTrue(all(p.text.strip() and p.crop for p in problems))


class FixtureExtractionTests(unittest.TestCase):
    """Generated papers: counts, reading order and per-column crops against the public source text."""

    def test_fixture_papers_extract_every_problem_in_order_inside_one_column(self):
        import json
        import re
        import unicodedata
        from pathlib import Path

        from server.uploads import plain_math_letters
        extract_upload = text_upload

        def normalized(text: str) -> str:
            return re.sub(r"[\s^]+", "", plain_math_letters(unicodedata.normalize("NFKC", text)))

        testdata = Path(__file__).with_name("testdata")
        manifest = json.loads((testdata / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["fixtures"])
        for fixture in manifest["fixtures"]:
            with self.subTest(fixture["file"]):
                data = (testdata / fixture["file"]).read_bytes()
                upload = extract_upload(data, "application/pdf", fixture["file"])
                numbers = fixture.get("numbers") or [str(number) for number in
                                                     range(1, len(fixture["problems"]) + 1)]
                self.assertEqual(len(upload.problems), len(numbers))
                if fixture.get("pages"):
                    self.assertEqual(len(upload.pages), fixture["pages"])
                for problem, number, source in zip(upload.problems, numbers, fixture["problems"]):
                    self.assertEqual(problem.number, number)
                    self.assertIn(normalized(source["text"]), normalized(problem.text))
                    self.assertIsNotNone(problem.crop, problem.number)
                    self.assertGreater(problem.crop[3], problem.crop[1], problem.number)
                    if fixture.get("columns") != 2 or problem.page in fixture.get("single_column_pages", []):
                        continue
                    gutter = fixture["gutter"]
                    left, _, right, _ = problem.crop
                    self.assertTrue(right <= gutter + 1e-6 or left >= gutter - 1e-6,
                                    (problem.number, problem.crop, gutter))


class AttackExtractionTests(unittest.TestCase):
    """Bare body numbers (answer lines, number tables, figure digits) never head a problem, and a one-line
    column is still read as a column. Expectations are absolute, from the manifest."""

    def test_attack_papers_extract_the_expected_problems(self):
        import json
        from pathlib import Path

        extract_upload = text_upload

        testdata = Path(__file__).with_name("testdata")
        manifest = json.loads((testdata / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["attacks"])
        for entry in manifest["attacks"]:
            with self.subTest(entry["file"]):
                kind = entry.get("kind", "pdf")
                mime = "text/plain" if kind == "text" else "application/pdf"
                problems = extract_upload((testdata / entry["file"]).read_bytes(), mime,
                                          entry["file"]).problems
                expected = entry["expected"]
                self.assertEqual(len(problems), expected, entry.get("note"))
                self.assertEqual([p.number for p in problems], [str(number) for number in range(1, expected + 1)],
                                 entry.get("note"))
                self.assertTrue(all(p.text.strip() for p in problems), entry.get("note"))
                if entry.get("columns") != 2:
                    continue
                gutter = entry["gutter"]
                for problem in problems:
                    self.assertIsNotNone(problem.crop, problem.number)
                    left, _, right, _ = problem.crop
                    self.assertLess(right - left, 0.6, (problem.number, problem.crop))
                    self.assertTrue(right <= gutter + 0.05 or left >= gutter - 0.05,
                                    (problem.number, problem.crop, gutter))


class SparseColumnTests(unittest.TestCase):
    def test_a_right_column_holding_one_two_line_problem_is_read_as_a_column(self):
        import json
        from pathlib import Path

        extract_upload = text_upload

        testdata = Path(__file__).with_name("testdata")
        manifest = json.loads((testdata / "manifest.json").read_text(encoding="utf-8"))
        fixture = next(entry for entry in manifest["fixtures"] if entry["file"] == "two_column_sparse_right.pdf")
        problems = extract_upload((testdata / fixture["file"]).read_bytes(), "application/pdf",
                                  fixture["file"]).problems
        self.assertEqual([p.number for p in problems], [str(number) for number in range(1, 7)])
        self.assertEqual(len(problems[5].text.splitlines()), 2, problems[5].text)
        left, _, right, _ = problems[5].crop
        self.assertGreaterEqual(left, fixture["gutter"] - 1e-6)
        self.assertGreater(right, fixture["gutter"])
        self.assertNotIn("선분", problems[0].text)


class SingleColumnTests(unittest.TestCase):
    def test_a_single_column_page_with_a_centred_figure_stays_one_column(self):
        import io

        import pdfplumber
        import typst

        from server.pdf_export import font_paths
        from server.uploads import columns
        extract_upload = text_upload

        source = ('#set page(paper: "a4", margin: 15mm)\n#set text(font: "Pretendard", size: 10pt)\n'
                  '1. 다음 그림에서 삼각형의 넓이를 구하시오.\n\n'
                  '#align(center)[#box(width: 55%, height: 4cm, stroke: 1pt, inset: 8pt)'
                  '[#align(center + horizon)[그림 1]]]\n\n'
                  '2. 다음 표를 보고 평균을 구하시오.\n\n'
                  '#align(center)[#table(columns: 3, [10], [20], [30], [40], [50], [60])]\n\n'
                  '3. 이차방정식 $x^2 - 9 = 0$의 해를 구하시오.\n')
        data = typst.compile(source.encode(), font_paths=font_paths())
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            self.assertEqual(columns(pdf.pages[0]), [(0.0, 1.0)])
        problems = extract_upload(data, "application/pdf", "figure.pdf").problems
        self.assertEqual([p.number for p in problems], ["1", "2", "3"])
        self.assertTrue(all(p.text.strip() for p in problems))


class TwoColumnTests(unittest.TestCase):
    def test_two_column_page_reads_each_column_and_crops_each_problem_to_its_column(self):
        # Given: a two-column exam page with a title across both columns; problems 1-5 left, 6 right
        import typst

        from server.pdf_export import font_paths
        extract_upload = text_upload
        source = ('#set page(paper: "a4", columns: 2, margin: 15mm)\n#set text(font: "Pretendard", size: 10pt)\n'
                  '#place(top + center, scope: "parent", float: true)[#text(size: 14pt)[2026학년도 모의고사 수학 영역]]\n'
                  + "\n\n".join(f"{i}. 함수 $f(x) = x^2 - {i}x$ 에 대하여 $f({i})$ 의 값을 구하시오. 단, 이 문장은 줄을 "
                                f"넘길 만큼 길게 써서 한 문항이 여러 줄이 되게 한다.\n\n#v(4cm)" for i in range(1, 7)))
        pdf = typst.compile(source.encode(), font_paths=font_paths())
        # When
        problems = extract_upload(pdf, "application/pdf", "exam.pdf").problems
        # Then: no line mixes the columns, no title fragment joins a problem, crops stay in their column
        self.assertEqual([p.number for p in problems], ["1", "2", "3", "4", "5", "6"])
        for p in problems:
            self.assertEqual(p.text.count("함수"), 1, p.text)
            self.assertNotIn("영역", p.text)
            self.assertTrue(p.text.rstrip().endswith("한다."), p.text)
        self.assertLess(problems[0].crop[2], 0.6)
        self.assertGreater(problems[5].crop[0], 0.4)
        self.assertLess(problems[0].crop[3], problems[1].crop[3])


def _without_unicode_maps(pdf: bytes) -> bytes:
    """The same PDF with every font's ToUnicode map removed, as macOS Quartz leaves an HWP export's Korean fonts."""
    import io

    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    for page in writer.pages:
        for font in page["/Resources"].get_object().get("/Font", {}).values():
            font.get_object().pop("/ToUnicode", None)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


class UnreadableTextLayerTests(unittest.TestCase):
    def setUp(self):
        import typst

        from server.pdf_export import font_paths
        source = ('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                  + "\n\n".join(f"{i}. 함수 $f(x) = x^2 - {i}x$ 에 대하여 $f({i})$ 의 값을 구하시오." for i in range(1, 4))
                  + '\n#pagebreak()\n4. 두 수의 합을 구하시오.')
        self.pdf = typst.compile(source.encode(), font_paths=font_paths())

    def test_a_pdf_whose_glyphs_have_no_unicode_reads_as_scanned_pages(self):
        # Given: a two-page worksheet whose fonts lost their ToUnicode maps, so its text layer is (cid:N) codes
        import io

        import pdfplumber

        extract_upload = text_upload
        broken = _without_unicode_maps(self.pdf)
        with pdfplumber.open(io.BytesIO(broken)) as pdf:
            self.assertIn("(cid:", pdf.pages[0].extract_text())
        # When
        upload = extract_upload(broken, "application/pdf", "exam.pdf")
        # Then: each page waits to be read from its image, as a scan does; no (cid:N) text reaches a problem
        self.assertEqual(upload.page_count, 2)
        self.assertEqual(len(upload.pages), 2)
        self.assertEqual([(p.page, p.text, p.crop) for p in upload.problems], [(1, "", None), (2, "", None)])

    def test_the_same_pdf_with_its_unicode_maps_keeps_its_text(self):
        extract_upload = text_upload
        problems = extract_upload(self.pdf, "application/pdf", "exam.pdf").problems
        self.assertEqual([p.number for p in problems], ["1", "2", "3", "4"])
        self.assertIn("구하시오", problems[0].text)

    def test_a_stray_unmapped_glyph_does_not_discard_a_readable_page(self):
        from server.uploads import UNREADABLE_SHARE, unmapped_share
        page = "1. 함수 f(x) = x^2 - 2x 에 대하여 f(2) 의 값을 구하시오. (cid:3)\n2. 두 수의 합을 구하시오."
        self.assertLess(unmapped_share([page]), UNREADABLE_SHARE)
        self.assertGreaterEqual(unmapped_share(["(cid:19)(cid:17) (cid:33837)(cid:28677) f(x)=x2"]), UNREADABLE_SHARE)
        self.assertEqual(unmapped_share(["", "1. 구하시오."]), 0.0)


def _scan_page(label: str):
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(image).text((100, 100), label, fill="black")
    return image


class PagesWithoutTextTests(unittest.TestCase):
    """A page with no text layer waits to be read from its image: a placeholder with no band (crop), which is what
    the screen and the transcribe job look for. Before 2026-11-06 such a page got a whole-page band, so a scanned PDF
    never offered "스캔한 쪽 읽기" and a scanned page inside a printed PDF could not be read."""

    def test_a_scanned_pdf_gives_each_page_a_placeholder_without_a_band(self):
        import io

        extract_upload = text_upload
        pages = [_scan_page(f"{n}. scanned") for n in (1, 2)]
        buffer = io.BytesIO()
        pages[0].save(buffer, format="PDF", save_all=True, append_images=pages[1:])
        upload = extract_upload(buffer.getvalue(), "application/pdf", "scan.pdf")
        self.assertEqual([(p.page, p.text, p.crop) for p in upload.problems], [(1, "", None), (2, "", None)])

    def test_a_scanned_page_inside_a_printed_pdf_waits_to_be_read_and_the_printed_page_keeps_its_problems(self):
        import io

        import typst
        from pypdf import PdfReader, PdfWriter

        from server.pdf_export import font_paths
        extract_upload = text_upload
        printed = typst.compile('#set text(font: "Pretendard")\n1. 함수 $f(x)=x^2-2x$ 에 대하여 $f(3)$ 의 값을 구하시오.\n\n'
                                '2. 두 수의 합을 구하시오.'.encode(), font_paths=font_paths())
        scanned = io.BytesIO()
        _scan_page("3. scanned").save(scanned, format="PDF")
        writer = PdfWriter()
        for page in [*PdfReader(io.BytesIO(printed)).pages, *PdfReader(scanned).pages]:
            writer.add_page(page)
        mixed = io.BytesIO()
        writer.write(mixed)
        problems = extract_upload(mixed.getvalue(), "application/pdf", "mixed.pdf").problems
        self.assertEqual([(p.page, p.number) for p in problems], [(1, "1"), (1, "2"), (2, "1")])
        self.assertTrue(all(p.text and p.crop for p in problems[:2]))
        self.assertEqual((problems[2].text, problems[2].crop), ("", None))


def _with_wrong_startxref(pdf: bytes) -> bytes:
    """The same PDF whose startxref points a few bytes past the table: the defect of a file cut and re-joined by a
    mail client or a converter, which pypdf repairs by scanning for the objects."""
    import re
    found = list(re.finditer(rb"startxref\s+(\d+)", pdf))[-1]
    return pdf[:found.start(1)] + str(int(found.group(1)) + 7).encode() + pdf[found.end(1):]


class DamagedPdfTests(unittest.TestCase):
    """Before 2026-11-08 the worker opened PDFs with strict=True, so a recoverable defect was a bare 422 and the
    operator's log held no reason. Repairs and refusals are now logged at warning level without the file's name,
    text or images; the teacher's message is unchanged."""

    def setUp(self):
        import typst

        from server.pdf_export import font_paths
        self.pdf = typst.compile('#set text(font: "Pretendard")\n1. 함수 $f(x)=x^2$ 에 대하여 $f(3)$ 의 값을 구하시오.'.encode(),
                                 font_paths=font_paths())

    def test_a_pdf_with_a_wrong_startxref_is_read_and_the_repair_is_logged(self):
        import io

        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        extract_upload = text_upload
        broken = _with_wrong_startxref(self.pdf)
        with self.assertRaises(PdfReadError):
            PdfReader(io.BytesIO(broken), strict=True)  # the defect is real: the strict reader refuses it
        with self.assertLogs("server.uploads", level="WARNING") as logs:
            upload = extract_upload(broken, "application/pdf", "김철수_수학_시험지.pdf")
        self.assertEqual([(p.page, p.number) for p in upload.problems], [(1, "1")])
        self.assertIn("구하시오", upload.problems[0].text)
        self.assertEqual(len(upload.pages), 1)
        record = "\n".join(logs.output)
        self.assertIn("upload.repaired", record)
        self.assertIn("startxref", record)
        self.assertNotIn("김철수", record)
        self.assertNotIn("구하시오", record)

    def test_an_unreadable_pdf_keeps_its_message_and_logs_the_reason(self):
        from server.models import APIError
        extract_upload = text_upload
        garbage = b"%PDF-1.7\n" + b"\x00garbage" * 100
        with self.assertLogs("server.uploads", level="WARNING") as logs, self.assertRaises(APIError) as caught:
            extract_upload(garbage, "application/pdf", "exam.pdf")
        self.assertEqual((caught.exception.status, caught.exception.code), (422, "invalid_source"))
        self.assertEqual(caught.exception.message, "파일이 손상됐거나 너무 커서 읽지 못했어요. 다른 파일로 다시 올려 주세요.")
        record = "\n".join(logs.output)
        self.assertIn("upload.rejected code=invalid_source", record)
        self.assertRegex(record, r"reason=\w+Error")
        self.assertNotIn("exam.pdf", record)

    def test_the_reason_never_carries_a_slice_of_the_file(self):
        from server.upload_worker import _reason
        reason = _reason(ValueError("unexpected token b'\\x00garbage\\x00garbage' at 12\nnext line"))
        self.assertEqual(reason, "ValueError: unexpected token b'…' at 12 next line")
        self.assertEqual(_reason(RuntimeError()), "RuntimeError")
