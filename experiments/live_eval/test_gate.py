"""Synthetic-data tests for gate.py (no network, no paid calls, no private data)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ITEMS = tuple(f"R{n}" for n in range(1, 8))
HW_FILES = ("standard-student.hwpx", "standard-teacher.hwpx",
            "lesson-student.hwpx", "lesson-teacher.hwpx",
            "mistakes-student.hwpx", "mistakes-teacher.hwpx")


def judged(case: str, verdict: str = "B", **extra) -> dict:
    return {"id": case, "frame": "standard"} | {item: 4 for item in ITEMS} | {
        "overall": verdict, "reason": "", "issues": []} | extra


def graded(case: str, verdict: str = "correct") -> dict:
    return {"id": case, "verdict": verdict}


def review(case: str, verdict: str = "B") -> dict:
    return {"key": f"{case}@standard"} | {item: 4 for item in ITEMS} | {"verdict": verdict, "note": ""}


def result(case: str, verdict: str | None = None, **extra) -> dict:
    """One completed result row as run.py or dev_run.py writes it."""
    row = {"id": case, "state": "completed", "frame": "standard", "audience": "auto"} | extra
    if verdict is not None:
        row["verdict"] = verdict
    return row


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class GateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.results = self.tmp / "results.jsonl"
        self.grade = self.tmp / "graded.json"
        self.judge = self.tmp / "judge.jsonl"
        self.verify = self.tmp / "verify.log"
        self.calibration = self.tmp / "calibration.json"
        self.grades = self.tmp / "reviews.jsonl"
        self.hwpx = self.tmp / "hwpx.md"
        self.more_results: list[Path] = []
        write_jsonl(self.results, [{"id": f"case{i}", "state": "completed"} for i in range(20)])
        self.write_grade([graded(f"case{i}") for i in range(20)])
        self.write_judge([judged(f"case{i}") for i in range(20)])
        self.write_verify()
        self.write_calibration(True)
        self.write_grades([review(f"case{i}") for i in range(20)])

    def write_grade(self, rows: list[dict]) -> None:
        self.grade.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    def write_judge(self, rows: list[dict]) -> None:
        write_jsonl(self.judge, rows)

    def write_verify(self, text: str = "==> 7/7\nALL CHECKS PASSED\n") -> None:
        self.verify.write_text(text, encoding="utf-8")

    def write_calibration(self, passed: bool) -> None:
        self.calibration.write_text(json.dumps({
            "n_pairs": 25,
            "item_within_one": {item: 0.9 for item in ITEMS},
            "verdict_agreement": 0.8,
            "pass_line": {"item_within_one": 0.8, "verdict_agreement": 0.7},
            "passed": passed,
        }), encoding="utf-8")

    def write_grades(self, rows: list[dict]) -> None:
        write_jsonl(self.grades, rows)

    def set_cases(self, count: int) -> None:
        write_jsonl(self.results, [{"id": f"case{i}", "state": "completed"} for i in range(count)])
        self.write_grade([graded(f"case{i}") for i in range(count)])
        self.write_judge([judged(f"case{i}") for i in range(count)])
        self.write_grades([review(f"case{i}") for i in range(count)])

    def write_checklist(self, marks: list[tuple[str, str]]) -> None:
        """Hancom checklist shape: the six packet files, one table row per item."""
        self.assertTrue(len(marks) >= len(HW_FILES),
                        "a complete checklist needs at least one item per packet file")
        lines = ["# 점검표"]
        for index, (passed, failed) in enumerate(marks, start=1):
            if index <= len(HW_FILES):
                lines += [f"\n## {index}. {HW_FILES[index - 1]} - 항목\n",
                          "| # | 확인 항목 | 기대 | 결과 |", "| --- | --- | --- | --- |"]
            lines.append(f"| {index} | 항목 {index} | 기대 | [{passed}] 통과 / [{failed}] 실패 |")
        self.hwpx.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_gate(self, *extra: str, grade: bool = True,
                 grade_files: list[Path] = ()) -> subprocess.CompletedProcess[str]:
        args = [sys.executable, str(HERE / "gate.py"),
                "--results", str(self.results), *map(str, self.more_results)]
        if grade:
            args += ["--grade", str(self.grade)]
        for path in grade_files:
            args += ["--grade", str(path)]
        return subprocess.run(
            [*args, "--judge", str(self.judge), "--verify-log", str(self.verify), *extra],
            capture_output=True, text=True, check=False,
        )

    def test_all_pass_exits_zero_and_prints_every_criterion(self):
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for marker in ("(a) wrong answers: PASS", "(b) verify receipt: PASS",
                       "(c) explanation quality (calibrated judge): PASS",
                       "(d) HWPX user check: GAP", "VERDICT: PASS"):
            self.assertIn(marker, proc.stdout)

    def test_one_wrong_answer_exits_one_and_names_the_id(self):
        rows = [graded(f"case{i}", "WRONG" if i == 7 else "correct") for i in range(20)]
        self.write_grade(rows)
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL 1", proc.stdout)
        self.assertIn("case7", proc.stdout)
        self.assertIn("VERDICT: FAIL", proc.stdout)

    def test_verify_log_without_final_line_exits_one(self):
        self.write_verify("==> 7/7\n1 check failed\n")
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(b) verify receipt: FAIL 0", proc.stdout)
        self.assertIn("ALL CHECKS PASSED", proc.stdout)

    def test_missing_verify_log_file_is_a_failure_not_a_pass(self):
        self.verify.unlink()
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("verify log missing", proc.stdout)

    def test_calibrated_judge_with_one_d_exits_one(self):
        self.write_judge([judged(f"case{i}", "D" if i == 3 else "B") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("case3@standard", proc.stdout)

    def test_calibrated_judge_c_above_five_percent_exits_one(self):
        self.write_judge([judged(f"case{i}", "C" if i < 2 else "B") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("C 10.00% (2/20)", proc.stdout)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)

    def test_calibrated_judge_c_at_five_percent_passes(self):
        self.write_judge([judged(f"case{i}", "C" if i == 0 else "B") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): PASS", proc.stdout)

    def test_teacher_grades_c_at_ten_percent_passes(self):
        self.write_grades([review(f"case{i}", "C" if i < 2 else "B") for i in range(20)])
        proc = self.run_gate("--grades", str(self.grades))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (teacher grades): PASS", proc.stdout)
        self.assertIn("C 10.00% (2/20)", proc.stdout)

    def test_teacher_grades_c_above_ten_percent_exits_one(self):
        self.write_grades([review(f"case{i}", "C" if i < 3 else "B") for i in range(20)])
        proc = self.run_gate("--grades", str(self.grades))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("C 15.00% (3/20)", proc.stdout)
        self.assertIn("(c) explanation quality (teacher grades): FAIL", proc.stdout)

    def test_neither_calibration_nor_grades_exits_one(self):
        proc = self.run_gate()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("quality bar was never measured", proc.stdout)

    def test_failed_calibration_without_grades_exits_one(self):
        self.write_calibration(False)
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("calibration did not pass and no --grades was given", proc.stdout)

    def test_missing_hwpx_flag_is_gap_and_passes(self):
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: GAP 0 (no user Hancom result)", proc.stdout)

    def test_hwpx_report_with_unresolved_failure_exits_one(self):
        self.write_checklist([("x", " "), (" ", "x")] + [("x", " ")] * 4)
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: FAIL 1", proc.stdout)

    def test_hwpx_report_without_failure_passes(self):
        self.write_checklist([("x", " ")] * 6)
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: PASS 0", proc.stdout)

    def test_malformed_judge_row_exits_two_with_file_and_line(self):
        rows = [judged("case0"), judged("case1") | {"overall": "E"}]
        self.write_judge(rows)
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(f"{self.judge}:2", proc.stderr)
        self.assertIn("overall", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_non_numeric_score_exits_two_with_file_and_line(self):
        self.write_judge([judged("case0"), judged("case1") | {"R2": "4"}])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(f"{self.judge}:2", proc.stderr)
        self.assertIn("R2", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_grade_text_output_is_accepted(self):
        self.set_cases(1)
        self.grade.write_text(
            "case0      m3s1   algebra  correct      verified    x=2   want=2   cat  $0.010\n"
            "\nverdicts {'correct': 1} | cost $0.010 | n 1\n",
            encoding="utf-8",
        )
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: PASS 0", proc.stdout)

    def test_reads_files_fresh_on_each_run(self):
        first = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.write_grade([graded(f"case{i}", "WRONG" if i == 0 else "correct") for i in range(20)])
        second = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
        self.assertIn("ids: case0", second.stdout)

    def test_missing_results_file_exits_two(self):
        self.results.unlink()
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(str(self.results), proc.stderr)

    # hole 1: --grade may only add information
    def test_wrong_in_second_results_file_absent_from_grading_exits_one(self):
        second = self.tmp / "results2.jsonl"
        write_jsonl(second, [{"id": "case20", "verdict": "WRONG"}])
        self.more_results = [second]
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL", proc.stdout)
        self.assertIn("case20", proc.stdout)

    def test_result_id_missing_from_grading_exits_one_naming_it(self):
        self.write_grade([graded(f"case{i}") for i in range(19)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL", proc.stdout)
        self.assertIn("case19", proc.stdout)

    def test_graded_id_absent_from_results_exits_one_naming_it(self):
        self.write_grade([graded(f"case{i}") for i in range(20)] + [graded("ghost")])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL", proc.stdout)
        self.assertIn("ghost", proc.stdout)

    # hole 2: judge coverage must be complete
    def test_one_a_row_and_ninety_nine_error_rows_exit_one(self):
        self.set_cases(100)
        self.write_judge([judged("case0", "A")]
                         + [{"id": f"case{i}", "frame": "standard", "error": "boom"} for i in range(1, 100)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("judged 1 of 100", proc.stdout)

    def test_judge_covering_one_of_two_cases_exits_one_naming_the_other(self):
        self.set_cases(2)
        self.write_judge([judged("case0")])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("judged 1 of 2", proc.stdout)
        self.assertIn("case1", proc.stdout)

    def test_full_judge_coverage_passes_and_is_reported(self):
        self.set_cases(2)
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("judged 2 of 2", proc.stdout)

    def test_judge_coverage_without_grade_falls_back_to_result_ids(self):
        self.set_cases(2)
        self.write_judge([judged("case0")])
        proc = self.run_gate("--calibration", str(self.calibration), grade=False)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("judged 1 of 2", proc.stdout)
        self.assertIn("case1", proc.stdout)

    # hole 3: the Hancom report must be a real, fully marked checklist
    def test_empty_hwpx_report_exits_two(self):
        self.hwpx.write_text("", encoding="utf-8")
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(str(self.hwpx), proc.stderr)

    def test_unrelated_hwpx_report_exits_two(self):
        self.hwpx.write_text("# Meeting notes\n\nNothing about documents here.\n", encoding="utf-8")
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)

    def test_checklist_with_one_unmarked_item_exits_one(self):
        self.write_checklist([("x", " ")] * 5 + [(" ", " ")])
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: FAIL 1", proc.stdout)

    def test_checklist_with_one_failed_item_exits_one(self):
        self.write_checklist([("x", " ")] * 5 + [(" ", "x")])
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: FAIL 1", proc.stdout)

    def test_all_passed_checklist_passes(self):
        self.write_checklist([("x", " ")] * 6)
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: PASS", proc.stdout)

    # hole 4: rows for cases outside the run must not dilute the quality bar
    def test_judge_rows_for_unknown_ids_exit_one_without_diluting_the_share(self):
        self.set_cases(19)
        self.write_judge([judged(f"case{i}", "C" if i == 0 else "B") for i in range(19)]
                         + [judged(f"ghost{i}", "A") for i in range(100)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("ghost0", proc.stdout)
        self.assertIn("C 5.26% (1/19)", proc.stdout)

    def test_teacher_grade_rows_for_unknown_ids_exit_one_without_diluting_the_share(self):
        self.set_cases(19)
        self.write_grades([review(f"case{i}", "C" if i == 0 else "B") for i in range(19)]
                          + [review(f"ghost{i}", "A") for i in range(100)])
        proc = self.run_gate("--grades", str(self.grades))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (teacher grades): FAIL", proc.stdout)
        self.assertIn("ghost0", proc.stdout)
        self.assertIn("C 5.26% (1/19)", proc.stdout)

    def test_judge_rows_matching_results_at_five_percent_pass(self):
        self.set_cases(20)
        self.write_judge([judged(f"case{i}", "C" if i == 0 else "B") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): PASS", proc.stdout)
        self.assertIn("C 5.00% (1/20)", proc.stdout)

    # hole 5: one verdict per released case; duplicate rows cannot pad the denominator
    def test_duplicate_judge_rows_for_one_unit_exit_two(self):
        self.set_cases(19)
        self.write_judge([judged("case0", "C"), judged("case0", "A")]
                         + [judged(f"case{i}") for i in range(1, 19)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(f"{self.judge}:2", proc.stderr)
        self.assertIn("duplicate", proc.stderr)
        self.assertNotIn("VERDICT: PASS", proc.stdout)

    def test_second_audience_judge_row_does_not_dilute_the_c_share(self):
        self.set_cases(19)
        write_jsonl(self.results, [{"id": "case0", "state": "completed", "audience": "m3s1"}]
                    + [{"id": f"case{i}", "state": "completed"} for i in range(1, 19)])
        self.write_judge([judged("case0", "C", audience="m3s1"),
                          judged("case0", "A", audience="common1")]
                         + [judged(f"case{i}") for i in range(1, 19)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("C 5.26% (1/19)", proc.stdout)
        self.assertIn("case0@standard[common1]", proc.stdout)

    def test_two_audience_run_counts_each_audience_as_one_case(self):
        write_jsonl(self.results, [{"id": "case0", "state": "completed", "audience": "m3s1"},
                                   {"id": "case0", "state": "completed", "audience": "common1"}]
                    + [{"id": f"case{i}", "state": "completed"} for i in range(1, 19)])
        self.write_grade([graded("case0"), graded("case0")]
                         + [graded(f"case{i}") for i in range(1, 19)])
        self.write_judge([judged("case0", "C", audience="m3s1"),
                          judged("case0", "A", audience="common1")]
                         + [judged(f"case{i}") for i in range(1, 19)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): PASS", proc.stdout)
        self.assertIn("C 5.00% (1/20)", proc.stdout)
        self.assertIn("judged 20 of 20", proc.stdout)

    # hole 6: teacher review keys are exact; duplicates and aliases are refused
    def test_teacher_duplicate_key_after_c_exits_two(self):
        self.write_grades([review("case0", "C"), review("case0", "A")]
                          + [review(f"case{i}") for i in range(1, 20)])
        proc = self.run_gate("--grades", str(self.grades))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(f"{self.grades}:2", proc.stderr)
        self.assertIn("duplicate", proc.stderr)
        self.assertNotIn("VERDICT: PASS", proc.stdout)

    def test_teacher_duplicate_key_after_d_exits_two(self):
        self.write_grades([review("case0", "D"), review("case0", "A")]
                          + [review(f"case{i}") for i in range(1, 20)])
        proc = self.run_gate("--grades", str(self.grades))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(f"{self.grades}:2", proc.stderr)
        self.assertIn("duplicate", proc.stderr)
        self.assertNotIn("VERDICT: PASS", proc.stdout)

    # hole 7: an id is matched whole; '@' inside it cannot alias another case
    def test_judge_id_with_frame_suffix_covers_nothing_exit_one(self):
        self.set_cases(19)
        self.write_judge([judged("case0@bogus", "A")]
                         + [judged(f"case{i}") for i in range(1, 19)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("uncovered: case0", proc.stdout)
        self.assertIn("case0@bogus", proc.stdout)

    def test_teacher_key_with_unknown_frame_covers_nothing_exit_one(self):
        self.set_cases(19)
        self.write_grades([review("case0") | {"key": "case0@bogus", "verdict": "A"}]
                          + [review(f"case{i}") for i in range(1, 19)])
        proc = self.run_gate("--grades", str(self.grades))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (teacher grades): FAIL", proc.stdout)
        self.assertIn("sample ids outside the run: case0@bogus", proc.stdout)

    # hole 8: one embedded verdict cannot shrink the judged set to its own case
    def test_one_embedded_verdict_cannot_hide_the_ungraded_case(self):
        write_jsonl(self.results, [result("case0", "correct"), result("case1")])
        self.write_judge([judged("case0")])
        proc = self.run_gate("--calibration", str(self.calibration), grade=False)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL 1", proc.stdout)
        self.assertIn("completed units without an embedded verdict", proc.stdout)
        self.assertIn("case1", proc.stdout)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("judged 1 of 2", proc.stdout)
        self.assertNotIn("VERDICT: PASS", proc.stdout)

    def test_two_file_mix_of_annotated_and_plain_results_exits_one(self):
        write_jsonl(self.results, [result(f"case{i}") for i in range(19)])
        second = self.tmp / "dev_results.jsonl"
        write_jsonl(second, [result("case19", "correct")])
        self.more_results = [second]
        self.write_judge([judged("case19")])
        proc = self.run_gate("--calibration", str(self.calibration), grade=False)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL 19", proc.stdout)
        self.assertIn("case0", proc.stdout)
        self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
        self.assertIn("judged 0 of 19", proc.stdout)

    def test_fully_annotated_homogeneous_dev_run_passes_without_grade(self):
        write_jsonl(self.results, [result(f"case{i}", "correct") for i in range(20)])
        self.write_judge([judged(f"case{i}") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration), grade=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: PASS", proc.stdout)
        self.assertIn("judged 20 of 20", proc.stdout)

    def test_embedded_wrong_verdict_without_grade_exits_one_naming_the_id(self):
        write_jsonl(self.results,
                    [result(f"case{i}", "WRONG" if i == 7 else "correct") for i in range(20)])
        self.write_judge([judged(f"case{i}") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration), grade=False)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL 1", proc.stdout)
        self.assertIn("case7", proc.stdout)

    def test_embedded_excluded_units_are_still_judged(self):
        # (a) still lets an embedded MANUAL/proof/refusal be ungraded, but (c) counts
        # every completed unit: judge.py judges them, so they need a verdict.
        for verdict in ("MANUAL", "proof_done", "OK_refused"):
            with self.subTest(verdict=verdict):
                write_jsonl(self.results, [result("case0", verdict)]
                            + [result(f"case{i}", "correct") for i in range(1, 20)])
                self.write_judge([judged(f"case{i}") for i in range(20)])
                proc = self.run_gate("--calibration", str(self.calibration), grade=False)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn("(a) wrong answers: PASS", proc.stdout)
                self.assertIn("judged 20 of 20", proc.stdout)

    def test_graded_excluded_units_are_still_judged(self):
        for verdict in ("MANUAL", "proof_done", "OK_refused"):
            with self.subTest(verdict=verdict):
                self.set_cases(20)
                self.write_grade([graded("case0", verdict)]
                                 + [graded(f"case{i}") for i in range(1, 20)])
                self.write_judge([judged(f"case{i}") for i in range(20)])
                proc = self.run_gate("--calibration", str(self.calibration))
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn("judged 20 of 20", proc.stdout)


    # fix5/fix6: (c) counts every completed unit of the named run, proof and MANUAL
    # explanations included, because judge.py judges exactly those rows.
    def test_judge_d_on_a_proof_or_manual_unit_fails(self):
        for verdict in ("proof_done", "MANUAL"):
            with self.subTest(verdict=verdict):
                self.set_cases(20)
                self.write_grade([graded("case0", verdict)]
                                 + [graded(f"case{i}") for i in range(1, 20)])
                self.write_judge([judged("case0", "D")]
                                 + [judged(f"case{i}") for i in range(1, 20)])
                proc = self.run_gate("--calibration", str(self.calibration))
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("(c) explanation quality (calibrated judge): FAIL", proc.stdout)
                self.assertIn("D: case0@standard", proc.stdout)
                self.assertIn("judged 20 of 20", proc.stdout)

    def test_twenty_item_sample_may_hold_a_proof_explanation(self):
        write_jsonl(self.results, [result(f"case{i}") for i in range(95)])
        self.write_grade([graded("case0", "proof_done")]
                         + [graded(f"case{i}") for i in range(1, 95)])
        self.write_judge([judged(f"case{i}") for i in range(95)])
        self.write_calibration(False)
        sample = list(range(0, 95, 4))[:20]  # includes case0, a proof explanation
        self.write_grades([review(f"case{i}", "A") for i in sample])
        proc = self.run_gate("--calibration", str(self.calibration), "--grades", str(self.grades))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (teacher grades): PASS", proc.stdout)
        self.assertIn("sample 20 items, graded 20", proc.stdout)

    def test_calibrated_judge_covers_the_named_run_only(self):
        a = self.results
        b = self.tmp / "run-b.jsonl"
        write_jsonl(a, [result(f"a{i}") for i in range(20)])
        write_jsonl(b, [result(f"b{i}") for i in range(20)])
        self.more_results = [b]
        self.write_grade([graded(f"a{i}") for i in range(20)]
                         + [graded(f"b{i}") for i in range(20)])
        self.write_judge([judged(f"a{i}") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration), "--quality-run", str(a))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("judged 20 of 20", proc.stdout)
        # Judge rows for another run are not "outside results" either.
        self.write_judge([judged(f"a{i}") for i in range(20)]
                         + [judged(f"b{i}", "A") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration), "--quality-run", str(a))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (calibrated judge): PASS", proc.stdout)

    def test_uncalibrated_twenty_item_sample_of_run_a_passes(self):
        write_jsonl(self.results, [result(f"case{i}") for i in range(95)])
        self.write_grade([graded(f"case{i}") for i in range(95)])
        self.write_judge([judged(f"case{i}") for i in range(95)])
        self.write_calibration(False)
        sample = list(range(0, 95, 4))[:20]
        self.write_grades([review(f"case{i}", "A") for i in sample])
        proc = self.run_gate("--calibration", str(self.calibration), "--grades", str(self.grades))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(c) explanation quality (teacher grades): PASS", proc.stdout)
        self.assertIn("sample 20 items", proc.stdout)

    def test_sample_file_defines_the_denominator(self):
        write_jsonl(self.results, [result(f"case{i}") for i in range(30)])
        self.write_grade([graded(f"case{i}") for i in range(30)])
        self.write_judge([judged(f"case{i}") for i in range(30)])
        self.write_calibration(False)
        sample = self.tmp / "sample.txt"
        sample.write_text("".join(f"case{i}@standard\n" for i in range(20)), encoding="utf-8")
        # One graded item is outside the declared sample: a finding, not silence.
        self.write_grades([review(f"case{i}") for i in range(20)] + [review("case25")])
        proc = self.run_gate("--calibration", str(self.calibration),
                             "--grades", str(self.grades), "--sample", str(sample))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("grades outside the sample: case25@standard", proc.stdout)
        self.write_grades([review(f"case{i}") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration),
                             "--grades", str(self.grades), "--sample", str(sample))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_sample_below_twenty_items_fails(self):
        self.set_cases(19)
        self.write_calibration(False)
        self.write_grades([review(f"case{i}") for i in range(19)])
        proc = self.run_gate("--calibration", str(self.calibration), "--grades", str(self.grades))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("sample has 19 items, need at least 20", proc.stdout)

    def test_same_ids_in_two_frames_need_one_grade_row_per_result_row(self):
        second = self.tmp / "lesson.jsonl"
        write_jsonl(second, [result(f"case{i}", frame="lesson") for i in range(20)])
        self.more_results = [second]
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL", proc.stdout)
        self.assertIn("result rows without a grade: case0 (1 of 2)", proc.stdout)

    def test_results_file_mixing_frames_without_framed_grades_exits_two(self):
        write_jsonl(self.results, [result("case0"), result("case0", frame="lesson")])
        self.write_grade([graded("case0"), graded("case0")])
        self.write_judge([judged("case0")])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("mixes frames for case0", proc.stderr)
        self.assertNotIn("VERDICT", proc.stdout)

    def test_mixed_frames_with_framed_grades_are_allowed(self):
        write_jsonl(self.results, [result("case0"), result("case0", frame="lesson")])
        self.write_grade([graded("case0") | {"frame": "standard"},
                          graded("case0") | {"frame": "lesson"}])
        self.write_judge([judged("case0"), judged("case0", frame="lesson")])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: PASS", proc.stdout)
        self.assertIn("judged 2 of 2", proc.stdout)

    def test_unparsable_grade_table_line_exits_two(self):
        text = "".join(f"{f'case{i}':10} M algebra correct      ok  x=1 want=x=1 cat $0.010\n"
                       for i in range(20))
        text += f"{'case0':10} M 중학 수학 WRONG        ok  x=2 want=x=1 cat $0.010\n"
        self.grade.write_text(text, encoding="utf-8")
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(f"{self.grade}:21: unparsable grade line", proc.stderr)
        self.assertNotIn("VERDICT", proc.stdout)

    def test_partial_hancom_report_fails(self):
        self.hwpx.write_text("## 1. standard-student.hwpx\n"
                             "| 1 | opens | yes | [x] 통과 / [ ] 실패 |\n", encoding="utf-8")
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: FAIL", proc.stdout)
        self.assertIn("missing file sections: standard-teacher.hwpx", proc.stdout)

    def test_hancom_non_token_mark_is_not_a_pass(self):
        marks = [("x", " ")] * 6
        self.write_checklist(marks)
        text = self.hwpx.read_text(encoding="utf-8").replace("[x] 통과", "[아니오] 통과", 1)
        self.hwpx.write_text(text, encoding="utf-8")
        proc = self.run_gate("--calibration", str(self.calibration), "--hwpx-check", str(self.hwpx))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(d) HWPX user check: FAIL 1", proc.stdout)
        self.assertIn("standard-student.hwpx#1 (failed)", proc.stdout)

    def test_verify_log_with_appended_exit_zero_passes(self):
        self.write_verify("==> 7/7\nALL CHECKS PASSED\nEXIT=0\n")
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(b) verify receipt: PASS", proc.stdout)

    def test_several_grade_files_are_combined(self):
        second = self.tmp / "graded2.json"
        rows = [graded(f"case{i}") for i in range(20)]
        self.write_grade(rows[:10])
        second.write_text(json.dumps(rows[10:], ensure_ascii=False), encoding="utf-8")
        proc = self.run_gate("--calibration", str(self.calibration), grade_files=[second])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: PASS 0", proc.stdout)

    def test_stored_run_replay_rows_fail_and_name_ids(self):
        write_jsonl(self.results, [result(f"case{i}", seconds=0) for i in range(20)])
        self.write_grade([graded(f"case{i}") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: FAIL", proc.stdout)
        self.assertIn("stored-run replay rows (seconds 0): case0", proc.stdout)

    def test_quality_line_names_the_measured_run(self):
        second = self.tmp / "run-b.jsonl"
        write_jsonl(second, [result(f"b{i}") for i in range(20)])
        self.more_results = [second]
        self.write_grade([graded(f"case{i}") for i in range(20)]
                         + [graded(f"b{i}") for i in range(20)])
        self.write_judge([judged(f"b{i}") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration), "--quality-run", str(second))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(f"(c) explanation quality (calibrated judge): PASS 0 (run {second}:", proc.stdout)

    def test_duplicate_grade_path_exits_two(self):
        proc = self.run_gate("--calibration", str(self.calibration), grade_files=[self.grade])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("--grade", proc.stderr)
        self.assertIn("more than once", proc.stderr)

    def test_duplicate_results_path_exits_two(self):
        self.more_results = [self.results]
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("--results", proc.stderr)
        self.assertIn("more than once", proc.stderr)

    def test_frameless_error_row_does_not_look_like_a_frame_mix(self):
        write_jsonl(self.results, [{"id": "case0", "error": "generate 429"}]
                    + [result(f"case{i}", frame="lesson") for i in range(20)])
        self.write_grade([graded("case0", "no_output")] + [graded(f"case{i}") for i in range(20)])
        self.write_judge([judged(f"case{i}", frame="lesson") for i in range(20)])
        proc = self.run_gate("--calibration", str(self.calibration))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(a) wrong answers: PASS", proc.stdout)


if __name__ == "__main__":
    unittest.main()
