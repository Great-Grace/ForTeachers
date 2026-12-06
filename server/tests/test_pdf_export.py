"""Typst PDF export: real compilation, editions, answer table page and formula fallbacks."""

import io
import re
import unittest

import pypdfium2 as pdfium

from server.export_document import (
    DISPLAY_LIMIT,
    RELATION,
    AnswerTable,
    Choices,
    Para,
    Run,
    display_lines,
    formula,
    formula_width,
    plain_formula,
    question_parts,
    rich,
    unboxed,
    worksheet_items,
)
from server.models import APIError
from server.pdf_export import PARTICLE_GAP, TEMPLATE, build_pdf, math_markup, runs_markup, typst_source
from server.tests.test_docx_export import draft_only_text, golden_worksheet, partial_worksheet, squashed


def pdf_text(data: bytes) -> list[str]:
    pdf = pdfium.PdfDocument(io.BytesIO(data))
    return [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]


class PdfExportTests(unittest.TestCase):
    def test_compiles_with_two_columns_and_quick_answers_closing_the_body(self):
        # Given
        worksheet = golden_worksheet("mistakes", 3)
        # When
        data = build_pdf(worksheet, "teacher")
        source = typst_source(worksheet_items(worksheet, "teacher"))
        # Then: the quick answer table ends the two-column body instead of opening a page of its own
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertIn("#set columns(gutter: 9mm)", source)
        self.assertLess(source.index("<body-start>"), source.index("#quick-answers("))
        self.assertLess(source.index("#quick-answers("), source.index("#metadata(none) <body-end>"))
        self.assertNotIn("columns: 1", source)
        pages = pdf_text(data)
        self.assertIn("빠른 정답", pages[-1])
        self.assertGreater(len(pages[-1].replace("빠른 정답", "").strip()), 200)

    def test_verification_is_stated_once_in_the_teacher_header(self):
        # Given: every golden solution is verified or cross-checked
        worksheet = golden_worksheet("mistakes", 3)
        # When
        teacher, student = (pdf_text(build_pdf(worksheet, e)) for e in ("teacher", "student"))
        # Then
        self.assertIn("답과 단계 수식 자동 검산", teacher[0])
        self.assertNotIn("교사용 · 검산", "".join(teacher))
        self.assertNotIn("자동 검산", "".join(student))

    def test_bundled_fonts_are_embedded(self):
        # Given / When
        data = build_pdf(golden_worksheet("standard", 2), "student")
        # Then: body gothic and math font come from server/fonts, not from whatever the host has
        self.assertIn(b"Pretendard-Regular", data)
        self.assertIn(b"STIXTwoMath", data)

    def test_teacher_text_cannot_inject_markup(self):
        # Given: a title with Typst markup characters
        worksheet = golden_worksheet("standard", 1).model_copy(update={"title": '#set page(width: 1cm) "x" \\ $y$'})
        # When
        pages = pdf_text(build_pdf(worksheet, "student"))
        # Then
        self.assertIn('#set page(width: 1cm) "x"', pages[0])

    def test_student_edition_leaves_out_teacher_notes(self):
        # Given
        worksheet = golden_worksheet("mistakes", 2)
        # When
        teacher, student = ("".join(pdf_text(build_pdf(worksheet, e))) for e in ("teacher", "student"))
        # Then
        self.assertIn("교사용 · 지도 포인트", teacher)
        self.assertNotIn("교사용", student.replace("학생용", ""))

    def test_no_raw_latex_reaches_the_page(self):
        # Given: the golden set includes answers such as x \in \mathbb{R} that no converter accepts
        source = typst_source(worksheet_items(golden_worksheet("mistakes", 10), "teacher"))
        # When / Then
        for command in (r"\mathbb", r"\in ", r"\frac", r"\left"):
            self.assertNotIn(command, source)

    def test_math_in_step_headings_is_typeset_and_titles_are_not_printed(self):
        # Given: a narrated heading and title carrying inline math, as models write them
        worksheet = golden_worksheet("standard", 1)
        problem = worksheet.problems[0]
        document = [b.model_copy(update={"heading": "거리의 제곱이 $13$이므로 양의 거리로 정한다"}) if b.kind == "step" else b
                    for b in problem.solution.document]
        solution = problem.solution.model_copy(update={"title": "$x^{2}$의 그래프", "document": document})
        worksheet = worksheet.model_copy(update={"problems": [problem.model_copy(update={"solution": solution})]})
        # When
        items = worksheet_items(worksheet, "teacher")
        paras = [item for item in items if getattr(item, "style", "") == "step"]
        head = next(item for item in items if getattr(item, "style", "") == "problem")
        # Then: no $ survives as text, the formulas are runs of their own, and the head has number and points only
        self.assertFalse(any("$" in run.text for para in paras for run in para.runs if not run.formula))
        self.assertTrue(all(any(run.formula for run in para.runs) for para in paras))
        self.assertNotIn("그래프", "".join(run.text for run in head.runs))

    def test_unsolved_problems_start_on_the_first_page(self):
        # Given: a preview of many problems without solutions (questions only)
        worksheet = golden_worksheet("standard", 1)
        bare = [worksheet.problems[0].model_copy(update={"id": f"p{i}", "number": str(i + 1), "solution": None})
                for i in range(12)]
        # When
        pages = pdf_text(build_pdf(worksheet.model_copy(update={"problems": bare}), "teacher", preview=True))
        # Then: questions are not chained by stickiness into a block pushed past page one
        self.assertIn("해설 없음", pages[0])

    def test_worksheet_without_an_approved_problem_is_refused(self):
        worksheet = golden_worksheet(count=1)
        draft = worksheet.problems[0].model_copy(update={
            "solution": worksheet.problems[0].solution.model_copy(update={"status": "draft"})})
        with self.assertRaises(APIError) as caught:
            build_pdf(worksheet.model_copy(update={"problems": [draft]}), "teacher")
        self.assertEqual(caught.exception.code, "not_exportable")
        self.assertIn("승인한 문항이 없어요", caught.exception.message)

    def test_partial_export_prints_approved_problems_and_marks_the_rest(self):
        # Given: one approved problem, one draft, one without an explanation (QA 2026-11-08: one failed problem
        # must not block the whole file)
        worksheet = partial_worksheet()
        # When
        items = worksheet_items(worksheet, "teacher")
        text = "".join(pdf_text(build_pdf(worksheet, "teacher")))
        # Then: the file is not a preview; problems 2 and 3 carry the 해설 없음 chip and print no explanation
        self.assertNotIn("승인 전 미리보기", text)
        heads = [[r.text for r in item.runs] for item in items if isinstance(item, Para) and item.style == "problem"]
        self.assertEqual([head[0] for head in heads], ["1", "2", "3"])
        self.assertEqual([("해설 없음" in head) for head in heads], [False, True, True])
        self.assertEqual(sum(1 for item in items if isinstance(item, Para) and item.style == "answer"), 1)
        self.assertNotIn(draft_only_text(worksheet), squashed(text))
        # and the quick answer table lists the approved problem alone
        table = next(item for item in items if isinstance(item, AnswerTable))
        self.assertEqual([number for row in table.rows for number, _ in row], ["1"])
        self.assertEqual(text.count("해설 없음"), 2)

    def test_partial_export_header_claims_the_check_for_printed_explanations_only(self):
        # Given: the approved problem passed the automatic check; the unprinted ones have nothing to claim
        worksheet = partial_worksheet()
        # When
        teacher = pdf_text(build_pdf(worksheet, "teacher"))
        # Then
        self.assertIn("답과 단계 수식 자동 검산", teacher[0])

    def test_preview_of_a_partly_approved_worksheet_shows_the_draft_with_the_marker(self):
        # Given: the same mix, previewed from the editor
        worksheet = partial_worksheet()
        # When
        text = "".join(pdf_text(build_pdf(worksheet, "teacher", preview=True)))
        # Then: the draft is readable in the preview and the sheet says it is not the approved file
        self.assertIn("승인 전 미리보기", text)
        self.assertIn(draft_only_text(worksheet), squashed(text))
        self.assertEqual(text.count("해설 없음"), 1)

    def test_tall_teacher_note_stays_in_its_problems_column(self):
        # Given: a 지도 포인트 box too tall for what is left of the column under problem 1 (QA 2026-11-08: the box
        # jumped to the top of the right column, away from its problem)
        worksheet = golden_worksheet("mistakes", 6)
        note = " ".join(["학생이 제곱항만 보고 부등식의 성립 여부를 판단하지 않도록 남은 상수항의 역할을 짚어 주세요."] * 7)
        problems = []
        for problem in worksheet.problems:
            document = [b.model_copy(update={"body": note}) if b.kind == "teacher_note" and b.heading else b
                        for b in problem.solution.document]
            problems.append(problem.model_copy(update={"solution": problem.solution.model_copy(update={"document": document})}))
        # When
        pdf = pdfium.PdfDocument(io.BytesIO(build_pdf(worksheet.model_copy(update={"problems": problems}), "teacher")))
        page = pdf[0].get_textpage()
        chip = page.search("지도 포인트").get_next()
        check = page.search("0 ≤ 0").get_next()  # problem 1's 확인 line, just above its answer
        # Then: the first box opens under problem 1's answer in the left column (x < 105 mm = 297.6 pt) and
        # continues from there, instead of starting the right column
        self.assertIsNotNone(chip)
        self.assertIsNotNone(check)
        left, _, _, chip_top = page.get_charbox(chip[0])
        _, check_bottom, _, _ = page.get_charbox(check[0])
        self.assertLess(left, 297)
        self.assertLess(chip_top, check_bottom)

    def test_preview_builds_unapproved_draft_worksheet(self):
        # Given: a draft worksheet with status "draft"
        worksheet = golden_worksheet(count=1)
        draft = worksheet.problems[0].model_copy(
            update={"solution": worksheet.problems[0].solution.model_copy(update={"status": "draft"})}
        )
        preview_ws = worksheet.model_copy(update={"problems": [draft]})
        # When
        pages = pdf_text(build_pdf(preview_ws, "teacher", preview=True))
        # Then
        self.assertIn("승인 전 미리보기", pages[0])
        self.assertNotIn("자동 검산", "".join(pages))

    def test_preview_problem_without_solution(self):
        # Given: golden worksheet with 2 problems, where the second problem has no solution
        worksheet = golden_worksheet(count=2)
        p1 = worksheet.problems[0]
        p2 = worksheet.problems[1].model_copy(update={"solution": None})
        preview_ws = worksheet.model_copy(update={"problems": [p1, p2]})
        # When
        pages = pdf_text(build_pdf(preview_ws, "teacher", preview=True))
        full_text = "".join(pages)
        # Then: problem without solution shows notice and question, while quick answer table excludes it
        self.assertIn("해설 없음", full_text)
        self.assertIn("1 > 0의 해를 구하시오", full_text)  # formula glyphs differ from the stored LaTeX text
        self.assertIn("빠른 정답", pages[-1])
        items = worksheet_items(preview_ws, "teacher", preview=True)
        tables = [item for item in items if isinstance(item, AnswerTable)]
        self.assertEqual(len(tables), 1)
        self.assertEqual([num for row in tables[0].rows for num, _ in row], [p1.number])


