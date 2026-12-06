"""A text PDF whose text layer lost its math, page furniture, section tags, heads without trailing text, and the
page limit (pilot QA of 2026-11-08: 수능-style HWP exports, 20 and 40 pages)."""

from __future__ import annotations

import io
import unittest
from pathlib import Path


def text_upload(*args, **kwargs):
    """extract_upload on the text-layer route (Config.text_problems), which these tests are about: since
    2026-11-22 a text PDF's pages are read from their images unless the operator turns that route back on."""
    from server.uploads import extract_upload
    return extract_upload(*args, text_problems=True, **kwargs)


TESTDATA = Path(__file__).with_name("testdata")


def _typst(source: str) -> bytes:
    import typst

    from server.pdf_export import font_paths
    return typst.compile(source.encode(), font_paths=font_paths())


# HWP's equation editor maps its glyphs to the Private Use Area: digits 1-9 are U+E034-U+E03C, 0 is U+E03D and the
# fraction bar is U+E06D. This CMap gives a second Helvetica the same mapping, so a run drawn with it is "equation"
# text while runs in the first Helvetica stay ordinary text.
_PUA_CMAP = (b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /HwpEq def\n"
             b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n1 beginbfrange\n<31> <39> <E034>\nendbfrange\n"
             b"2 beginbfchar\n<30> <E03D>\n<2F> <E06D>\nendbfchar\nendcmap\nCMapName currentdict /CMap defineresource pop\n"
             b"end\nend")
# HWP's symbol fonts (bullets, check marks) map to the Private Use Area too, outside the equation editor's glyphs:
# this CMap sends l and n to U+F06C and U+F06E, as a Wingdings-style bullet font does.
_SYMBOL_CMAP = (b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /HwpSym def\n"
                b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n2 beginbfchar\n<6C> <F06C>\n<6E> <F06E>\n"
                b"endbfchar\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend")


