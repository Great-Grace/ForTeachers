import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from run_records import runs_by_job


def _data(folder: Path, runs: list[tuple[str, str, dict]], jobs: list[tuple[str, str]]) -> Path:
    connection = sqlite3.connect(folder / "runs.sqlite3")
    connection.execute("CREATE TABLE runs (idempotency_key TEXT, result_json TEXT, created_at TEXT, finished_at TEXT)")
    connection.executemany("INSERT INTO runs VALUES (?, ?, ?, ?)",
                           [(key, json.dumps(result), finished, finished) for key, finished, result in runs])
    connection.commit()
    connection.close()
    connection = sqlite3.connect(folder / "app.sqlite3")
    connection.execute("CREATE TABLE jobs (id TEXT, worksheet TEXT)")
    connection.executemany("INSERT INTO jobs VALUES (?, ?)", jobs)
    connection.commit()
    connection.close()
    return folder


class RunsByJobTests(unittest.TestCase):
    def test_a_job_that_adopted_a_prepared_draft_finds_its_worksheets_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _data(Path(tmp), [("prepare:ws1:p1:aa", "2026-10-29T01", {"answer": "prepared"})], [("job1", "ws1")])
            self.assertEqual(runs_by_job(data)["job1"], {"answer": "prepared"})

    def test_a_job_keyed_run_wins_over_the_prepared_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _data(Path(tmp), [("prepare:ws1:p1:aa", "2026-10-29T01", {"answer": "prepared"}),
                                     ("job1:x", "2026-10-29T02", {"answer": "regenerated"})], [("job1", "ws1")])
            self.assertEqual(runs_by_job(data)["job1"], {"answer": "regenerated"})

    def test_the_latest_prepared_run_of_a_worksheet_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _data(Path(tmp), [("prepare:ws1:p1:bb", "2026-10-29T03", {"answer": "later"}),
                                     ("prepare:ws1:p1:aa", "2026-10-29T01", {"answer": "earlier"})], [("job1", "ws1")])
            self.assertEqual(runs_by_job(data)["job1"], {"answer": "later"})

    def test_a_job_of_another_worksheet_gets_no_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = _data(Path(tmp), [("prepare:ws1:p1:aa", "2026-10-29T01", {"answer": "prepared"})], [("job2", "ws2")])
            self.assertNotIn("job2", runs_by_job(data))


if __name__ == "__main__":
    unittest.main()
