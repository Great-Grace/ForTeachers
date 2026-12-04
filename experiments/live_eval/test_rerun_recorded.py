"""rerun_recorded replays invented recordings: counts what today's checks say, never the recording's own text."""
import contextlib
import hashlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rerun_recorded as bench
from method_names import ROUTINE_MOVE

TEXT = "방정식 $2x+1=7$의 해를 구하시오."
CLAIM = "상수항을 옮겨 정리한다."


def source(text=TEXT):
    return {"document_hash": hashlib.sha256(text.encode()).hexdigest(), "page": 1, "crop": [0, 0, 1, 1],
            "text_span": [0, len(text)], "image_ref": None}


def step(step_id, math, depends_on=(), kind="transform"):
    return {"id": step_id, "move": ROUTINE_MOVE, "claim": CLAIM, "math": math, "depends_on": list(depends_on),
            "checks": [{"kind": kind, "parameters": {}, "source_fact_ids": ["f1"]}], "standard": "PRIOR",
            "key": step_id == "s1", "role": "key" if step_id == "s1" else "compute"}


def path(first="2*x=6", last="x=3"):
    return {"id": "p1", "name": "이항", "moves": [ROUTINE_MOVE], "final_answer": last, "traps": [], "verified": False,
            "steps": [step("s1", first), step("s2", last, ["s1"])]}


def narrate_output():
    return {"title": "일차방정식", "concept": "등식의 양변에서 같은 수를 빼도 등식은 성립한다.", "mistakes": [],
            "check": "", "teacher_points": "", "summary": "상수항을 옮긴 뒤 계수로 나눈다.",
            "steps": [{"source_step_id": "s1", "heading": "상수항 옮기기",
                       "explanation": "미지수만 남기기 위해 양변에서 상수항을 뺀다."},
                      {"source_step_id": "s2", "heading": "계수로 나누기", "explanation": "양변을 계수로 나눈다."}]}


def record(run_id, selected=None, independent="x=3", **changes):
    selected = selected or path()
    output = narrate_output()
    base = {
        "generation_id": run_id, "state": "draft_ready", "failure_code": None, "reason": None, "policy_version": 1,
        "extracted": {"problem_type": "open", "goal": "해를 구한다", "unknowns": ["x"], "multiple_problems": False,
                      "audience": "h1s1",
                      "facts": [{"id": "f1", "key": "equation", "value": "2*x+1=7", "origin": "explicit_text",
                                 "evidence": "2x+1=7", "source": source()}]},
        "candidates": [selected], "selected_path": selected, "checks": [],
        "narration": output["steps"], "document": {**{k: v for k, v in output.items() if k != "steps"},
                                                   "frame": "standard", "alternative": None},
        "illustration": None, "human_review_pending": [], "source": source(),
        "stage_artifacts": {f"{run_id}:crosscheck:3:aa": {"final_answer": independent},
                            f"{run_id}:narrate:6:bb": output},
        "provenance": {"open_mode": True, "audience": "h1s1", "audience_focus": "h1s1",
                       "verification_level": "cross_checked", "provider_results": [],
                       "profile": {"requested": None}},
    }
    return {**base, **changes}


def data_dir(root: Path, records: dict, rejected: dict | None = None) -> Path:
    data = root / "data-synthetic"
    data.mkdir()
    with contextlib.closing(sqlite3.connect(data / "runs.sqlite3")) as db:
        db.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, result_json TEXT, created_at TEXT)")
        for index, (run_id, value) in enumerate(records.items()):
            db.execute("INSERT INTO runs VALUES (?, ?, ?)",
                       (run_id, None if value is None else json.dumps(value), f"2000-01-01T00:00:{index:02d}"))
        db.commit()
    with contextlib.closing(sqlite3.connect(data / "app.sqlite3")) as db:
        db.execute("CREATE TABLE worksheets (id TEXT, owner TEXT, document TEXT, upload_id TEXT)")
        sheet = {"title": "synthetic", "frame": "standard", "problems": [{"id": "q1", "number": "1", "text": TEXT}]}
        db.execute("INSERT INTO worksheets VALUES ('w1', 'u1', ?, NULL)", (json.dumps(sheet),))
        db.commit()
    for run_id, files in (rejected or {}).items():
        folder = data / "harness" / "rejected" / run_id
        folder.mkdir(parents=True)
        for name, body in files.items():
            (folder / name).write_text(json.dumps(body), encoding="utf-8")
    return data


