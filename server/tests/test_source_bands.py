"""A problem read from a page image shows its own band of the page: the band comes from the PDF's text layer, is
matched by problem number, is never a wrong one, and a stored band outlives a stale tab's save (2026-11-17:
"문제 원본에서는, 해당 문제만 확대해서 보이는게 맞는거같은데")."""

from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

from server.figures import FigureBox
from server.harness import GenerationInput
from server.jobs import inline_math
from server.models import Problem, Solution, User
from server.testing import RunningServer, draft, terminal
from server.tests.test_upload_text_layer import MATH_PAGE, _hwp_like_pdf, _typst
from server.uploads import (
    page_bands,
    page_content,
    page_drawings,
    source_bands,
    tight_bands,
    with_bands,
)

A4 = '#set page(paper: "a4", margin: 20mm{options})\n#set text(font: "Pretendard", size: 11pt)\n'


def text_upload(*args, **kwargs):
    """extract_upload on the text-layer route (Config.text_problems), which these tests are about: since
    2026-11-22 a text PDF's pages are read from their images unless the operator turns that route back on."""
    from server.uploads import extract_upload
    return extract_upload(*args, text_problems=True, **kwargs)


def _page(body: str, options: str = "") -> bytes:
    return _typst(A4.format(options=options) + body)


def _bands(pdf: bytes, page: int = 1) -> dict[int, tuple[float, float, float, float]]:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf)) as reader:
        return page_bands(reader.pages[page - 1])


def _problem(number: str, page: int = 1, text: str = "읽은 글", crop=None) -> Problem:
    return Problem(id=f"p{page}-{number}", number=number, text=text, page=page, confirmed=False, crop=crop)


class PageBandTests(unittest.TestCase):
    def test_two_columns_give_each_number_a_band_of_its_own_column_tightened_to_its_lines(self):
        # Given: a two-column elective page, numbered from 23 as a 수능 elective is, with a heading in the margin
        pdf = _page("23. 첫째 문항의 발문이다. 값은? [2점]\n\n① 1 ② 2 ③ 3 ④ 4 ⑤ 5\n\n#v(30mm)\n\n"
                    "24. 둘째 문항의 발문이다. 값을 구하시오. [3점]\n\n#colbreak()\n\n"
                    "25. 셋째 문항의 발문이다. 값은? [3점]\n\n① 1 ② 2 ③ 3 ④ 4 ⑤ 5\n\n#v(40mm)\n\n"
                    "26. 넷째 문항의 발문이다. 값을 구하시오. [4점]\n", options=", columns: 2, header: [수학 영역(미적분)]")
        # When
        bands = _bands(pdf)
        # Then: four bands keyed by the printed number, each inside its column, one above the other and apart
        self.assertEqual(sorted(bands), [23, 24, 25, 26])
        self.assertTrue(0.0 <= bands[23][0] and bands[23][2] <= 0.5, bands[23])
        self.assertTrue(0.5 <= bands[25][0] and bands[25][2] <= 1.0, bands[25])
        self.assertLess(bands[23][3], bands[24][1] - 0.03)  # the blank between them belongs to neither
        self.assertLess(bands[25][3], bands[26][1] - 0.03)
        # And: a one-line problem's band is its line, not the column down to the foot
        for number in (24, 26):
            self.assertLess(bands[number][3], bands[number][1] + 0.05, bands[number])
        self.assertLess(0.05, bands[23][1])  # the heading in the margin is above the band
        self.assertAlmostEqual(bands[23][1], bands[25][1], places=3)

    def test_a_fraction_in_the_first_line_is_inside_its_problems_band_not_the_one_before(self):
        # Given: problem 2's first line opens with a stacked fraction, whose numerator the text layer puts above the
        # line the number is on
        pdf = _page("1. 첫째 문항의 발문이다. 값은? [2점]\n\n① 1 ② 2 ③ 3 ④ 4 ⑤ 5\n\n#v(20mm)\n\n"
                    "2. $display((x^2+1)/(x-1))$ 의 값을 구하시오. [3점]\n")
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf)) as reader:
            page = reader.pages[0]
            number_top = next(line["top"] for line in page.extract_text_lines() if line["text"].startswith("2.")) / page.height
            bands = page_bands(page)
        # Then: band 2 starts above the number's own line (the numerator) and band 1 ends above that
        self.assertLess(bands[2][1], number_top - 0.004)
        self.assertLessEqual(bands[1][3], bands[2][1])
        self.assertGreater(bands[2][1], number_top - 0.03)  # yet not up at problem 1's choices

    def test_a_number_run_that_does_not_increase_gives_no_band(self):
        # Given: "3." at the end of a line of a one-column page followed by a lower number heading the next problem
        # cannot be a problem run (an answer line or a figure digit was taken for a head)
        pdf = _page("5. 첫째 문항의 발문이다. 값은? [2점]\n\n3. 둘째 줄이 더 낮은 번호로 시작한다.\n\n6. 셋째 문항이다.\n")
        # Then: no band at all rather than a wrong one
        self.assertEqual(_bands(pdf), {})

    def test_a_page_without_numbers_gives_no_band(self):
        self.assertEqual(_bands(_page("이 쪽에는 번호가 없다. 제목만 있다.\n")), {})

    def test_the_hwp_like_page_whose_math_is_in_private_glyphs_still_gives_bands(self):
        # Given: the page that goes to image reading (its equations are private-use glyphs) keeps its numbers
        bands = _bands(_hwp_like_pdf([MATH_PAGE]))
        self.assertEqual(sorted(bands), [1, 2])
        self.assertLess(bands[1][1], bands[1][3])
        self.assertEqual(bands[1][3], bands[2][1])


