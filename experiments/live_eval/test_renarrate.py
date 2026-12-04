"""renarrate rewrites an invented recording: the sentences go through today's stage, never a model call here.

Every example below is made up: one linear equation, one path, two steps. No recording of a real worksheet is used
or needed, and nothing the tool prints carries a problem's own words.
"""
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

import renarrate as tool
from method_names import ROUTINE_MOVE

TEXT = "방정식 $2x+1=7$의 해를 구하시오."
CLAIM = "상수항을 옮겨 정리한다."


def source(text=TEXT):
    return {"document_hash": hashlib.sha256(text.encode()).hexdigest(), "page": 1, "crop": [0, 0, 1, 1],
            "text_span": [0, len(text)], "image_ref": None}


def step(step_id, math, depends_on=()):
    return {"id": step_id, "move": ROUTINE_MOVE, "claim": CLAIM, "math": math, "depends_on": list(depends_on),
            "checks": [{"kind": "identity", "parameters": {}, "source_fact_ids": ["f1"]}],
            "standard": "PRIOR", "key": step_id == "s1", "role": "key" if step_id == "s1" else "compute"}


def path(first="2*x=6", last="x=3"):
    return {"id": "p1", "name": "이항", "moves": [ROUTINE_MOVE], "final_answer": last, "traps": [], "verified": False,
            "steps": [step("s1", first), step("s2", last, ["s1"])]}


def narration(steps=None):
    return {"title": "일차방정식", "concept": "등식의 양변에서 같은 수를 빼도 등식은 성립한다.", "mistakes": [],
            "check": "", "teacher_points": "", "summary": "상수항을 옮긴 뒤 계수로 나눈다.",
            "steps": steps if steps is not None else [
                {"source_step_id": "s1", "heading": "상수항 옮기기", "explanation": "미지수만 남기기 위해 양변에서 상수항을 뺀다."},
                {"source_step_id": "s2", "heading": "계수로 나누기", "explanation": "양변을 계수로 나눈다."}]}


def run_id(label):
    return f"run-{label}".replace(" ", "-") + "-0001"


def record(run, output=None, **changes):
    selected = path()
    output = narration() if output is None else output
    base = {
        "generation_id": run, "state": "draft_ready", "failure_code": None, "reason": None, "policy_version": 1,
        "teacher_id": "t1",
        "extracted": {"problem_type": "open", "goal": "해를 구한다", "unknowns": ["x"], "multiple_problems": False,
                      "audience": "h1s1",
                      "facts": [{"id": "f1", "key": "equation", "value": "2*x+1=7", "origin": "explicit_text",
                                 "evidence": "2x+1=7", "source": source()}]},
        "candidates": [selected], "selected_path": selected,
        "checks": [{"target": "s1", "kind": "identity", "status": "pass", "evidence": "0"},
                   {"target": "s2", "kind": "identity", "status": "pass", "evidence": "0"},
                   {"target": "p1", "kind": "independent_answer", "status": "pass", "evidence": "0"}],
        "narration": output["steps"],
        "document": {**{k: v for k, v in output.items() if k != "steps"}, "frame": "standard", "alternative": None},
        "illustration": None, "human_review_pending": [], "source": source(),
        "stage_artifacts": {f"{run}:crosscheck:3:aa": {"final_answer": "x=3"}, f"{run}:narrate:6:bb": output},
        "provenance": {"open_mode": True, "audience": "h1s1", "audience_focus": "h1s1",
                       "verification_level": "cross_checked", "provider_results": [], "profile": {"requested": None}},
    }
    return {**base, **changes}


def problem(number, subject=None, drafted=True, run=None):
    stored = {"id": f"q{number}", "number": number, "text": TEXT, "subject": subject, "depth": "auto"}
    if drafted:
        stored["solution"] = {"generationId": run or run_id(f"{subject or 'common'}-{number}"), "document": []}
    return stored


def data_dir(root: Path, problems, records, title="synthetic") -> Path:
    data = root / "data-synthetic"
    data.mkdir()
    with contextlib.closing(sqlite3.connect(data / "runs.sqlite3")) as db:
        db.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, result_json TEXT, created_at TEXT)")
        for index, (run, value) in enumerate(records.items()):
            db.execute("INSERT INTO runs VALUES (?, ?, ?)",
                       (run, None if value is None else json.dumps(value), f"2000-01-01T00:00:{index:02d}"))
        db.commit()
    with contextlib.closing(sqlite3.connect(data / "app.sqlite3")) as db:
        db.execute("CREATE TABLE worksheets (id TEXT, owner TEXT, document TEXT, upload_id TEXT)")
        sheet = {"title": title, "frame": "standard", "audience": "h1s1", "problems": problems}
        db.execute("INSERT INTO worksheets VALUES ('w1', 'u1', ?, NULL)", (json.dumps(sheet),))
        db.commit()
    return data


