"""record_fixtures.py --replace / --retire keep an existing fixture file intact except for the keys it targets."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import record_fixtures
from record_fixtures import fixture_key, replace_in_file


def _record(case_id: str, frame: str = "standard", audience: str = "auto", marker: str = "new") -> dict:
    return {"id": case_id, "frame": frame, "audience": audience, "text": marker, "kind": "k", "oracle": "o",
            "outputs": {"extract": [{"marker": marker}], "explore": [{}], "narrate": [{}]}}


def _fixture(case_id: str, frame: str = "standard", audience: str = "auto", superseded: str | None = None) -> dict:
    record = _record(case_id, frame, audience, marker="old")
    if superseded:
        record["superseded"] = superseded
    return record


def _write(folder: Path, name: str, records: list[dict]) -> Path:
    path = folder / name
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")
    return path


def _lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _data(folder: Path, rows: list[tuple[str, dict]]) -> Path:
    """A minimal server data folder holding one run per (idempotency key, result) pair, like a paid run leaves it."""
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "runs.sqlite3")
    connection.execute("CREATE TABLE runs (idempotency_key TEXT, result_json TEXT, created_at TEXT, finished_at TEXT)")
    connection.executemany("INSERT INTO runs VALUES (?, ?, ?, ?)",
                           [(key, json.dumps(result), "2026-10-29", "2026-10-29") for key, result in rows])
    connection.commit()
    connection.close()
    return folder


def _run(stage_artifacts: dict) -> dict:
    return {"state": "draft_ready", "generation_id": "gen1", "stage_artifacts": stage_artifacts}


def _stages(marker: str) -> dict:
    return {f"gen1:{stage}:0:h1": {"output": {"marker": marker}} for stage in ("extract", "explore", "narrate")}


class ReplaceInFileTests(unittest.TestCase):
    def test_untouched_keys_keep_their_line_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = _write(folder, "f.jsonl", [_fixture("a"), _fixture("b"), _fixture("c")])
            before = _lines(path)
            report = replace_in_file(path, [_record("b"), _record("c", marker="x")], frozenset())
            self.assertEqual(_lines(path), before)
            self.assertEqual(report["replaced"], [])
            self.assertEqual(report["refused"], ["b:standard:auto", "c:standard:auto"])

    def test_a_superseded_key_is_overwritten_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(Path(tmp), "f.jsonl", [_fixture("a"), _fixture("b", superseded="old flow"), _fixture("c")])
            report = replace_in_file(path, [_record("b", marker="fresh")], frozenset())
            self.assertEqual(report["replaced"], ["b:standard:auto"])
            lines = _lines(path)
            self.assertEqual([json.loads(line)["id"] for line in lines], ["a", "b", "c"])
            replaced = json.loads(lines[1])
            self.assertEqual(replaced["text"], "fresh")
            self.assertNotIn("superseded", replaced)
            self.assertEqual(json.loads(lines[0]), _fixture("a"))

    def test_only_the_superseded_key_is_swapped_when_a_fresh_run_covers_several_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(Path(tmp), "f.jsonl", [_fixture("a", superseded="old"), _fixture("b")])
            report = replace_in_file(path, [_record("a", marker="fresh"), _record("b", marker="fresh")], frozenset())
            self.assertEqual(report["replaced"], ["a:standard:auto"])
            self.assertEqual(report["refused"], ["b:standard:auto"])
            self.assertEqual(json.loads(_lines(path)[1]), _fixture("b"))

    def test_retire_drops_the_key_and_leaves_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(Path(tmp), "f.jsonl", [_fixture("a"), _fixture("b", superseded="old"), _fixture("c")])
            report = replace_in_file(path, [], frozenset({("b", "standard", "auto")}))
            self.assertEqual(report["retired"], ["b:standard:auto"])
            self.assertEqual([json.loads(line)["id"] for line in _lines(path)], ["a", "c"])

    def test_a_key_absent_from_the_file_leaves_the_file_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(Path(tmp), "f.jsonl", [_fixture("a", superseded="old"), _fixture("b")])
            before = path.read_bytes()
            report = replace_in_file(path, [_record("zzz")], frozenset())
            self.assertEqual(report["absent"], ["zzz:standard:auto"])
            self.assertEqual(path.read_bytes(), before)

    def test_a_key_absent_from_the_file_is_never_appended_when_nothing_else_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(Path(tmp), "f.jsonl", [_fixture("a")])
            self.assertEqual(path.read_text(encoding="utf-8"), json.dumps(_fixture("a"), ensure_ascii=False) + "\n")
            replace_in_file(path, [_record("nope", frame="standard", audience="m3s1")], frozenset())
            self.assertEqual(_lines(path), [json.dumps(_fixture("a"), ensure_ascii=False)])

    def test_frame_and_audience_are_part_of_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write(Path(tmp), "f.jsonl", [_fixture("a", audience="common1", superseded="old")])
            report = replace_in_file(path, [_record("a", audience="auto")], frozenset())
            self.assertEqual(report["replaced"], [])
            self.assertEqual(report["absent"], ["a:standard:auto"])
            self.assertEqual(json.loads(_lines(path)[0])["text"], "old")


class CliTests(unittest.TestCase):
    def _args(self, data: Path, results: Path, cases: Path, out: Path, *extra: str) -> None:
        argv = ["record_fixtures.py", "--data", str(data), "--results", str(results), "--cases", str(cases),
                "--out", str(out), *extra]
        previous = sys.argv
        sys.argv = argv
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                record_fixtures.main()
        finally:
            sys.argv = previous

    def test_plain_mode_still_overwrites_the_whole_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = _data(folder / "data", [("job1:x", _run(_stages("fresh")))])
            results = folder / "standard.jsonl"
            results.write_text(json.dumps({"id": "a", "frame": "standard", "audience": "m3s1", "state": "completed",
                                           "jobId": "job1"}) + "\n", encoding="utf-8")
            cases = folder / "cases.json"
            cases.write_text(json.dumps([{"id": "a", "text": "t", "kind": "k", "oracle": "o"}]), encoding="utf-8")
            out = _write(folder, "f.jsonl", [_fixture("b"), _fixture("c")])
            self._args(data, results, cases, out)
            records = [json.loads(line) for line in _lines(out)]
            self.assertEqual([fixture_key(record) for record in records], [("a", "standard", "m3s1")])
            self.assertEqual(records[0]["text"], "t")

    def test_replace_mode_swaps_only_the_superseded_key_and_never_appends(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = _data(folder / "data", [("job1:x", _run(_stages("fresh")))])
            results = folder / "standard.jsonl"
            results.write_text("\n".join(json.dumps(row) for row in [
                {"id": "a", "frame": "standard", "audience": "m3s1", "state": "completed", "jobId": "job1"},
                {"id": "b", "frame": "standard", "audience": "auto", "state": "completed", "jobId": "job1"},
                {"id": "zzz", "frame": "standard", "audience": "auto", "state": "completed", "jobId": "job1"},
            ]) + "\n", encoding="utf-8")
            cases = folder / "cases.json"
            cases.write_text(json.dumps([{"id": case_id, "text": case_id, "kind": "k", "oracle": "o"}
                                         for case_id in ("a", "b", "zzz")]), encoding="utf-8")
            out = _write(folder, "f.jsonl", [_fixture("a", audience="m3s1", superseded="old flow"),
                                             _fixture("b"), _fixture("c", superseded="old flow")])
            self._args(data, results, cases, out, "--replace", "--retire", "c:standard:auto")
            records = [json.loads(line) for line in _lines(out)]
            self.assertEqual([fixture_key(record) for record in records],
                             [("a", "standard", "m3s1"), ("b", "standard", "auto")])
            self.assertEqual(records[0]["outputs"]["extract"][0]["output"], _stages("fresh")["gen1:extract:0:h1"]["output"])
            self.assertNotIn("superseded", records[0])
            self.assertEqual(records[1], _fixture("b"))


class KeyParsingTests(unittest.TestCase):
    def test_a_bad_retire_key_is_rejected(self):
        with self.assertRaises(ValueError):
            record_fixtures.parse_key("a:b")
        with self.assertRaises(ValueError):
            record_fixtures.parse_key("a::c")

    def test_a_good_key_round_trips(self):
        self.assertEqual(record_fixtures.parse_key("mid-E1:standard:auto"), ("mid-E1", "standard", "auto"))


if __name__ == "__main__":
    unittest.main()