QUESTION = ("다음 조건을 만족시키는 함수의 개수는? [3점]\n(가) $f(1)=2$\n(나) $f(2)=3$\n$x^2+1=0$\n"
            "① $1$  ② $2$  ③ $3$  ④ $4$  ⑤ $5$")


class ParticleGapTests(unittest.TestCase):
    def test_a_particle_keeps_a_hair_space_only_after_math_ending_in_a_digit(self):
        # "$8$이다" can read as "80이다"; "$\\overline{CH}$가" cannot, and a space there reads as a word space
        self.assertIn(PARTICLE_GAP, runs_markup(rich("따라서 $x=8$이다.")))
        self.assertNotIn(PARTICLE_GAP, runs_markup(rich("$\\overline{CH}$가 $\\overline{AB}$에 수직이다.")))
        self.assertNotIn(PARTICLE_GAP, runs_markup(rich("$\\frac{2}{3}$이다.")))


class ClosingFormulaTests(unittest.TestCase):
    """The last formula of a solution keeps the sentence before it: the formula and its answer alone opened the next
    column (2026-06 수능 QA, problem 2)."""

    def source(self, lead_in: str) -> str:
        items = [Para("problem", [Run("2"), Run("2점")]), Para("step", [Run("극한값을 구한다.")]),
                 Para("body", [Run(lead_in)]), Para("display", [Run("1", math="1")]),
                 Para("answer", [Run("답"), Run("1")])]
        return typst_source(items)

    def test_a_short_lead_in_moves_with_the_formula_and_answer(self):
        self.assertIn("#block(sticky: true)[#\"약분하고 남은 식에 대입한다.\"]", self.source("약분하고 남은 식에 대입한다."))
        self.assertIn("#display-math(sticky: true)", self.source("약분하고 남은 식에 대입한다."))

    def test_a_long_paragraph_stays_where_it_is(self):
        self.assertNotIn("#block(sticky: true)[", self.source("가" * 500))