PAGE_ONE = {1: {1: (0.0, 0.1, 0.5, 0.5), 2: (0.0, 0.5, 0.5, 1.0), 3: (0.5, 0.1, 1.0, 1.0)}}


class WithBandsTests(unittest.TestCase):
    BANDS = PAGE_ONE

    def test_bands_go_by_number_not_by_order(self):
        read = [_problem("3"), _problem("1"), _problem("2")]
        self.assertEqual([p.crop for p in with_bands(read, self.BANDS)],
                         [self.BANDS[1][3], self.BANDS[1][1], self.BANDS[1][2]])

    def test_an_unmatched_duplicate_or_unnumbered_problem_gets_none(self):
        read = [_problem("1"), _problem("4"), _problem("2"), _problem("2"), _problem("가")]
        self.assertEqual([p.crop for p in with_bands(read, self.BANDS)],
                         [self.BANDS[1][1], None, None, None, None])

    def test_a_band_already_set_an_empty_problem_and_another_page_are_left_alone(self):
        kept = (0.1, 0.1, 0.2, 0.2)
        read = [_problem("1", crop=kept), _problem("2", text="  "), _problem("3", page=2)]
        self.assertEqual([p.crop for p in with_bands(read, self.BANDS)], [kept, None, None])

    def test_source_bands_reads_only_pdfs(self):
        self.assertEqual(source_bands(b"\x89PNG\r\n\x1a\n" + b"\0" * 64, "image/png", [1]), {})
        self.assertEqual(source_bands(b"%PDF-1.4 garbage", "application/pdf", [1]), {})
        self.assertEqual(sorted(source_bands(_hwp_like_pdf([MATH_PAGE]), "application/pdf", [1, 2])[1]), [1, 2])


def _lines(pdf: bytes) -> list[dict]:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf)) as reader:
        page = reader.pages[0]
        return [{"text": line["text"], "top": line["top"] / page.height, "bottom": line["bottom"] / page.height,
                 "x0": line["x0"] / page.width, "x1": line["x1"] / page.width} for line in page.extract_text_lines()]


def _drawings(pdf: bytes) -> list[tuple[float, float, float, float]]:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(pdf)) as reader:
        return page_drawings(reader.pages[0])