class StubProvider:
    """A live provider that answers with an invented output and records what it was asked for."""

    is_live = True
    is_dev = False
    PROVENANCE = "stub"

    def __init__(self):
        self.calls = 0
        self.recorded = {}

    def load(self, record):
        self.recorded = record

    def count_input_tokens(self, spec):
        return 1

    def invoke(self, spec):
        from contracts import ProviderResult
        self.calls += 1
        return ProviderResult(output=narration(), status="completed",
                              usage={"input_tokens": 1, "output_tokens": 1}, response_id="r1", model="stub",
                              latency_ms=1, provenance="stub", refused=False)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def sheet(self, *problems):
        return {"title": "synthetic", "frame": "standard", "audience": "h1s1", "problems": list(problems)}

    def test_a_problem_without_a_draft_is_replaced_by_the_next_higher_number(self):
        runs = {run_id("common-1"): record(run_id("common-1")), run_id("common-3"): record(run_id("common-3"))}
        sheet = self.sheet(problem("1"), problem("2", drafted=False), problem("3"))
        chosen = tool.choose(sheet, runs, [("공통", "2"), ("공통", "1")])
        self.assertEqual([item.label for item in chosen], ["공통 3번", "공통 1번"])  # set order, replacement in place
        self.assertEqual(chosen[0].note, "2 -> 3 (draft missing)")

    def test_without_a_higher_draft_the_highest_number_outside_the_set_is_used(self):
        runs = {run_id("common-1"): record(run_id("common-1")), run_id("common-3"): record(run_id("common-3"))}
        sheet = self.sheet(problem("1"), problem("3"), problem("4", drafted=False))
        chosen = tool.choose(sheet, runs, [("공통", "4")])
        self.assertEqual([item.label for item in chosen], ["공통 3번"])
        self.assertEqual(chosen[0].note, "4 -> 3 (draft missing)")

    def test_a_problem_with_a_solution_but_no_released_draft_is_replaced_too(self):
        failed = record(run_id("common-2"), state="failed", document={}, narration=[])
        runs = {run_id("common-1"): record(run_id("common-1")), run_id("common-2"): failed,
                run_id("common-3"): record(run_id("common-3"))}
        sheet = self.sheet(problem("1"), problem("2"), problem("3"))
        self.assertEqual([item.label for item in tool.choose(sheet, runs, [("공통", "2")])], ["공통 3번"])

    def test_a_subject_with_no_draft_at_all_is_left_out(self):
        sheet = self.sheet(problem("1"))
        self.assertEqual(tool.choose(sheet, {}, [("기하", "26")]), [])

    def test_problem_list_is_read_in_the_order_given(self):
        self.assertEqual(tool.parse_problems("공통 3, 확통 28, 기하_26"),
                         [("공통", "3"), ("확통", "28"), ("기하", "26")])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            tool.parse_problems("3번")


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "out"

    def data(self, problems=None, records=None):
        run = run_id("common-1")
        records = records if records is not None else {run: record(run)}
        return data_dir(self.root, problems or [problem("1", run=run)], records)

    def command(self, data, *extra, problems="공통 1", **kwargs):
        argv = ["--data", str(data), "--title", "synthetic", "--problems", problems, "--out", str(self.out), *extra]
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = tool.main(argv, **kwargs)
        return code, printed.getvalue()

    def test_a_live_run_without_a_cap_refuses_to_start(self):
        data = self.data()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as error:
            self.command(data, "--live")
        self.assertIn("--cap-usd", error.getvalue())
        self.assertFalse(self.out.exists())

    def test_the_cap_stops_the_run_before_the_first_paid_call(self):
        run = run_id("common-1")
        data = self.data([problem("1", run=run), problem("2", run=run_id("common-2"))],
                         {run: record(run), run_id("common-2"): record(run_id("common-2"))})
        stub = StubProvider()
        code, printed = self.command(data, "--live", "--cap-usd", "0.001", problems="공통 1,공통 2", provider=stub)
        summary = json.loads((self.out / "summary.json").read_text())
        self.assertEqual(code, 0)
        self.assertEqual(stub.calls, 0)  # the ledger refused the reservation, so the model was never called
        self.assertEqual(summary["per_problem"][0]["status"], "failed:budget_blocked")
        self.assertEqual(summary["per_problem"][1]["status"], "skipped:budget_blocked")
        self.assertEqual(summary["cost"]["remaining_micro_usd"] > 0, True)
        self.assertIn("rendered 0/2", printed)

    def test_a_replayed_problem_is_narrated_validated_and_rendered_for_free(self):
        data = self.data()
        code, printed = self.command(data, "--replay")
        summary = json.loads((self.out / "summary.json").read_text())
        render = (self.out / "render.txt").read_text()
        self.assertEqual(code, 0)
        self.assertEqual(summary["per_problem"][0]["status"], "draft")
        self.assertEqual(summary["per_problem"][0]["narrate_calls"], 1)
        self.assertEqual(summary["per_problem"][0]["cost_micro_usd"], 0)
        self.assertIn("differs: 공통 1번", printed)  # this worksheet's stored page is an empty stub
        self.assertIn("===== 공통 1번 =====", render)
        page = json.loads((self.out / "solutions.json").read_text())["공통 1번"]
        self.assertEqual(len([block for block in page["document"] if block["kind"] == "step"]), 2)
        self.assertIn("rendered 1/1", printed)

    def test_a_refused_explanation_is_reported_with_its_masked_reason(self):
        run = run_id("common-1")
        broken = narration(steps=[])  # the document shows none of the steps: today's check refuses it
        kept = record(run, stage_artifacts={f"{run}:narrate:6:bb": broken})  # released then; refused today
        data = self.data(records={run: kept})
        self.command(data, "--replay")
        summary = json.loads((self.out / "summary.json").read_text())
        found = summary["per_problem"][0]
        self.assertEqual(found["status"], "refused_today")
        self.assertTrue(found["refusal"])
        self.assertFalse(any(char.isdigit() for char in found["refusal"]))
        self.assertNotIn("방정식", json.dumps(summary, ensure_ascii=False))

    def test_the_render_is_written_in_given_order_not_worksheet_order(self):
        first, second = run_id("common-1"), run_id("common-2")
        data = self.data([problem("1", run=first), problem("2", run=second)],
                         {first: record(first), second: record(second)})
        self.command(data, "--replay", problems="공통 2,공통 1")
        order = [line for line in (self.out / "render.txt").read_text().splitlines() if line.startswith("===== ")]
        self.assertEqual(order, ["===== 공통 2번 =====", "===== 공통 1번 ====="])