class QuestionLayoutTests(unittest.TestCase):
    def test_question_splits_into_points_conditions_lone_formula_and_choices(self):
        # When
        points, items = question_parts(QUESTION)
        # Then
        self.assertEqual(points, "3점")
        self.assertEqual([getattr(item, "style", "choices") for item in items],
                         ["question", "condition", "condition", "question_display", "choices"])
        self.assertNotIn("[3점]", "".join(run.text for item in items if isinstance(item, Para) for run in item.runs))
        self.assertEqual(len(items[-1].options), 5)

    def test_boxed_choice_letters_on_one_line_become_lines(self):
        # Given: a <보기> written on one line, as recognition often returns it
        _, items = question_parts("옳은 것은?\n<보기> ㄱ. $a>0$ ㄴ. $b<0$ ㄷ. $c=0$\n① ㄱ  ② ㄴ  ③ ㄱ, ㄴ  ④ ㄱ, ㄷ  ⑤ ㄱ, ㄴ, ㄷ")
        # Then
        self.assertEqual([item.runs[0].text.strip() for item in items if isinstance(item, Para) and item.style == "condition"],
                         ["<보기>", "ㄱ.", "ㄴ.", "ㄷ."])
        self.assertIsInstance(items[-1], Choices)

    def test_pdf_prints_points_conditions_and_choices_and_no_brand(self):
        # Given
        worksheet = golden_worksheet("standard", 1)
        worksheet = worksheet.model_copy(update={"problems": [worksheet.problems[0].model_copy(update={"text": QUESTION})]})
        # When
        text = "".join(pdf_text(build_pdf(worksheet, "teacher")))
        # Then
        self.assertNotIn("ForTeachers", text)
        self.assertIn("3점", text)
        self.assertNotIn("[3점]", text)
        self.assertIn("(가)", text)


