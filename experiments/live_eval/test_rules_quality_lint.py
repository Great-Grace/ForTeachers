"""quality_lint counts what the page shows: formula-only steps, joined-heading summaries, raw grammar."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "solution_space"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from quality_lint import lint_solution, render


def block(kind, block_id, heading="", body="", latex="", edition="both"):
    return {"kind": kind, "id": block_id, "heading": heading, "body": body, "latex": latex, "edition": edition}


class QualityLintTests(unittest.TestCase):
    def test_counts_formula_only_steps_by_the_solvers_role(self):
        solution = {"summary": "풀이 1 → 풀이 2", "document": [
            block("step", "s1", "식을 세운다.", "조건을 식으로 옮긴다.", "x+1=3"),
            block("step", "s2", latex="x=2"),
            block("teacher_note", "n1", "확인", "sqrt(2)가 보여도 교사용이라 세지 않는다.", edition="teacher")]}
        counts = lint_solution(solution, {"s2": {"role": "compute"}})
        self.assertEqual((counts["steps"], counts["formula_only"], counts["formula_only:compute"]), (2, 1, 1))
        self.assertEqual(counts["summary_is_step_labels"], 1)
        self.assertEqual(counts["raw_in_prose"], 0)

    def test_counts_raw_grammar_and_broken_formulas(self):
        solution = {"summary": "두 근의 합과 곱으로 식의 값을 구한다.", "document": [
            block("step", "s1", "값을 구한다.", "길이는 3sqrt(7)/8 이고 $x<=2$이다.", "\\frac{1}{2}}")]}
        counts = lint_solution(solution, {})
        self.assertEqual((counts["raw_in_prose"], counts["raw_in_formula"], counts["unbalanced_latex"]), (1, 1, 1))
        self.assertEqual(counts["summary_is_step_labels"] + counts["summary_joins_headings"], 0)

    def test_a_double_dollar_block_counts_as_one_formula_not_as_prose(self):
        # $$x^2$$ followed by $y<=1$: the block is a formula (its caret is not raw prose) and the later span is read
        solution = {"summary": "식을 정리한다.", "document": [
            block("step", "s1", "정리한다.", "식 $$x^2+1$$ 에서 $y<=1$ 이다.", "x=1")]}
        counts = lint_solution(solution, {})
        self.assertEqual((counts["raw_in_prose"], counts["raw_in_formula"]), (0, 1))


def figure(block_id, caption, frame=0, stage_caption="", step_ref=None):
    stages = [{"caption": ""}] + ([{"caption": stage_caption}] if frame else [])
    return {"kind": "figure", "id": block_id, "edition": "both", "stepRef": step_ref,
            "diagram": {"kind": "scene", "caption": caption, "frame": frame, "stages": stages}}


class RenderTests(unittest.TestCase):
    """The render is what the page prints. Two judges of the 2027-09 round marked down an engine note printed as a
    step title, "empty" figure blocks and a bare wrong formula, none of which the PDF showed."""

    def test_render_shows_the_page_and_none_of_the_engine(self):
        solution = {"title": "교점의 좌표", "summary": "", "document": [
            block("concept", "concept", body="두 직선의 교점을 연립으로 구한다."),
            figure("figure-scene", "두 직선과 교점"),
            block("step", "s1", "식을 세운다.", "조건을 식으로 옮긴다.", "x+1=3"),
            block("step", "s2", latex="x=2"),
            figure("figure-scene-1", "두 직선과 교점", frame=1, stage_caption="교점 표시", step_ref="s2"),
            {"kind": "mistake", "id": "m1", "edition": "both", "category": "condition", "stepRef": "s2",
             "body": "부호를 잊기 쉽다.", "latex": "x=-2"},
            block("answer", "answer", body="2"),
            block("teacher_note", "n1", "확인", "교사용 메모.", edition="teacher")]}
        text = render(solution)
        # The page: no title, a folded step as its formula alone, figures with their captions, 틀린 예 before the formula
        self.assertNotIn("식만", text)
        self.assertNotIn("제목", text)
        self.assertNotIn("교사용", text)
        self.assertIn("[2] 그림 — 두 직선과 교점", text)
        self.assertIn("[4] 풀이 단계\n$$x=2$$", text)
        self.assertIn("[5] 그림 — 교점 표시", text)
        self.assertIn("[6] 주의 · 조건·범위 누락\n부호를 잊기 쉽다.\n틀린 예: $$x=-2$$", text)
        self.assertIn("[7] 답\n2", text)

    def test_render_breaks_a_wide_chain_of_equations_where_the_page_does(self):
        from server.export_document import display_lines
        chain = (r"u(u-3)+v(v-11)=0,(u-20)(u-13)+v(v-11)=0, 26u=260, u=10, "
                 r"v^{2}-11v+30=(v-5)(v-6)=0, v=5 \text{ 또는 } v=6")
        text = render({"document": [block("step", "s1", "교점을 구한다.", "", chain)]})
        displays = [line for line in text.splitlines() if line.startswith("$$")]
        self.assertGreater(len(displays), 1)
        self.assertEqual(displays, [f"$${line}$$" for line in display_lines(chain)])


if __name__ == "__main__":
    unittest.main()
