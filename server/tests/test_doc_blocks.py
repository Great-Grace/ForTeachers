"""Tests for DocBlock model validation and legacy solution document conversion."""

from __future__ import annotations

import json
import unittest
from typing import ClassVar

from pydantic import ValidationError

from server.doc_blocks import assemble_document, solution_document
from server.models import Check, DocBlock, Solution, Step


class DocBlockTests(unittest.TestCase):
    def test_mistake_rule_violations_raise_validation_error(self):
        # Given / When / Then: 1. kind == "mistake" requires both category and stepRef
        with self.assertRaises(ValidationError):
            # Missing stepRef
            DocBlock(kind="mistake", body="부호 실수", category="arithmetic")

        with self.assertRaises(ValidationError):
            # Missing category
            DocBlock(kind="mistake", body="부호 실수", stepRef="step-1")

        with self.assertRaises(ValidationError):
            # Missing both
            DocBlock(kind="mistake", body="부호 실수")

        # Given / When / Then: 2. Non-mistake kinds forbid category and stepRef
        with self.assertRaises(ValidationError):
            DocBlock(kind="step", heading="단계 1", body="내용", category="concept")

        with self.assertRaises(ValidationError):
            DocBlock(kind="concept", body="핵심 개념", stepRef="step-1")

        with self.assertRaises(ValidationError):
            DocBlock(kind="answer", body="x = 2", category="arithmetic", stepRef="step-1")

        # Given: Valid mistake and non-mistake blocks
        # When
        mistake = DocBlock(kind="mistake", body="부호 실수", category="direction", stepRef="step-1")
        step = DocBlock(kind="step", heading="단계 1", body="풀이")

        # Then
        self.assertEqual(mistake.category, "direction")
        self.assertEqual(mistake.stepRef, "step-1")
        self.assertIsNone(step.category)
        self.assertIsNone(step.stepRef)

    def test_legacy_solution_conversion_order_and_fields(self):
        # Given: Legacy solution without document field
        solution = Solution(
            title="일차방정식",
            summary="이항 후 나눕니다.",
            steps=[
                Step(id="step-1", heading="상수항 이항", body="양변에 3을 더합니다.", latex="2x=6"),
                Step(id="step-2", heading="계수 나누기", body="양변을 2로 나눕니다.", latex="x=3"),
            ],
            finalAnswer="x = 3",
            checks=[
                Check(id="check-1", status="pass", message="대입 검산 완료"),
                Check(id="check-2", status="warning", message="계수 확인 필요"),
                Check(id="check-3", status="fail", message="조건 불일치"),
            ],
            status="draft",
        )

        # When: Converting legacy solution to document blocks
        blocks = solution_document(solution)

        # Then: Order is steps, answer, then teacher_notes
        self.assertEqual(len(blocks), 6)
        self.assertEqual(
            [block.kind for block in blocks],
            ["step", "step", "answer", "teacher_note", "teacher_note", "teacher_note"],
        )

        # Step fields are copied
        self.assertEqual(blocks[0].id, "step-1")
        self.assertEqual(blocks[0].heading, "상수항 이항")
        self.assertEqual(blocks[0].body, "양변에 3을 더합니다.")
        self.assertEqual(blocks[0].latex, "2x=6")
        self.assertEqual(blocks[0].edition, "both")

        self.assertEqual(blocks[1].id, "step-2")
        self.assertEqual(blocks[1].heading, "계수 나누기")
        self.assertEqual(blocks[1].body, "양변을 2로 나눕니다.")
        self.assertEqual(blocks[1].latex, "x=3")
        self.assertEqual(blocks[1].edition, "both")

        # Answer block
        self.assertEqual(blocks[2].id, "answer")
        self.assertEqual(blocks[2].kind, "answer")
        self.assertEqual(blocks[2].body, "x = 3")
        self.assertEqual(blocks[2].edition, "both")
        self.assertIsNone(blocks[2].heading)

        # Teacher note blocks with status headings
        self.assertEqual(blocks[3].id, "check-1")
        self.assertEqual(blocks[3].kind, "teacher_note")
        self.assertEqual(blocks[3].edition, "teacher")
        self.assertEqual(blocks[3].heading, "확인")
        self.assertEqual(blocks[3].body, "대입 검산 완료")

        self.assertEqual(blocks[4].id, "check-2")
        self.assertEqual(blocks[4].kind, "teacher_note")
        self.assertEqual(blocks[4].edition, "teacher")
        self.assertEqual(blocks[4].heading, "주의")
        self.assertEqual(blocks[4].body, "계수 확인 필요")

        self.assertEqual(blocks[5].id, "check-3")
        self.assertEqual(blocks[5].kind, "teacher_note")
        self.assertEqual(blocks[5].edition, "teacher")
        self.assertEqual(blocks[5].heading, "실패")
        self.assertEqual(blocks[5].body, "조건 불일치")

        # Saved object is not mutated
        self.assertEqual(solution.document, [])

    def test_a_bare_step_counter_never_reaches_the_document(self):
        # Given: the old narration fallback titled steps with their counter only
        solution = Solution(
            title="풀이", summary="", steps=[
                Step(id="s1", heading="1단계", body="", latex="2x=6"),
                Step(id="s2", heading="2단계", body="", latex="x=3"),
                Step(id="s3", heading="계수 나누기", body="양변을 2로 나눕니다.", latex="x=3"),
            ], finalAnswer="x = 3", checks=[], status="draft")

        # When
        blocks = assemble_document("standard", solution, {})

        # Then: the counters are dropped, a real heading stays
        step_headings = [block.heading for block in blocks if block.kind == "step"]
        self.assertEqual(step_headings, [None, None, "계수 나누기"])

    def test_existing_document_is_returned_as_is(self):
        # Given: Solution with existing document blocks
        existing_blocks = [
            DocBlock(id="concept-1", kind="concept", edition="both", body="등식의 기본 성질"),
            DocBlock(id="ans-1", kind="answer", edition="both", body="x = 5"),
        ]
        solution = Solution(
            title="방정식",
            summary="설명",
            steps=[Step(id="s1", heading="단계", body="본문")],
            finalAnswer="x = 5",
            checks=[],
            status="draft",
            document=existing_blocks,
        )

        # When: Resolving solution document
        result = solution_document(solution)

        # Then: Existing document is returned directly
        self.assertEqual(result, solution.document)
        self.assertEqual([block.id for block in result], ["concept-1", "ans-1"])

    def test_legacy_json_without_document_field_is_read_successfully(self):
        # Given: Legacy JSON string without document field
        legacy_json = json.dumps({
            "title": "방정식",
            "summary": "등식의 성질 이용",
            "steps": [{"id": "step-1", "heading": "단계 1", "body": "x를 분리합니다.", "latex": "x=2"}],
            "finalAnswer": "x = 2",
            "checks": [{"id": "check-1", "status": "pass", "message": "검증 완료"}],
            "status": "draft",
            "contractStatus": "legacy_unverified",
        })

        # When: Validating legacy JSON
        solution = Solution.model_validate_json(legacy_json)

        # Then: document defaults to empty list and solution_document converts legacy fields
        self.assertEqual(solution.document, [])
        blocks = solution_document(solution)
        self.assertEqual(len(blocks), 3)
        self.assertEqual([b.kind for b in blocks], ["step", "answer", "teacher_note"])
        self.assertEqual(blocks[0].body, "x를 분리합니다.")
        self.assertEqual(blocks[1].body, "x = 2")
        self.assertEqual(blocks[2].heading, "확인")