def with_step_latex(latex: str):
    """A one-problem golden worksheet whose first step prints the given display formula."""
    worksheet = golden_worksheet("standard", 1)
    problem = worksheet.problems[0]
    first = next(b for b in problem.solution.document if b.kind == "step")
    document = [b.model_copy(update={"latex": latex}) if b is first else b for b in problem.solution.document]
    solution = problem.solution.model_copy(update={"document": document})
    return worksheet.model_copy(update={"problems": [problem.model_copy(update={"solution": solution})]})


class DisplayFormulaTests(unittest.TestCase):
    """What the student PDF of QA 2027-09 v5 showed (기하 30): vectors printed as the colour's source text, and a chain
    of six equations scaled down to 4-point type to fit the column."""

    # Names Pandoc's Typst writer and server/typst_math.py call in math; a template variable of the same name
    # captures the call, and the page prints the variable instead of the formula.
    CONVERTER_CALLS = frozenset({"accent", "arrow", "hat", "tilde", "overline", "underline", "vec", "dot", "frac", "sqrt",
                                 "root", "cases", "mat", "lr", "abs", "norm", "bold", "upright", "italic", "sans", "cal",
                                 "frak", "mono", "bb", "op", "limits", "scripts", "binom", "cancel", "attach", "floor",
                                 "ceil", "stretch", "display", "inline", "script", "sscript"})

    def test_template_names_do_not_shadow_the_math_functions_the_converters_call(self):
        names = set(re.findall(r"^#let ([A-Za-z][\w-]*)", TEMPLATE.read_text(encoding="utf-8"), flags=re.MULTILINE))
        self.assertEqual(names & self.CONVERTER_CALLS, set())

    def test_vectors_are_typeset_as_arrows_not_as_the_colour_source(self):
        # Given: a step whose formula is a dot product of vectors, as geometry explanations write them
        worksheet = with_step_latex(r"\overrightarrow{AB} \cdot \overrightarrow{CD} = \vec{a} \cdot \vec{b}")
        # When
        text = "".join(pdf_text(build_pdf(worksheet, "teacher")))
        # Then: no Typst value is printed in place of the vector
        self.assertNotIn("rgb(", text)
        self.assertNotIn("accent", text)

    def test_a_chain_of_equations_too_wide_for_the_column_breaks_between_equations(self):
        chain = (r"u(u-3)+v(v-11)=0,(u-20)(u-13)+v(v-11)=0, 26u=260, u=10, "
                 r"v^{2}-11v+30=(v-5)(v-6)=0, v=5 \text{ 또는 } v=6")
        lines = display_lines(chain)
        # Then: several lines, cut only at commas between equations, nothing lost and no line wider than the column
        self.assertGreater(len(lines), 1)
        self.assertEqual(",".join(lines).replace(" ", ""), chain.replace(" ", ""))
        self.assertTrue(all(RELATION.search(line) and formula_width(line) <= DISPLAY_LIMIT for line in lines))

    def test_what_fits_the_column_and_what_is_not_a_chain_stays_one_line(self):
        for latex in (r"\tan a = -k, p(a) = a + \pi",  # short
                      "x = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25",  # a list
                      r"\left\{(x, y) : x^{2} + y^{2} \le 1, x \ge 0, y \ge 0, x + y \le 1, 2x + y \le 2, x + 3y \le 3\right\}"):
            with self.subTest(latex=latex):
                self.assertEqual(display_lines(latex), [latex])

    def test_commas_inside_groups_and_thin_spaces_are_not_cuts(self):
        chain = (r"f(x, y) = \left(x, \frac{1}{2}\right), g = \{1, 2\}, h = \int_{0}^{1} x \, dx = \frac{1}{2}, "
                 r"k = 3, m = 4, n = 5, q = 6, r = 7, s = 8, t = 9, w = 10")
        lines = display_lines(chain)
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(line.count("(") == line.count(")") and line.count("{") == line.count("}") for line in lines))
        self.assertIn(r"\int_{0}^{1} x \, dx = \frac{1}{2}", "".join(lines))

    def test_a_formula_with_an_environment_or_its_own_line_breaks_is_left_whole(self):
        # The rows of cases hold commas and relations outside every brace: a cut there leaves two broken formulas.
        piecewise = (r"f(x) = \begin{cases} x^2 + 3x + 1 + 2x^3 + 4x^4, & x \ge 0 \\ -x^2 + 2x + 1 - 5x^3, & x < 0 "
                     r"\end{cases}, g(x) = 2x + 5, h(x) = 3x + 7, k(x) = 4x + 9, m(x) = 5x + 11")
        self.assertEqual(display_lines(piecewise), [piecewise])
        rows = r"a_1 = 3, a_2 = a_1 + 2 = 5, \\ a_3 = a_2 + 2 = 7, a_4 = a_3 + 2 = 9, a_5 = a_4 + 2 = 11, a_6 = 13"
        self.assertEqual(display_lines(rows), [rows])

    def test_continued_lines_are_one_left_aligned_equation_in_the_pdf(self):
        # Given: the step's chain as problem_items lays it out
        items = [Para("problem", [Run("1"), Run("4점")]), Para("step", [Run("교점을 구한다.")]),
                 Para("display", [formula("u = 10")]), Para("display", [formula("v = 5")], continued=True),
                 Para("answer", [Run("답"), Run("15")])]
        # When
        source = typst_source(items)
        # Then: one display block with a line break, not two blocks with display spacing between them
        self.assertEqual(source.count("#display-math"), 1)
        self.assertRegex(source, r"\$ u ?= ?10 \\ v ?= ?5 \$\]")

    def test_the_page_prints_the_chain_at_text_size_on_several_lines(self):
        chain = (r"u(u-3)+v(v-11)=0,(u-20)(u-13)+v(v-11)=0, 26u=260, u=10, "
                 r"v^{2}-11v+30=(v-5)(v-6)=0, v=5 \text{ 또는 } v=6")
        # When
        text = "".join(pdf_text(build_pdf(with_step_latex(chain), "teacher")))
        # Then: the equations stand on their own lines of the text layer
        lines = [line.strip() for line in text.splitlines()]
        self.assertIn("26𝑢 = 260, 𝑢 = 10", " ".join(lines))
        self.assertTrue(any(line.startswith("26𝑢 = 260") for line in lines), lines)