class TightBandTests(unittest.TestCase):
    """The band is the problem's own content, not its column down to the next number (review 2026-11-18: the
    source pane showed a short problem small above its blank solving space)."""

    def test_a_figure_drawn_as_lines_is_inside_the_band_and_the_solving_space_under_it_is_not(self):
        # Given: problem 1 with a figure drawn as a box and a diagonal line, then its choices, then 60 mm of blank
        # solving space before problem 2
        pdf = _page("1. 그림과 같은 직사각형에서 대각선의 길이는? [3점]\n\n"
                    "#align(center)[#box(width: 40mm, height: 25mm, stroke: 0.6pt)"
                    "[#place(line(start: (0mm, 0mm), end: (40mm, 25mm), stroke: 0.6pt))]]\n\n"
                    "① 1 ② 2 ③ 3 ④ 4 ⑤ 5\n\n#v(60mm)\n\n2. 둘째 문항의 발문이다. 값을 구하시오. [3점]\n")
        # When
        bands = _bands(pdf)
        figure = [box for box in _drawings(pdf) if 0.05 < box[3] - box[1] < 0.3]
        choices = next(line for line in _lines(pdf) if line["text"].startswith("①"))
        # Then: the figure and the choices are inside band 1, which ends under the choices, well above problem 2
        self.assertTrue(figure)
        for box in figure:
            self.assertLessEqual(bands[1][1], box[1])
            self.assertGreaterEqual(bands[1][3], box[3])
            self.assertTrue(bands[1][0] <= box[0] and box[2] <= bands[1][2], (bands[1], box))
        self.assertGreaterEqual(bands[1][3], choices["bottom"])
        self.assertLess(bands[1][3], choices["bottom"] + 0.02)
        self.assertLess(bands[1][3], bands[2][1] - 0.03)
        self.assertLess(bands[1][2], 0.95)  # not the column's full width either

    def test_a_bogi_box_is_inside_the_band(self):
        # Given: a <보기> box drawn as a ruled block, choices under it, then solving space and problem 2
        pdf = _page("1. 옳은 것만을 <보기>에서 있는 대로 고른 것은? [4점]\n\n"
                    "#block(width: 100%, stroke: 0.5pt, inset: 6pt)[#align(center)[#text(\"<보 기>\")]\\\nㄱ. 첫째 조건이다.\\\nㄴ. 둘째 조건이다.]\n\n"
                    "① ㄱ ② ㄴ ③ ㄱ, ㄴ ④ ㄷ ⑤ ㄱ, ㄴ, ㄷ\n\n#v(50mm)\n\n2. 둘째 문항의 발문이다. 값을 구하시오. [3점]\n")
        # When
        bands = _bands(pdf)
        box = max(_drawings(pdf), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        choices = next(line for line in _lines(pdf) if line["text"].startswith("①"))
        # Then: the box with its rules and the choices are inside band 1, nothing of the blank below
        self.assertGreater(box[3] - box[1], 0.03)
        self.assertTrue(bands[1][0] <= box[0] and box[2] <= bands[1][2] and bands[1][1] <= box[1] and box[3] <= bands[1][3],
                        (bands[1], box))
        self.assertGreaterEqual(bands[1][3], choices["bottom"])
        self.assertLess(bands[1][3], bands[2][1] - 0.03)

    def test_a_short_problem_followed_by_solving_space_ends_at_its_last_line(self):
        pdf = _page("1. 짧은 문항이다. 값을 구하시오. [3점]\n\n#v(80mm)\n\n2. 둘째 문항의 발문이다. 값을 구하시오. [3점]\n")
        bands = _bands(pdf)
        first = _lines(pdf)[0]
        self.assertLess(bands[1][3] - bands[1][1], 0.03)  # one line and its margins
        self.assertGreaterEqual(bands[1][3], first["bottom"])
        self.assertLess(bands[1][3], bands[2][1] - 0.05)

    def test_the_last_problem_of_a_column_ends_above_the_footer(self):
        # Given: a page whose foot holds the page number in a drawn box and a copyright line, and one problem whose
        # choices are the column's last line of text
        pdf = _page("1. 첫째 문항의 발문이다. 값은? [2점]\n\n① 1 ② 2 ③ 3 ④ 4 ⑤ 5\n",
                    options=", footer: [#align(center)[#box(stroke: 0.5pt, inset: 3pt)[3]] #linebreak() "
                            "#align(center)[이 문제지에 관한 저작권은 ○○에 있습니다.]]")
        # When
        bands = _bands(pdf)
        lines = _lines(pdf)
        choices = next(line for line in lines if line["text"].startswith("①"))
        foot = min(line["top"] for line in lines if line["top"] > 0.85)
        box = min(_drawings(pdf), key=lambda b: b[1])  # the box around the page number
        # Then: the band ends under the choices; the page number, its box and the copyright line are out
        self.assertGreaterEqual(bands[1][3], choices["bottom"])
        self.assertLess(bands[1][3], foot - 0.05)
        self.assertLess(bands[1][3], box[1])

    def test_the_text_path_gives_the_same_tightened_band(self):
        # Given: the same page read as text (with_regions) and by number (page_bands)
        pdf = _page("1. 첫째 문항의 발문이다. 값은? [2점]\n\n① 1 ② 2 ③ 3 ④ 4 ⑤ 5\n\n#v(60mm)\n\n"
                    "2. 둘째 문항의 발문이다. 값을 구하시오. [3점]\n")
        upload = text_upload(pdf, "application/pdf", "exam.pdf")
        bands = _bands(pdf)
        self.assertEqual([p.number for p in upload.problems], ["1", "2"])
        for problem in upload.problems:
            for mine, theirs in zip(problem.crop, bands[int(problem.number)]):
                self.assertAlmostEqual(mine, theirs, places=6)
        self.assertLess(upload.problems[0].crop[3], upload.problems[1].crop[1] - 0.03)

    def test_page_furniture_wide_rules_the_divider_and_an_empty_band_keep_out(self):
        chars = [(0.10, 0.11, 0.40, 0.13), (0.10, 0.14, 0.30, 0.16)]
        drawings = [(0.0, 0.09, 0.98, 0.09),  # a rule across the page
                    (0.498, 0.10, 0.50, 0.50),  # the column divider: thin, tall, at the column's edge
                    (0.02, 0.02, 0.96, 0.98),  # the page frame
                    (0.12, 0.20, 0.32, 0.30)]  # the problem's figure
        bands = [(0.0, 0.0, 0.5, 0.60), (0.5, 0.60, 1.0, 1.0)]
        tight = tight_bands(bands, chars, drawings)
        self.assertEqual([round(v, 4) for v in tight[0]], [0.085, 0.104, 0.415, 0.306])
        self.assertEqual(tight[1], bands[1])  # nothing in it: the band keeps its box
        # And: a page-number box around a furniture line is left out of the drawings
        boxes = [[(0.10, 0.11, 0.40, 0.13)], [(0.49, 0.95, 0.51, 0.96)]]
        kept_chars, kept_drawings = page_content(boxes, [(0.0, 1.0, 2)], [False, True],
                                                 [(0.48, 0.945, 0.52, 0.965), (0.12, 0.20, 0.32, 0.30)])
        self.assertEqual(kept_chars, boxes[0])
        self.assertEqual(kept_drawings, [(0.12, 0.20, 0.32, 0.30)])


class FigureTerritoryTests(unittest.TestCase):
    """The band shown to the teacher is a display aid: a figure found on a text PDF's page goes to the problem whose
    territory (its column down to the next number, as before 2026-11-19) holds it, and problems read from a page
    image, which carry a band too, are not given figures by the figure job (the reader attached theirs)."""

    def test_a_figure_in_the_solving_space_under_a_short_problem_still_goes_to_that_problem(self):
        from server.jobs import _inside
        from server.tests.test_text_pdf_figures import _find_figures, text_pdf
        # Given: a text PDF whose problem 2 is one line followed by 60 mm of blank solving space
        running = RunningServer(text_problems=True)  # the figure job works on problems made from text
        self.addCleanup(running.close)
        browser = running.browser
        ws = browser.worksheet()
        ws = browser.request("POST", f"/api/worksheets/{ws['id']}/source", raw=text_pdf(),
                             headers={"Content-Type": "application/pdf", "X-File-Name": "sheet.pdf"}).data
        band = next(p["crop"] for p in ws["problems"] if p["number"] == "2")
        # And: a detected box in that blank, off to the right: outside problem 2's tight band, inside its territory
        box = FigureBox(label="image", score=0.9, crop=(0.5, band[3] + 0.05, 0.9, band[3] + 0.15))
        self.assertFalse(_inside(band, box.crop))
        # When
        after, events = _find_figures(browser, ws, [box])
        # Then: problem 2 has the figure, as it did before the band was tightened
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual({p["number"]: len(p["assets"]) for p in after["problems"]}, {"1": 0, "2": 1, "3": 0})
        self.assertIn("그림이 있는 문항 1개", events[-1]["message"])

    def _read_worksheet(self) -> tuple[RunningServer, dict]:
        """A worksheet whose one page, its math in private glyphs, was read from its image: its problems have text
        and a band, and no figure."""
        reader = ReadingPage([{"number": "1", "text": "첫째 글", "choices": []}, {"number": "2", "text": "둘째 글", "choices": []}])
        running = RunningServer(reader, prepare=False)
        self.addCleanup(running.close)
        browser = running.browser
        with patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages]):
            saved = _read(browser, _upload(browser, _hwp_like_pdf([MATH_PAGE])))
        self.assertTrue(all(p["crop"] and p["text"] and not p["assets"] for p in saved["problems"]), saved["problems"])
        return running, saved

    def test_problems_read_from_a_page_image_are_not_given_figures_by_the_figure_job(self):
        from unittest.mock import Mock
        running, saved = self._read_worksheet()
        browser = running.browser
        # When: the figure job is asked for, with a detector that would box the whole page
        detect = Mock(side_effect=lambda pages, **kwargs: [[FigureBox(label="image", score=0.9, crop=(0.1, 0.1, 0.9, 0.9))]
                                                           for _ in pages])
        with patch("server.figures.detect_figures", detect):
            reply = browser.request("POST", f"/api/worksheets/{saved['id']}/figures", {"revision": saved["revision"]})
            self.assertEqual(reply.status, 202, reply.data)
            stream = browser.events(reply.data["jobId"])
            try:
                events = terminal(stream)
            finally:
                stream.close()
        # Then: the read page is left out (the detector never sees it) and no problem gets a figure
        self.assertEqual(events[-1]["state"], "completed", events[-1])
        self.assertEqual(detect.call_count, 0)
        after = browser.request("GET", f"/api/worksheets/{saved['id']}").data
        self.assertEqual([len(p["assets"]) for p in after["problems"]], [0, 0])
        self.assertEqual([p["needsFigure"] for p in after["problems"]], [False, False])

    def test_a_file_every_page_of_which_is_read_has_nothing_to_detect(self):
        running, saved = self._read_worksheet()
        for unreadable in ("office", "codes"):
            with running.app.db.transaction() as db:
                document = json.loads(db.execute("SELECT document FROM worksheets WHERE id=?", (saved["id"],)).fetchone()["document"])
                document["source"]["unreadable"] = unreadable
                db.execute("UPDATE worksheets SET document=? WHERE id=?", (json.dumps(document), saved["id"]))
            current = running.browser.request("GET", f"/api/worksheets/{saved['id']}").data
            reply = running.browser.request("POST", f"/api/worksheets/{saved['id']}/figures", {"revision": current["revision"]})
            self.assertEqual((reply.status, reply.data["error"]["code"]), (422, "nothing_to_detect"), unreadable)