class AssembleDocumentTests(unittest.TestCase):
    SOLUTION = Solution(title="t", summary="s", status="draft", finalAnswer="x = 4",
                        steps=[Step(id="s1", heading="이항", body="b"), Step(id="s2", heading="나눗셈", body="b")],
                        checks=[Check(id="c1", status="pass", message="검산 통과")])
    GENERATED: ClassVar[dict[str, object]] = {"concept": "등식의 성질을 쓴다.", "check": "$2*4+3=11$ 이므로 맞다.", "teacher_points": "이항의 뜻을 짚는다.",
                 "mistakes": [{"step_id": "s1", "category": "direction", "wrong_math": "2*x=14", "text": "부호를 바꾸지 않는다."},
                              {"step_id": "s2", "category": "arithmetic", "wrong_math": "", "text": "나눗셈을 틀린다."}]}

    def kinds(self, frame, generated):
        return [block.kind for block in assemble_document(frame, self.SOLUTION, generated)]

    def test_frames_change_block_order(self):
        # Given / When
        standard = self.kinds("standard", {**self.GENERATED, "mistakes": []})
        lesson = self.kinds("lesson", {**self.GENERATED, "mistakes": []})
        mistakes = self.kinds("mistakes", self.GENERATED)
        # Then
        self.assertEqual(standard, ["concept", "step", "step", "answer", "check", "teacher_note", "teacher_note"])
        self.assertEqual(lesson, ["concept", "step", "step", "check", "answer", "teacher_note", "teacher_note"])
        self.assertEqual(mistakes, ["concept", "step", "step", "mistake", "mistake", "answer", "check",
                                    "teacher_note", "teacher_note"])

    def test_a_caution_the_plan_asked_for_is_kept_in_every_frame(self):
        """ADR-008: a trap the solution found is a caution after its step in the standard and lesson frames too.
        The two orders had no place for it, so the written caution was dropped (QA 2026-11-16)."""
        for frame in ("standard", "lesson", "mistakes"):
            blocks = assemble_document(frame, self.SOLUTION, self.GENERATED)
            cautions = [(block.stepRef, block.category) for block in blocks if block.kind == "mistake"]
            self.assertEqual(cautions, [("s1", "direction"), ("s2", "arithmetic")], frame)
            kinds = [block.kind for block in blocks]
            self.assertLess(max(i for i, kind in enumerate(kinds) if kind == "step"), kinds.index("mistake"), frame)
            self.assertLess(kinds.index("mistake"), kinds.index("answer"), frame)

    def test_mistake_and_teacher_blocks_carry_their_fields(self):
        # Given / When
        blocks = assemble_document("mistakes", self.SOLUTION, self.GENERATED)
        # Then
        first, second = [block for block in blocks if block.kind == "mistake"]
        self.assertEqual((first.category, first.stepRef), ("direction", "s1"))
        self.assertIsNotNone(first.latex)
        self.assertIsNone(second.latex)
        notes = [block for block in blocks if block.kind == "teacher_note"]
        self.assertEqual([note.heading for note in notes], ["지도 포인트", "확인"])
        self.assertTrue(all(note.edition == "teacher" for note in notes))
        self.assertIn("$", next(block for block in blocks if block.kind == "check").body)

    def test_an_alternative_solution_follows_the_answer(self):
        # A deep explanation's 다른 풀이 (ADR-008) comes right after the answer, in every frame
        generated = {**self.GENERATED, "mistakes": [],
                     "alternative": {"path_id": "p2", "explanation": "양변을 먼저 $2$로 나누어도 된다."}}
        self.assertEqual(self.kinds("standard", generated),
                         ["concept", "step", "step", "answer", "alternative", "check", "teacher_note", "teacher_note"])
        block = next(b for b in assemble_document("lesson", self.SOLUTION, generated) if b.kind == "alternative")
        self.assertEqual(block.heading, "다른 풀이")
        self.assertIn("$", block.body)
        self.assertNotIn("alternative", self.kinds("standard", {**self.GENERATED, "mistakes": [], "alternative": None}))

    def test_exports_put_the_alternative_after_the_answer(self):
        from server.export_document import problem_items
        from server.models import Problem
        generated = {**self.GENERATED, "mistakes": [],
                     "alternative": {"path_id": "p2", "explanation": "양변을 먼저 $2$로 나누어도 된다."}}
        solution = self.SOLUTION.model_copy(update={"document": assemble_document("standard", self.SOLUTION, generated)})
        items = problem_items(Problem(id="p", number="1", text="2x+3=11", confirmed=True, solution=solution), "student")
        styles = [getattr(item, "style", None) for item in items]
        answer = styles.index("answer")
        self.assertEqual(styles[answer + 1:answer + 3], ["step", "body"])
        self.assertEqual("".join(run.text for run in items[answer + 1].runs).strip(), "다른 풀이")

    def test_missing_generated_document_falls_back_to_legacy_blocks(self):
        # Given / When / Then: old pipeline output without document fields
        self.assertEqual(self.kinds("lesson", {}), ["step", "step", "answer", "teacher_note"])

    def test_an_empty_or_garbled_check_block_is_dropped(self):
        # A student-visible check block once held only ")" (2026-10-30); it says nothing, so it is not printed.
        for garbled in (")", " ) ", "…", "$)$", "", "   "):
            with self.subTest(check=garbled):
                self.assertNotIn("check", self.kinds("standard", {**self.GENERATED, "check": garbled}))
        # A real sentence keeps its block and its formula.
        blocks = assemble_document("standard", self.SOLUTION, {**self.GENERATED, "check": "$\\sqrt{6}$의 제곱은 6이다."})
        check = next(block for block in blocks if block.kind == "check")
        self.assertIn("sqrt", check.body)




class TeacherEditTests(unittest.TestCase):
    def test_editing_a_check_formula_is_a_mathematical_edit(self):
        # Given: an approved generated solution whose check block has a formula
        from server.models import Problem
        from server.worksheets import reconcile_solution
        solution = AssembleDocumentTests.SOLUTION.model_copy(update={"status": "approved"})
        solution = solution.model_copy(update={"document": assemble_document(
            "lesson", solution, {**AssembleDocumentTests.GENERATED, "mistakes": []})})
        previous = Problem(id="p", number="1", text="2x+3=11", confirmed=True, solution=solution)
        blocks = [block.model_copy(update={"body": "$2*5+3=11$"}) if block.kind == "check" else block
                  for block in solution.document]
        # When: only the check block's formula changes
        edited = reconcile_solution(previous.model_copy(update={"solution": solution.model_copy(
            update={"document": blocks})}), previous)
        # Then: it needs review like an edited step
        self.assertEqual(edited.solution.status, "draft")
        self.assertEqual([check.message for check in edited.solution.checks],
                         ["Teacher-edited mathematics requires human review."])

if __name__ == "__main__":
    unittest.main()