# A recognised problem text with the two shapes that showed LaTeX source on the 2027-09 pages (2026-11-17): a `$$`
# block (inline and alone on its line) that flipped every later `$…$`, and Hangul inside math (a boxed blank, a 보기
# label in \text) the converters printed as "boxed(가)" or dropped. Invented text.
HANGUL_QUESTION = ("다음 $$x^2-4=0$$ 의 해 $x=\\boxed{(나)}$ 와 $y=2$ 를 구하시오.\n"
                   "$$a+b=3$$\n"
                   "(가) $\\boxed{(가)}$ 에 알맞은 수를 쓰시오.\n"
                   "<보기> ㄱ. $\\text{ㄱ}$ 이다. ㄴ. $\\text{ㄱ, ㄴ}$ 이다.\n"
                   "① ㄱ  ② ㄴ  ③ ㄱ, ㄴ  ④ 1  ⑤ 2")


def hangul_worksheet():
    """One problem with HANGUL_QUESTION as its text and a step formula that boxes a Hangul blank."""
    worksheet = with_step_latex(r"x=\boxed{(나)}, \quad \text{ㄱ, ㄴ}")
    return worksheet.model_copy(update={"problems": [worksheet.problems[0].model_copy(update={"text": HANGUL_QUESTION})]})


class DoubleDollarTests(unittest.TestCase):
    def test_rich_reads_a_double_dollar_block_as_one_formula(self):
        # When: a block written inline is followed by ordinary inline formulas
        runs = rich("a $$x$$ b $y$ c $z$")
        # Then: every formula is a formula and every word is text, in order
        self.assertEqual([(run.text, run.formula) for run in runs],
                         [("a ", False), ("x", True), (" b ", False), ("y", True), (" c ", False), ("z", True)])

    def test_rich_keeps_ordinary_pairs_an_empty_block_and_a_lone_dollar_as_before(self):
        self.assertEqual([(r.text, r.formula) for r in rich("$a$ 와 $b$")], [("a", True), (" 와 ", False), ("b", True)])
        self.assertEqual([(r.text, r.formula) for r in rich("값 $$ 없음")], [("값 $$ 없음", False)])
        self.assertEqual([(r.text, r.formula) for r in rich("가격 $5 이상")], [("가격 $5 이상", False)])
        self.assertEqual([(r.text, r.formula) for r in rich("$a$$b$")], [("a", True), ("b", True)])

    def test_a_block_typed_over_several_lines_prints_as_one_formula(self):
        # When: a teacher typed a $$ block over two lines, with a condition-like line inside it
        _, items = question_parts("다음 식에서\n$$\n(가) a+b=3\n$$\n의 값은?")
        # Then: the block is one display formula, not prose holding its dollars
        printed = [[(run.text, run.formula) for run in getattr(item, "runs", [])] for item in items]
        self.assertEqual([getattr(item, "style", "choices") for item in items], ["question", "question_display", "question"])
        self.assertEqual(printed[1], [("(가) a+b=3", True)])
        self.assertFalse(any("$" in text for line in printed for text, _ in line))

    def test_a_block_alone_on_its_line_is_a_display_line_and_an_inline_block_stays_inline(self):
        # When
        _, items = question_parts(HANGUL_QUESTION)
        # Then: the first paragraph holds the inline block as one of its formulas; the lone block is its own line
        styles = [getattr(item, "style", "choices") for item in items]
        self.assertEqual(styles, ["question", "question_display", "condition", "condition", "condition", "condition", "choices"])
        first, display = items[0], items[1]
        self.assertIsInstance(first, Para)
        self.assertIsInstance(display, Para)
        assert isinstance(first, Para) and isinstance(display, Para)
        self.assertEqual([(run.text, run.formula) for run in first.runs if run.formula],
                         [("x^2-4=0", True), ("x=\\boxed{(나)}", True), ("y=2", True)])
        self.assertEqual([(run.text, run.formula) for run in display.runs], [("a+b=3", True)])