class ComparisonTests(unittest.TestCase):
    def test_the_stored_page_is_read_and_differences_are_counted(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        stored = {"generationId": "g1", "summary": "요약", "finalAnswer": "x=3", "document": [
            {"id": "concept", "kind": "concept", "body": "양변에서 같은 수를 뺀다."},
            {"id": "s1", "kind": "step", "heading": "옮기기", "body": "상수항을 뺀다."}]}
        data = data_dir(Path(folder.name), [problem("1")], {})
        with contextlib.closing(sqlite3.connect(data / "app.sqlite3")) as db:
            sheet = json.loads(db.execute("SELECT document FROM worksheets").fetchone()[0])
            sheet["problems"][0]["solution"] = stored
            db.execute("UPDATE worksheets SET document = ?", (json.dumps(sheet),))
            db.commit()
        pages = tool.recorded_pages(data, "synthetic")
        self.assertEqual(list(pages), ["공통 1번"])
        self.assertIn("옮기기", pages["공통 1번"])
        same = tool.compare_pages({"공통 1번": pages["공통 1번"]}, pages)
        self.assertEqual((same["same"], same["differ"], same["absent"]), (1, [], []))
        other = pages["공통 1번"]
        twice = tool.compare_pages({"공통 1번": other + "[8] 답\n"}, pages)
        self.assertEqual(twice["same"], 0)
        self.assertEqual(twice["differ"][0]["lines_added"], 1)
        missing = tool.compare_pages({"공통 9번": "x"}, pages)
        self.assertEqual(missing["absent"], ["공통 9번"])


class ResumeTests(unittest.TestCase):
    """The tool must go through the pipeline's resume path, not around it."""

    def test_the_recorded_solution_is_taken_from_the_kept_state_not_solved_again(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run = run_id("common-1")
        data = data_dir(Path(folder.name), [problem("1", run=run)], {run: record(run)})
        out = Path(folder.name) / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            tool.main(["--data", str(data), "--title", "synthetic", "--problems", "공통 1", "--out", str(out)])
        with contextlib.closing(sqlite3.connect(out / "data" / "runs.sqlite3")) as db:
            rows = [json.loads(raw) for (raw,) in db.execute("SELECT result_json FROM runs")]
        mine = next(row for row in rows if row.get("generation_id") and row["provenance"].get("resumed_from"))
        self.assertEqual(mine["provenance"]["resumed_from"], run)
        self.assertEqual(mine["selected_path"]["id"], "p1")
        stages = [item["stage"] for item in mine["stage_records"]]
        self.assertNotIn("explore", stages)  # nothing was solved again
        self.assertNotIn("extract", stages)
        self.assertEqual(stages.count("narrate"), 1)
        self.assertEqual(mine["state"], "draft_ready")


class RestoreTests(unittest.TestCase):
    def test_paths_reports_and_level_come_back_from_the_recording(self):
        record_ = record("g1")
        facts, explored = tool.restore(record_)
        self.assertEqual(facts.problem_type, "open")
        self.assertEqual([item.id for item in explored.paths], ["p1"])
        self.assertEqual([item.id for item in explored.eligible], ["p1"])
        self.assertEqual(explored.levels["p1"], "cross_checked")
        self.assertTrue(explored.open_mode)
        self.assertEqual(len(explored.reports), 3)

    def test_a_second_path_that_fails_a_check_is_not_eligible(self):
        other = {**path(), "id": "p2", "final_answer": "x=4",
                 "steps": [step("s1", "2*x=8"), step("s2", "x=4", ["s1"])]}
        record_ = record("g1", candidates=[path(), other],
                         checks=[{"target": "s2", "kind": "identity", "status": "fail", "evidence": "0"},
                                 {"target": "s1", "kind": "identity", "status": "pass", "evidence": "0"}])
        _facts, explored = tool.restore(record_)
        self.assertEqual([item.id for item in explored.eligible], ["p1"])
        self.assertEqual(sorted(explored.levels), ["p1"])

    def test_the_recorded_selection_is_never_dropped_by_its_own_failing_check(self):
        # Re-verification is not this tool's job: the recording's selection stands even if a check would fail today.
        record_ = record("g1", checks=[{"target": "s1", "kind": "identity", "status": "fail", "evidence": "0"}])
        _facts, explored = tool.restore(record_)
        self.assertEqual([item.id for item in explored.eligible], ["p1"])

    def test_the_narrate_output_comes_from_the_latest_artifact(self):
        record_ = record("g1", stage_artifacts={"g1:narrate:6:bb": {"title": "old"},
                                                "g1:narrate:9:cc": {"title": "new"}})
        self.assertEqual(tool.narrate_output(record_)["title"], "new")

    def test_an_ordinary_draft_counts_and_a_fallback_does_not(self):
        self.assertTrue(tool.has_draft(record("g1")))
        self.assertFalse(tool.has_draft(record("g1", document={})))
        self.assertFalse(tool.has_draft(record("g1", state="failed")))
        self.assertFalse(tool.has_draft(None))


class ProviderTests(unittest.TestCase):
    """Parent check (2026-11-19): a --live run answered narrate from the recording and its replay misses held the cap."""

    class Spec:
        def __init__(self, stage):
            self.stage = stage

    class Inner:
        model = "claude-sonnet-5-5"

        def __init__(self):
            self.stages = []

        def invoke(self, spec):
            self.stages.append(spec.stage)
            return "live"

    def test_live_mode_sends_the_explanation_to_the_model_and_replays_the_drawing(self):
        inner = self.Inner()
        provider = tool.StageProvider(inner)
        provider.load(record("g1", illustration={"points": [], "auto_fixed": ["x"]}))
        self.assertEqual(provider.invoke(self.Spec("narrate")), "live")
        drawing = provider.invoke(self.Spec("illustrate")).output
        self.assertEqual(inner.stages, ["narrate"])
        self.assertNotIn("auto_fixed", drawing)  # server bookkeeping the stage schema refuses

    def test_a_replay_miss_is_refused_so_the_reservation_is_released(self):
        from providers import ProviderError
        provider = tool.StageProvider(self.Inner())
        provider.load(record("g1"))
        with self.assertRaises(ProviderError) as caught:
            provider.invoke(self.Spec("illustrate"))
        self.assertTrue(caught.exception.refused)


if __name__ == "__main__":
    unittest.main()