class InlineMathTests(unittest.TestCase):
    def test_display_delimiters_become_inline_ones_and_nothing_else_moves(self):
        self.assertEqual(inline_math("합은 $$x+1$$ 이다."), "합은 $x+1$ 이다.")
        self.assertEqual(inline_math("조건\n$$ \\frac{1}{2} $$\n에서"), "조건\n$\\frac{1}{2}$\n에서")
        self.assertEqual(inline_math("$a$ 와 $$b$$ 와 $$c$$"), "$a$ 와 $b$ 와 $c$")
        self.assertEqual(inline_math("돈 $5 와 $$x$$"), "돈 $5 와 $x$")
        # Two inline formulas written flush hold a $$ that is no block: nothing between them becomes math.
        self.assertEqual(inline_math("$a$$b$ 이고 $c$$d$ 이다"), "$a$$b$ 이고 $c$$d$ 이다")
        # A block holding a $ is left as written, and its closing marks open nothing: the prose after it stays prose.
        self.assertEqual(inline_math("값 $$a\\$b$$ 와 $$c$$ 이다"), "값 $$a\\$b$$ 와 $c$ 이다")
        # A block over several lines becomes one inline formula on its line.
        self.assertEqual(inline_math("조건\n$$a\n+b$$\n에서"), "조건\n$a +b$\n에서")