class HangulInMathTests(unittest.TestCase):
    def test_unboxed_keeps_the_content_of_every_frame(self):
        self.assertEqual(unboxed(r"\boxed{(가)}"), "{(가)}")
        self.assertEqual(unboxed(r"x=\boxed{(나)}+1"), "x={(나)}+1")
        self.assertEqual(unboxed(r"\boxed{\frac{a}{\sqrt{2}}}"), r"{\frac{a}{\sqrt{2}}}")
        self.assertEqual(unboxed(r"\boxed{a}\boxed{b}"), "{a}{b}")
        self.assertEqual(unboxed(r"\boxed{x"), r"\boxed{x")  # left as written
        self.assertEqual(plain_formula(r"x=\boxed{(나)}"), "x=(나)")

    def test_pdf_prints_the_hangul_of_a_boxed_blank_and_a_text_label_not_the_source(self):
        # When
        text = "".join(pdf_text(build_pdf(hangul_worksheet(), "teacher")))
        # Then: the question panel and the step formula carry the Hangul, and no command name, dollar or backslash
        for leak in ("boxed", "text{", "$", "\\"):
            self.assertNotIn(leak, text)
        for hangul in ("(가)", "(나)", "ㄱ, ㄴ"):
            self.assertIn(hangul, text)
        self.assertIn("𝑎 + 𝑏 = 3", text)  # the lone $$ block, set as a display line

    def test_the_fallback_text_of_an_unconverted_formula_takes_hangul_from_the_body_fonts(self):
        # A formula no converter accepts prints as readable text in the math font; the body fonts follow for Hangul,
        # which STIX Two Math does not have (the page printed "?" for 가 and ㄱ, 2026-11-17).
        self.assertEqual(math_markup(formula(r"\nosuch{가}")),
                         '#text(font: ("STIX Two Math", ..gothic), tracking: 0pt, "nosuch가")')


if __name__ == "__main__":
    unittest.main()