def _hwp_like_pdf(pages: list[list[list[tuple[str, str]]]]) -> bytes:
    """A PDF laid out like an HWP export: each page is a list of lines, each line a list of ("text" | "math" |
    "symbol", run). Text runs use an ordinary font, math runs the equation font whose glyphs map to the Private Use
    Area, symbol runs a bullet font whose glyphs map to private-use code points outside the equation editor's."""
    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 5 0 R >>",
               b"<< /Length %d >>\nstream\n" % len(_PUA_CMAP) + _PUA_CMAP + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 7 0 R >>",
               b"<< /Length %d >>\nstream\n" % len(_SYMBOL_CMAP) + _SYMBOL_CMAP + b"\nendstream"]
    fonts = {"text": "F1", "math": "F2", "symbol": "F3"}
    kids = []
    for lines in pages:
        parts = []
        for index, runs in enumerate(lines):
            parts.append(f"BT /F1 11 Tf 72 {760 - 18 * index} Td")
            for kind, run in runs:
                parts.append(f"/{fonts[kind]} 11 Tf ({escape(run)}) Tj")
            parts.append("ET")
        body = "\n".join(parts).encode("latin-1")
        kids.append(len(objects) + 1)
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]"
                       b" /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 6 0 R >> >>"
                       b" /Contents %d 0 R >>" % (len(objects) + 2))
        objects.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
    objects[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % at for at in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


MATH_PAGE = [[("text", "1. Compute "), ("math", "3/4 x 2/5"), ("text", " and simplify.")],
             [("text", "(1) 1  (2) 2  (3) 3  (4) 4  (5) 5")],
             [("text", "2. Solve "), ("math", "2x + 3 = 11"), ("text", " for x.")]]
PROSE_PAGE = [[("text", "1. Solve for x when x plus two is seven.")],
              [("text", "2. Write the next even number after eight.")]]


class MathLostTextLayerTests(unittest.TestCase):
    def test_private_use_math_glyphs_send_the_page_to_image_reading(self):
        # Given: a page whose equations are drawn with HWP's equation font (glyphs in the Private Use Area)
        import pdfplumber

        extract_upload = text_upload
        pdf = _hwp_like_pdf([MATH_PAGE])
        with pdfplumber.open(io.BytesIO(pdf)) as reader:
            self.assertIn("", reader.pages[0].extract_text())  # the layer really holds 3/4 as codes
        # When
        upload = extract_upload(pdf, "application/pdf", "exam.pdf")
        # Then: the page waits to be read from its image, and the file says why; the layer's own problem numbers
        # stay as the placeholders the reading must fill (no choices under either)
        self.assertEqual([(p.page, p.number, p.text, p.crop, p.expectedChoices) for p in upload.problems],
                         [(1, "1", "", None, 0), (1, "2", "", None, 0)])
        self.assertEqual(upload.unreadable, "math")

    def test_the_same_page_in_text_glyphs_splits_for_free(self):
        extract_upload = text_upload
        upload = extract_upload(_hwp_like_pdf([[[(k if k == "text" else "text", r) for k, r in line] for line in MATH_PAGE]]),
                                "application/pdf", "exam.pdf")
        self.assertEqual([p.number for p in upload.problems], ["1", "2"])
        self.assertIn("3/4", upload.problems[0].text)
        self.assertTrue(all(p.crop for p in upload.problems))
        self.assertIsNone(upload.unreadable)

    def test_routing_is_per_page(self):
        # Given: a prose page followed by a page whose math is in equation glyphs
        extract_upload = text_upload
        upload = extract_upload(_hwp_like_pdf([PROSE_PAGE, MATH_PAGE]), "application/pdf", "exam.pdf")
        # Then: the prose page keeps its free problems, only the math page waits for its image
        self.assertEqual([(p.page, p.number, bool(p.text)) for p in upload.problems],
                         [(1, "1", True), (1, "2", True), (2, "1", False), (2, "2", False)])
        self.assertEqual(upload.unreadable, "math")

    def test_stacked_fractions_and_limits_send_a_page_to_image_reading(self):
        # Given: a PDF from another producer whose display fractions put numerator and denominator on their own lines
        extract_upload = text_upload
        pdf = _typst('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                     '1. $ lim_(x -> 2) (x^2-4)/(x-2) $ 의 값을 구하시오.\n\n2. $ (1)/(2) + (1)/(3) $ 의 값을 구하시오.\n')
        upload = extract_upload(pdf, "application/pdf", "exam.pdf")
        self.assertEqual([(p.page, p.number, p.text, p.crop) for p in upload.problems],
                         [(1, "1", "", None), (1, "2", "", None)])
        self.assertEqual(upload.unreadable, "math")

    def test_inline_superscripts_and_our_own_exporter_stay_on_the_text_path(self):
        extract_upload = text_upload
        prose = _typst('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n= 2학기 중간 대비\n\n'
                       '1. 이차방정식 $x^2-5x+6=0$의 두 근을 구하시오.\n\n2. 함수 $f(x)=x^2-4x+3$의 최솟값을 구하시오.\n\n'
                       '3. 방정식 $3x-5=10$의 해를 구하시오.\n\n① 3 ② 4 ③ 5 ④ 6 ⑤ 7\n\n'
                       '4. 다음 표를 보고 평균을 구하시오.\n\n#table(columns: 3, [10], [20], [30], [40], [50], [60])\n')
        upload = extract_upload(prose, "application/pdf", "prose.pdf")
        self.assertEqual([p.number for p in upload.problems], ["1", "2", "3", "4"])
        self.assertIn("x^2", upload.problems[0].text.replace(" ", ""))
        self.assertIsNone(upload.unreadable)
        for name in ("exporter_two_page_20.pdf", "two_column_choices.pdf"):
            with self.subTest(name):
                upload = extract_upload((TESTDATA / name).read_bytes(), "application/pdf", name)
                self.assertTrue(all(p.text.strip() for p in upload.problems))
                self.assertIsNone(upload.unreadable)

    def test_the_rule_has_a_margin_on_both_sides(self):
        import pdfplumber

        from server.uploads import PRIVATE_USE_SHARE, STACKED_LINES, math_layer
        with pdfplumber.open(io.BytesIO(_hwp_like_pdf([MATH_PAGE, PROSE_PAGE]))) as pdf:
            share, stacked = math_layer(pdf.pages[0])
            self.assertGreaterEqual(share, 2 * PRIVATE_USE_SHARE)
            self.assertEqual(math_layer(pdf.pages[1]), (0.0, 0))
        with pdfplumber.open(io.BytesIO((TESTDATA / "two_column_choices.pdf").read_bytes())) as pdf:
            share, stacked = math_layer(pdf.pages[0])
            self.assertEqual(share, 0.0)
            self.assertLess(stacked, STACKED_LINES)

    def test_subscripts_beside_their_letters_keep_a_sequences_page_on_the_text_path(self):
        # Given: a clean PDF of sequence problems whose subscripts (a_n, a_1, b_2, S_n, a subscript under a square)
        # come out of the text layer as small lines of their own beside their letters
        import pdfplumber

        from server.uploads import math_layer
        extract_upload = text_upload
        pdf = _typst('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                     '1. 수열 ${a_n}$이 $a_1 = 2$, $a_(n+1) = a_n + 3$을 만족시킬 때, $a_10$의 값을 구하시오.\n\n'
                     '2. 등비수열 ${b_n}$에 대하여 $b_2 = 6$, $b_5 = 48$일 때, $b_1$의 값을 구하시오.\n\n'
                     '3. $S_n = n^2 + n$이고 $a_1^2 + a_2^2 = 5$일 때, $a_5$의 값을 구하시오.\n')
        with pdfplumber.open(io.BytesIO(pdf)) as reader:
            self.assertEqual(math_layer(reader.pages[0]), (0.0, 0))
        # When
        upload = extract_upload(pdf, "application/pdf", "sequences.pdf")
        # Then: the page splits for free instead of waiting for a paid page read
        self.assertEqual([p.number for p in upload.problems], ["1", "2", "3"])
        self.assertIsNone(upload.unreadable)

    def test_private_use_symbols_that_are_not_math_glyphs_stay_on_the_text_path(self):
        # Given: a prose page whose lines end in bullets from a symbol font mapped to the Private Use Area
        import pdfplumber

        from server.uploads import math_layer
        extract_upload = text_upload
        pdf = _hwp_like_pdf([[[*line, ("text", " "), ("symbol", "ln")] for line in PROSE_PAGE]])
        with pdfplumber.open(io.BytesIO(pdf)) as reader:
            self.assertIn("\uf06c", reader.pages[0].extract_text())  # the layer really holds private-use bullets
            self.assertEqual(math_layer(reader.pages[0]), (0.0, 0))
        # When
        upload = extract_upload(pdf, "application/pdf", "prose.pdf")
        # Then: only the equation editor's glyphs mean lost math
        self.assertEqual([p.number for p in upload.problems], ["1", "2"])
        self.assertIsNone(upload.unreadable)


class PageFurnitureTests(unittest.TestCase):
    def test_repeated_headers_footers_and_page_numbers_leave_problem_text(self):
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 20mm, header: [2026학년도 모의평가 문제지 #h(1fr) 수학 영역], '
                  'footer: [#align(center)[#context counter(page).display()] #align(right)[이 문제지에 관한 저작권은 ○○에 있습니다.]])\n'
                  '#set text(font: "Pretendard", size: 11pt)\n'
                  + "\n#pagebreak()\n".join("\n\n".join(f"{n}. 방정식 $2x+{n}=11$의 해를 구하시오." for n in (2 * p + 1, 2 * p + 2))
                                             for p in range(3)))
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([p.number for p in upload.problems], [str(n) for n in range(1, 7)])
        for p in upload.problems:
            self.assertNotIn("저작권", p.text)
            self.assertNotIn("모의평가", p.text)
            self.assertTrue(p.text.rstrip().endswith("구하시오."), p.text)

    def test_a_heading_at_the_top_of_the_right_column_does_not_join_the_left_columns_last_problem(self):
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 20mm, columns: 2)\n#set text(font: "Pretendard", size: 11pt)\n'
                  '1. 방정식 $2x+1=11$의 해를 구하시오.\n\n2. 방정식 $2x+3=11$의 해를 구하시오.\n\n#colbreak()\n'
                  '#text(size: 20pt, weight: "bold")[수학 영역(미적분)]\n\n#v(2.5cm)\n\n3. 방정식 $2x+5=11$의 해를 구하시오.\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([p.number for p in upload.problems], ["1", "2", "3"])
        self.assertNotIn("미적분", upload.problems[1].text)
        self.assertEqual([p.subject for p in upload.problems], ["미적분"] * 3)

    def test_a_problem_continued_at_the_top_of_the_right_column_keeps_its_lines(self):
        # Given: problem 1 runs on at the top of the right column (a 보기 line, a formula, a sentence, a condition,
        # its points and its choices), set apart from problem 2 by a blank gap like a heading would be
        extract_upload = text_upload
        tail = ["ㄱ. 첫째 조건", "$f(x) = x^2 + 1$", "두 수의 합은 10이다.", "(단, 두 수는 자연수)", "[4점]",
                "① 1 ② 2 ③ 3 ④ 4 ⑤ 5"]
        source = ('#set page(paper: "a4", margin: 20mm, columns: 2)\n#set text(font: "Pretendard", size: 11pt)\n'
                  '1. 다음 조건을 만족시키는 함수 $f(x)$에 대하여 옳은 것만을 <보기>에서 있는 대로 고른 것은?\n\n'
                  '(단, $x$는 실수이다.)\n#colbreak()\n' + "\n\n".join(tail)
                  + '\n\n#v(3cm)\n\n2. 방정식 $2x+3=11$의 해를 구하시오.\n')
        # When
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        # Then: every continued line stays in problem 1, and none joins problem 2
        self.assertEqual([p.number for p in upload.problems], ["1", "2"])
        first, second = (p.text.replace(" ", "") for p in upload.problems)
        for line in ("ㄱ.첫째조건", "f(x)=x^2+1", "두수의합은10이다.", "(단,두수는자연수)", "[4점]", "①1②2③3④4⑤5"):
            self.assertIn(line, first)
            self.assertNotIn(line, second)

    def test_a_condition_line_or_a_formula_under_a_figure_stays_in_its_problem(self):
        # Given: a problem whose last line (a condition, a centred formula) sits at the page foot below a figure gap
        extract_upload = text_upload
        page = ('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                '1. 그림과 같이 삼각형 ABC에서 선분 AB의 길이를 구하시오. [4점]\n\n#v(1fr)\n\n')
        for last, kept in (("(단, $a$와 $b$는 서로소인 자연수이다.)", "서로소인자연수"),
                           ("#align(center)[$ (3^4 - 1)/(3^2 + 1) $]", "3^4-1")):
            with self.subTest(kept):
                # When
                upload = extract_upload(_typst(page + last + "\n"), "application/pdf", "exam.pdf")
                # Then
                self.assertEqual([p.number for p in upload.problems], ["1"])
                self.assertIn(kept, upload.problems[0].text.replace(" ", ""))

    def test_a_single_pages_number_and_copyright_line_are_still_dropped(self):
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 20mm, footer: [#align(center)[7] '
                  '#align(center)[이 문제지에 관한 저작권은 ○○에 있습니다.]])\n#set text(font: "Pretendard", size: 11pt)\n'
                  '1. 그림과 같이 삼각형 ABC에서 선분 AB의 길이를 구하시오. [4점]\n\n#v(1fr)\n\n'
                  '(단, $a$와 $b$는 서로소인 자연수이다.)\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        text = upload.problems[0].text
        self.assertIn("서로소", text)
        self.assertNotIn("저작권", text)
        self.assertNotIn("7", text)

    def test_a_short_last_page_holding_the_previous_problems_choices_is_not_a_cover(self):
        # Given: a two-page paper whose second page holds only the end of problem 2 (its choices, or its 보기)
        extract_upload = text_upload
        head = ('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                '1. 방정식 $2x+1=11$의 해를 구하시오.\n\n2. 다음 중 옳은 것만을 있는 대로 고른 것은?\n#pagebreak()\n')
        for tail, kept in (("① 1 ② 2 ③ 3 ④ 4 ⑤ 5", "①"), ("ㄱ. 첫째 조건\n\nㄴ. 둘째 조건", "ㄴ.")):
            with self.subTest(kept):
                # When
                upload = extract_upload(_typst(head + tail + "\n"), "application/pdf", "exam.pdf")
                # Then: the second page's text is the end of problem 2, not skipped as a cover nor a new problem
                self.assertEqual([p.number for p in upload.problems], ["1", "2"])
                self.assertIn(kept, upload.problems[1].text)

    def test_text_before_a_pages_first_number_continues_the_previous_pages_last_problem(self):
        # Given: problem 2 runs over the page break; page 2 goes on with its condition before problem 3 starts
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                  '1. 방정식 $2x+1=11$의 해를 구하시오.\n\n2. 함수 $f(x)=x^2+a x$가 다음 조건을 만족시킬 때,\n#pagebreak()\n'
                  '상수 $a$의 값은? (단, $a$는 정수이다.)\n\n3. 방정식 $3x+1=10$의 해를 구하시오.\n')
        # When
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        # Then: no problem "1" made from the continuation, and problem 2 keeps its end
        self.assertEqual([p.number for p in upload.problems], ["1", "2", "3"])
        self.assertIn("정수이다", upload.problems[1].text)
        self.assertNotIn("정수이다", upload.problems[2].text)

    def test_the_notice_block_is_dropped(self):
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 20mm)\n#set text(font: "Pretendard", size: 11pt)\n'
                  '22. 방정식 $2x+1=11$의 해를 구하시오.\n\n#v(8cm)\n\n\\* 확인 사항\n\n'
                  '◦답안지의 해당란에 필요한 내용을 정확히 기입(표기)했는지 확인하시오.\n\n'
                  '◦이어서, ｢선택과목(확률과 통계)｣ 문제가 제시되오니, 자신이 선택한 과목인지 확인하시오.\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([(p.number, p.subject) for p in upload.problems], [("22", None)])
        self.assertNotIn("확인 사항", upload.problems[0].text)
        self.assertNotIn("답안지", upload.problems[0].text)

    def test_our_exporters_footer_leaves_the_last_problem(self):
        extract_upload = text_upload
        upload = extract_upload((TESTDATA / "exporter_from21.pdf").read_bytes(), "application/pdf", "exporter_from21.pdf")
        self.assertTrue(upload.problems)
        for p in upload.problems:
            self.assertNotIn("ForTeachers", p.text)

    def test_a_page_of_furniture_only_makes_no_problem(self):
        extract_upload = text_upload
        source = ('#set page(paper: "a4", margin: 20mm, footer: [#align(center)[#context counter(page).display()]])\n'
                  '#set text(font: "Pretendard", size: 11pt)\n#align(center)[#text(size: 24pt)[수학 영역]]\n#pagebreak()\n'
                  '1. 방정식 $2x+1=11$의 해를 구하시오.\n\n2. 방정식 $2x+3=11$의 해를 구하시오.\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([(p.page, p.number) for p in upload.problems], [(2, "1"), (2, "2")])


class ImageFirstRouteTests(unittest.TestCase):
    """Since 2026-11-22 every text PDF page is read from its image (내신 QA: school papers broke the text route in
    ways no rule foresaw). The text layer still gives the reader its hints, leaves out covers and keeps sections."""

    def test_every_page_waits_with_the_layers_numbers_as_hints(self):
        from server.uploads import extract_upload
        # Given: a prose page whose layer is clean, then a page whose math is in equation glyphs
        upload = extract_upload(_hwp_like_pdf([PROSE_PAGE, MATH_PAGE]), "application/pdf", "exam.pdf")
        # Then: no problem is made from the layer; each printed number waits with its choice count
        self.assertEqual([(p.page, p.number, p.text, p.expectedChoices is not None) for p in upload.problems],
                         [(1, "1", "", True), (1, "2", "", True), (2, "1", "", True), (2, "2", "", True)])
        self.assertEqual(upload.unreadable, "math")  # one page lost its math: the screen says so
        prose = extract_upload(_hwp_like_pdf([PROSE_PAGE]), "application/pdf", "prose.pdf")
        self.assertEqual(([p.text for p in prose.problems], prose.unreadable), (["", ""], "layer"))

    def test_a_cover_still_makes_nothing_and_sections_are_kept(self):
        from server.uploads import extract_upload
        head = '#set page(paper: "a4", margin: 20mm, header: [#text(size: 16pt)[수학 영역{tag}]])\n'
        source = ('#set text(font: "Pretendard", size: 11pt)\n#align(center)[#text(size: 24pt)[수학 영역]]\n#pagebreak()\n'
                  + head.format(tag="") + '22. 방정식 $2x+3=11$의 해를 구하시오.\n#pagebreak()\n'
                  + head.format(tag="(확률과 통계)") + '23. 방정식 $2x+5=11$의 해를 구하시오.\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([(p.page, p.number, p.text, p.subject) for p in upload.problems],
                         [(2, "22", "", None), (3, "23", "", "확률과 통계")])


class SectionTagTests(unittest.TestCase):
    def test_a_section_tag_in_the_header_becomes_the_subject_and_is_carried_forward(self):
        extract_upload = text_upload
        head = '#set page(paper: "a4", margin: 20mm, header: [#text(size: 16pt)[수학 영역{tag}]])\n'
        source = ('#set text(font: "Pretendard", size: 11pt)\n' + head.format(tag="")
                  + '21. 방정식 $2x+1=11$의 해를 구하시오.\n\n22. 방정식 $2x+3=11$의 해를 구하시오.\n#pagebreak()\n'
                  + head.format(tag="(확률과 통계)") + '23. 방정식 $2x+5=11$의 해를 구하시오.\n#pagebreak()\n'
                  + head.format(tag="") + '24. 방정식 $2x+7=11$의 해를 구하시오.\n#pagebreak()\n'
                  + head.format(tag="(미적분)") + '23. 방정식 $2x+9=11$의 해를 구하시오.\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([(p.number, p.subject) for p in upload.problems],
                         [("21", None), ("22", None), ("23", "확률과 통계"), ("24", "확률과 통계"), ("23", "미적분")])
        self.assertTrue(all("영역" not in p.text for p in upload.problems))

    def test_a_second_paper_in_the_same_file_starts_without_the_last_section(self):
        # The 수능 original holds the 홀수형 and 짝수형 papers back to back: the second paper's common problems must
        # not inherit the first paper's last elective.
        extract_upload = text_upload
        head = '#set page(paper: "a4", margin: 20mm, header: [#text(size: 16pt)[수학 영역{tag}]])\n'
        source = ('#set text(font: "Pretendard", size: 11pt)\n' + head.format(tag="")
                  + '1. 방정식 $2x+1=11$의 해를 구하시오.\n#pagebreak()\n'
                  + head.format(tag="(기하)") + '30. 방정식 $2x+5=11$의 해를 구하시오.\n#pagebreak()\n'
                  + head.format(tag="") + '1. 방정식 $2x+7=11$의 해를 구하시오.\n\n2. 방정식 $2x+9=11$의 해를 구하시오.\n')
        upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
        self.assertEqual([(p.number, p.subject) for p in upload.problems],
                         [("1", None), ("30", "기하"), ("1", None), ("2", None)])

    def test_a_page_read_from_its_image_keeps_the_tag_from_its_text_layer(self):
        extract_upload = text_upload
        pdf = _typst('#set page(paper: "a4", margin: 20mm, header: [#text(size: 16pt)[수학 영역(기하)]])\n'
                     '#set text(font: "Pretendard", size: 11pt)\n'
                     '27. $ lim_(x -> 2) (x^2-4)/(x-2) $ 의 값을 구하시오.\n\n28. $ (1)/(2) + (1)/(3) $ 의 값을 구하시오.\n')
        upload = extract_upload(pdf, "application/pdf", "exam.pdf")
        self.assertEqual(upload.unreadable, "math")
        self.assertEqual([(p.number, p.text, p.subject) for p in upload.problems],
                         [("27", "", "기하"), ("28", "", "기하")])

    def test_only_the_three_electives_become_a_subject(self):
        # Given: page headers that name a course, a paper form or a part, not one of the 수능 electives
        from server.uploads import section_tag
        extract_upload = text_upload
        for header in ("2학기 기말고사 (수학 I)", "수학 영역(홀수형)"):
            with self.subTest(header):
                source = (f'#set page(paper: "a4", margin: 20mm, header: [#text(size: 16pt)[{header}]])\n'
                          '#set text(font: "Pretendard", size: 11pt)\n1. 방정식 $2x+1=11$의 해를 구하시오.\n'
                          '#pagebreak()\n2. 방정식 $2x+3=11$의 해를 구하시오.\n')
                # When
                upload = extract_upload(_typst(source), "application/pdf", "exam.pdf")
                # Then: no problem is named after the header
                self.assertEqual([(p.number, p.subject) for p in upload.problems], [("1", None), ("2", None)])
        # Spacing variants of the electives still name them
        self.assertEqual(section_tag(["수학 영역( 확률과  통계 )"]), "확률과 통계")
        self.assertEqual(section_tag(["(미 적 분)"]), "미적분")
        self.assertEqual(section_tag(["(공통)", "(상)"]), None)


class HeadsWithoutTrailingTextTests(unittest.TestCase):
    def test_a_number_with_its_dot_alone_on_a_line_heads_the_next_problem(self):
        from server.uploads import regions
        problems = regions("17. 다항함수 f(x)에 대하여 f(1)의 값을 구하시오. [3점]\n6\n18.\n(k^2+2k)의\n값을 구하시오. [3점]\nk=1", 1)
        self.assertEqual([p.number for p in problems], ["17", "18"])
        self.assertTrue(problems[1].text.startswith("(k^2+2k)"))
        self.assertEqual(regions("24.\n(3x+1)e^x dx의 값은? [3점]", 13)[0].number, "24")

    def test_a_dotted_number_out_of_sequence_stays_in_its_problem(self):
        from server.uploads import regions
        problems = regions("1. 다음 계산의 결과를 쓰시오.\n3 × 4 =\n12.\n2. 이차방정식의 해를 구하시오.", 1)
        self.assertEqual([p.number for p in problems], ["1", "2"])
        self.assertIn("12.", problems[0].text)


class PageLimitTests(unittest.TestCase):
    def _blank_pdf(self, count: int) -> bytes:
        from pypdf import PdfWriter
        writer = PdfWriter()
        for _ in range(count):
            writer.add_blank_page(width=595, height=842)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()

    def test_sixty_pages_are_accepted_and_sixty_one_refused(self):
        from server.models import APIError
        extract_upload = text_upload
        upload = extract_upload(self._blank_pdf(60), "application/pdf", "exam.pdf")
        self.assertEqual((upload.page_count, len(upload.pages), len(upload.problems)), (60, 60, 60))
        self.assertEqual(upload.unreadable, "scan")
        with self.assertRaises(APIError) as caught:
            extract_upload(self._blank_pdf(61), "application/pdf", "exam.pdf")
        self.assertEqual(caught.exception.code, "page_limit")
        self.assertIn("60쪽", caught.exception.message)

    def test_the_models_accept_page_sixty(self):
        from pydantic import ValidationError

        from server.models import Problem
        from server.stage_contracts import SourceRef
        self.assertEqual(Problem(id="p", number="1", text="x", page=60).page, 60)
        self.assertEqual(SourceRef(sourceId="s", documentHash="sha256:" + "0" * 64, page=60, crop=(0, 0, 1, 1)).page, 60)
        with self.assertRaises(ValidationError):
            Problem(id="p", number="1", text="x", page=61)


if __name__ == "__main__":
    unittest.main()