class StackWindowTests(unittest.TestCase):
    def test_a_short_fragment_above_the_number_is_lifted_but_the_last_line_of_the_problem_above_is_not(self):
        from server.uploads import BAND_PAD, _bands
        # Given: one column; problem 1's last body line sits close above problem 2's number, and a stacked numerator
        # of problem 2's first line sits just above that number
        lines: list[tuple[str, float | None]] = [
            ("1. 첫째 문항의 본문 줄이 이렇게 길게 이어진다", 0.100), ("첫째 문항의 마지막 줄도 이렇게 길게 쓰여 있다", 0.190),
            ("1", 0.196), ("2. 둘째 문항의 본문 줄이 이렇게 길게 이어진다", 0.200), ("둘째 문항의 다음 줄도 길게 쓰여 있다", 0.220)]
        spans = [(0.0, 1.0, len(lines))]
        # When
        first, second = _bands([(0.100, 0), (0.200, 0)], spans, lines)
        # Then: the band of 2 starts above the numerator and below the last line of 1, which stays in the band of 1
        self.assertAlmostEqual(second[1], 0.196 - BAND_PAD)
        self.assertGreater(second[1], 0.190)
        self.assertEqual(first[3], second[1])


class ReadingPage:
    """A reader whose pages come back in a given order with given numbers, so the band match is by number."""

    def __init__(self, canned: list[dict]):
        self.canned = canned

    def transcribe(self, user: User, image_png: bytes, key: str, figure_labels: list[str] | None = None) -> list[dict]:
        return self.canned

    def generate(self, user: User, request: GenerationInput) -> Solution:
        return draft()