def numbers(data: Path) -> tuple[dict, dict]:
    tasks, unfinished = bench.tasks_of(data, "inprocess", None)
    summary = bench.summarize(bench.run_tasks(tasks, 1, None, ""), unfinished)
    return summary["numbers"], summary


class RerunRecordedTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_a_recorded_run_is_graded_checked_and_assembled_again(self):
        found, summary = numbers(data_dir(self.root, {"run-good-0001": record("run-good-0001")}))
        self.assertEqual((found["runs"], found["replayed"], found["unreadable"]), (1, 1, 0))
        self.assertEqual((found["verify_regressions"], found["level_same"], found["no_source_text"]), (0, 1, 0))
        self.assertEqual((found["narration_checked"], found["drafts_then"], found["drafts_now"]), (1, 1, 1))
        self.assertEqual((found["assembled"], found["steps"]), (1, 2))
        self.assertNotIn(CLAIM, json.dumps(summary, ensure_ascii=False))
        self.assertNotIn("2*x", json.dumps(summary, ensure_ascii=False))

    def test_a_selected_path_that_fails_today_is_a_regression_and_a_lost_draft(self):
        wrong = record("run-wrong-001", selected=path("2*x=8", "x=4"))
        found, summary = numbers(data_dir(self.root, {"run-wrong-001": wrong}))
        self.assertEqual((found["verify_regressions"], found["level_downgrades"], found["drafts_lost"]), (1, 1, 1))
        self.assertEqual(summary["offenders"]["verify_regressions"], ["run-wron"])
        self.assertTrue(summary["reasons"]["verify"])
        self.assertFalse(any(char.isdigit() for key in summary["reasons"]["verify"] for char in key))

    def test_other_kinds_of_runs_are_counted_and_a_broken_one_never_stops_the_bench(self):
        broken = record("run-broken-01")
        del broken["extracted"]
        catalog = record("run-catalog-1")
        catalog["provenance"]["open_mode"] = False
        records = {"run-page-0001": {"state": "draft_ready", "provenance": {"operation": "transcribe"}},
                   "run-failed-01": {"state": "failed", "failure_code": "provider_failure", "selected_path": None,
                                     "provenance": {}},
                   "run-catalog-1": catalog, "run-broken-01": broken, "run-open-0001": None,
                   "run-old-00001": record("run-old-00001", stage_artifacts={})}
        found, summary = numbers(data_dir(self.root, records))
        self.assertEqual((found["runs"], found["unfinished"], found["not_generation"], found["no_solution"]),
                         (5, 1, 1, 1))
        self.assertEqual((found["catalog_skipped"], found["unreadable"], found["replayed"]), (1, 1, 1))
        self.assertEqual(summary["reasons"]["unreadable"], {"verification: KeyError": 1})
        self.assertEqual(found["verify_regressions"], 0)  # a recording without artifacts falls back to its own fields

    def test_refused_outputs_are_checked_again(self):
        refused = {"run-good-0001": {
            "explore-1.json": {"stage": "explore", "attempt": 2, "feedback": {"error": "x", "details": []},
                               "independent_answer": "x=3", "output": {"paths": [path()]}},
            "explore-2.json": {"stage": "explore", "attempt": 2, "feedback": {"error": "x", "details": []},
                               "independent_answer": "x=3", "output": {"paths": [path("2*x=8", "x=4")]}},
            "narrate-1.json": {"stage": "narrate", "attempt": 1, "feedback": {"error": "x", "details": []},
                               "output": {**narrate_output(), "title": ""}},
            "narrate-2.json": {"stage": "narrate", "attempt": 2, "feedback": {}, "output": None},
            "illustrate-1.json": {"stage": "illustrate", "attempt": 1, "feedback": {}, "output": {}}}}
        found, _ = numbers(data_dir(self.root, {"run-good-0001": record("run-good-0001")}, refused))
        self.assertEqual((found["rejected_explore"], found["rejected_explore_pass_now"]), (2, 1))
        self.assertEqual((found["rejected_narrate"], found["rejected_narrate_pass_now"]), (2, 0))
        self.assertEqual(found["rejected_unreadable"], 1)

    def test_masked_messages_keep_no_formula_number_or_quoted_text(self):
        message = "s2: prose numbers ['12', '7'] are not in the problem; false formula $x^2=49$ (near 'f(x)') 값 3"
        self.assertEqual(bench.mask(message), "s#: prose numbers [..] are not in the problem; false formula $..$ #")
        self.assertEqual(bench.reason_key(message), "s#: prose numbers [..] are not in the problem")

    def test_compare_names_each_gate_that_is_worse(self):
        base = {"numbers": {"runs": 10, "verify_regressions": 0, "cautions_shown": 5, "formula_only_share": 10.0,
                            "drafts_now": 9, "cas_timeouts": 1, "rejected_explore_pass_now": 4,
                            "rejected_narrate_pass_now": 18},
                "offenders": {"verify_regressions": []}}
        same = json.loads(json.dumps(base))
        same["numbers"].update({"formula_only_share": 10.9, "cas_timeouts": 4, "rejected_explore_pass_now": 5})
        self.assertEqual(bench.compare(same, base), [])
        worse = {"numbers": {"runs": 10, "verify_regressions": 2, "cautions_shown": 0, "formula_only_share": 11.5,
                             "drafts_now": 8, "cas_timeouts": 5, "rejected_explore_pass_now": 2,
                             "rejected_narrate_pass_now": 17},
                 "offenders": {"verify_regressions": ["aaaaaaaa", "bbbbbbbb"], "drafts_lost": ["aaaaaaaa"]}}
        failures = bench.compare(worse, base)
        self.assertEqual([line.split(":")[0] for line in failures],
                         ["verify_regressions", "drafts_now", "cautions_shown", "rejected_explore_pass_now",
                          "rejected_narrate_pass_now", "formula_only_share"])  # cas_timeouts is not a gate
        self.assertIn("aaaaaaaa, bbbbbbbb", failures[0])

    def test_the_command_writes_a_baseline_and_exits_1_when_a_gate_is_worse(self):
        data = data_dir(self.root, {"run-good-0001": record("run-good-0001")})
        baseline = self.root / "bench" / "baseline.json"
        common = ["--data", str(data), "--baseline", str(baseline), "--workers", "1"]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(bench.main([*common, "--write-baseline"]), 0)
            self.assertEqual(bench.main(common), 0)  # the second time from the memo beside the baseline
            self.assertTrue(any((baseline.parent / "memo").rglob("*.json")))
            stored = json.loads(baseline.read_text())
            self.assertNotIn(CLAIM, baseline.read_text())
            stored["numbers"]["drafts_now"] += 1
            baseline.write_text(json.dumps(stored))
            self.assertEqual(bench.main(common), 1)
            self.assertIn("drafts_now: 1 < baseline 2", out.getvalue())
            stored["numbers"]["runs"] += 1
            baseline.write_text(json.dumps(stored))
            self.assertEqual(bench.main(common), 2)
        self.assertNotIn(CLAIM, out.getvalue())

    def test_a_memo_inside_the_repository_is_refused(self):
        data = data_dir(self.root, {})
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            bench.main(["--data", str(data), "--memo", str(bench.HERE / "memo")])


if __name__ == "__main__":
    unittest.main()