def _upload(browser, pdf: bytes) -> dict:
    return browser.request("POST", f"/api/worksheets/{browser.worksheet()['id']}/source", raw=pdf,
                           headers={"Content-Type": "application/pdf", "X-File-Name": "exam.pdf"}).data


def _read(browser, worksheet: dict) -> dict:
    job = browser.request("POST", f"/api/worksheets/{worksheet['id']}/transcribe", {"revision": worksheet["revision"]})
    assert job.status == 202, job.data
    stream = browser.events(job.data["jobId"])
    try:
        events = terminal(stream)
    finally:
        stream.close()
    assert events[-1]["state"] == "completed", events[-1]
    return browser.request("GET", f"/api/worksheets/{worksheet['id']}").data


class TranscribeBandTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_read_problems_take_the_band_of_their_number_and_display_math_is_stored_inline(self):
        # Given: an HWP-like page (numbers 1 and 2 in the layer, math in private glyphs) and a reader that answers
        # out of order, with a third problem the layer does not show and $$ around one formula
        reader = ReadingPage([
            {"number": "2", "text": "둘째로 읽힌 글 $$x^2$$ 이다.", "choices": []},
            {"number": "1", "text": "첫째로 읽힌 글", "choices": ["$$1$$", "2"]},
            {"number": "3", "text": "층에 없는 번호", "choices": []},
        ])
        running = RunningServer(reader, prepare=False)
        self.addCleanup(running.close)
        browser = running.browser
        pdf = _hwp_like_pdf([MATH_PAGE])
        worksheet = _upload(browser, pdf)
        # Then: before the read, the placeholders have no band (the screen's unreadPages keys on that)
        self.assertEqual([(p["number"], p["text"], p["crop"]) for p in worksheet["problems"]], [("1", "", None), ("2", "", None)])
        # When
        saved = _read(browser, worksheet)
        # Then: each read problem has the band of its number (not of its position), the unmatched one none
        expected = _bands(pdf)
        by_number = {p["number"]: p for p in saved["problems"]}
        self.assertEqual(sorted(by_number), ["1", "2", "3"])
        self.assertEqual(by_number["1"]["crop"], list(expected[1]))
        self.assertEqual(by_number["2"]["crop"], list(expected[2]))
        self.assertIsNone(by_number["3"]["crop"])
        self.assertEqual(by_number["2"]["text"], "둘째로 읽힌 글 $x^2$ 이다.")
        self.assertEqual(by_number["1"]["text"], "첫째로 읽힌 글\n① $1$  ② 2")

    def test_a_scan_has_no_layer_and_so_no_band(self):
        from PIL import Image
        reader = ReadingPage([{"number": "1", "text": "읽은 글", "choices": []}])
        running = RunningServer(reader, prepare=False)
        self.addCleanup(running.close)
        browser = running.browser
        buffer = io.BytesIO()
        Image.new("RGB", (200, 200), color=(255, 255, 255)).save(buffer, format="PNG")
        worksheet = browser.request("POST", f"/api/worksheets/{browser.worksheet()['id']}/source", raw=buffer.getvalue(),
                                    headers={"Content-Type": "image/png", "X-File-Name": "scan.png"}).data
        saved = _read(browser, worksheet)
        self.assertEqual([(p["text"], p["crop"]) for p in saved["problems"]], [("읽은 글", None)])


class StoredBandTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("server.figures.detect_figures", side_effect=lambda pages, **kwargs: [[] for _ in pages])
        patcher.start()
        self.addCleanup(patcher.stop)

    def _worksheet_read_before_bands(self) -> tuple[RunningServer, str, bytes]:
        """A worksheet whose page was read before bands existed: the stored problems have none, one is approved."""
        reader = ReadingPage([{"number": "1", "text": "첫째 글", "choices": []}, {"number": "2", "text": "둘째 글", "choices": []}])
        running = RunningServer(reader, prepare=False)
        self.addCleanup(running.close)
        browser = running.browser
        pdf = _hwp_like_pdf([MATH_PAGE])
        saved = _read(browser, _upload(browser, pdf))
        with running.app.db.transaction() as db:
            document = json.loads(db.execute("SELECT document FROM worksheets WHERE id=?", (saved["id"],)).fetchone()["document"])
            for problem in document["problems"]:
                problem["crop"] = None
                problem["confirmed"] = True
            document["problems"][0]["solution"] = draft().model_copy(update={"status": "approved"}).model_dump(mode="json")
            document["problems"][1]["solution"] = draft().model_dump(mode="json")
            db.execute("UPDATE worksheets SET document=? WHERE id=?", (json.dumps(document), saved["id"]))
        return running, saved["id"], pdf

    @staticmethod
    def _store_bands(running: RunningServer, identifier: str, pdf: bytes) -> None:
        """Today's bands written onto the stored problems that have text, the revision kept: what the hosted
        build's operator backfill did to a worksheet while a tab had it open."""
        expected = _bands(pdf)
        with running.app.db.transaction() as db:
            document = json.loads(db.execute("SELECT document FROM worksheets WHERE id=?", (identifier,)).fetchone()["document"])
            for problem in document["problems"]:
                if problem["text"]:
                    problem["crop"] = list(expected[int(problem["number"])])
            db.execute("UPDATE worksheets SET document=? WHERE id=?", (json.dumps(document), identifier))

    def test_a_tab_opened_before_the_backfill_keeps_the_bands_when_it_saves(self):
        # Given: a tab loaded the worksheet before its bands were filled (the backfill keeps the revision)
        running, identifier, pdf = self._worksheet_read_before_bands()
        stale = running.browser.request("GET", f"/api/worksheets/{identifier}").data
        self.assertEqual([p["crop"] for p in stale["problems"]], [None, None])
        self._store_bands(running, identifier, pdf)
        # When: that tab saves a new title with the problems as it loaded them (audience untouched)
        body = {key: stale[key] for key in ("revision", "title", "frame", "problems")}
        body["title"] = "고친 제목"
        saved = running.browser.request("PATCH", f"/api/worksheets/{identifier}", body)
        # Then: the save lands and the bands stay; the approved draft stays approved
        self.assertEqual(saved.status, 200)
        expected = _bands(pdf)
        self.assertEqual([p["crop"] for p in saved.data["problems"]], [list(expected[1]), list(expected[2])])
        self.assertEqual(saved.data["problems"][0]["solution"]["status"], "approved")

    STALE = ([0.0, 0.0, 1.0, 0.5], [0.0, 0.5, 1.0, 1.0])

    def _worksheet_with_stale_bands(self) -> tuple[RunningServer, str, bytes]:
        """The worksheet above with the bands a deploy before the band rule changed stored (each problem's whole
        column down to the next number), plus a placeholder still waiting to be read (no text, no band)."""
        running, identifier, pdf = self._worksheet_read_before_bands()
        with running.app.db.transaction() as db:
            document = json.loads(db.execute("SELECT document FROM worksheets WHERE id=?", (identifier,)).fetchone()["document"])
            for problem, band in zip(document["problems"], self.STALE):
                problem["crop"] = band
            document["problems"].append({**document["problems"][1], "id": "p-waiting", "number": "3", "text": "",
                                         "crop": None, "solution": None, "confirmed": False})
            db.execute("UPDATE worksheets SET document=? WHERE id=?", (json.dumps(document), identifier))
        return running, identifier, pdf

    def test_a_tab_opened_before_a_refresh_saves_the_old_bands_and_the_new_ones_stay(self):
        # Given: a tab loaded the worksheet with the stale bands, then the operator refreshed them
        running, identifier, pdf = self._worksheet_with_stale_bands()
        stale_tab = running.browser.request("GET", f"/api/worksheets/{identifier}").data
        self.assertEqual([p["crop"] for p in stale_tab["problems"]], [*self.STALE, None])
        self._store_bands(running, identifier, pdf)
        # When: that tab saves a new title with the problems as it loaded them, old bands included
        body = {key: stale_tab[key] for key in ("revision", "title", "frame", "problems")}
        body["title"] = "고친 제목"
        saved = running.browser.request("PATCH", f"/api/worksheets/{identifier}", body)
        # Then: the save lands with its title, and the refreshed bands stay; the approved draft stays approved
        self.assertEqual(saved.status, 200)
        expected = _bands(pdf)
        self.assertEqual([p["crop"] for p in saved.data["problems"]], [list(expected[1]), list(expected[2]), None])
        self.assertEqual(saved.data["title"], "고친 제목")
        self.assertEqual(saved.data["problems"][0]["solution"]["status"], "approved")

    def test_a_stored_band_survives_a_save_that_sends_another_and_a_missing_one_takes_what_is_sent(self):
        running, identifier, _ = self._worksheet_with_stale_bands()
        tab = running.browser.request("GET", f"/api/worksheets/{identifier}").data
        tab["problems"][0]["crop"] = [0.1, 0.1, 0.2, 0.2]  # a band the server did not set
        tab["problems"][2]["crop"] = [0.3, 0.3, 0.4, 0.4]  # for the placeholder, which has none
        saved = running.browser.request("PATCH", f"/api/worksheets/{identifier}",
                                        {key: tab[key] for key in ("revision", "title", "frame", "problems")})
        self.assertEqual(saved.status, 200)
        self.assertEqual([p["crop"] for p in saved.data["problems"]], [self.STALE[0], self.STALE[1], [0.3, 0.3, 0.4, 0.4]])


if __name__ == "__main__":
    unittest.main()
