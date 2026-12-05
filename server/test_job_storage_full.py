"""A job whose storage fills up mid-run still ends, and says why (route comparison, 2026-12-05).

vtx-H looked like a deadlock: crosscheck and explore were answered, no `after_stage` followed, the job stayed
`running` for 40 minutes with the server idle. The server log showed `sqlite3.OperationalError: database or disk is
full`: the run's own event write failed, then every write of the job's progress and of its end failed too, so the
job's last stored state stayed `running` and nobody was told it had ended. Here the disk fills while a problem is
being made, the same way.
"""

import sqlite3
import threading
import unittest
from contextlib import contextmanager

from server.jobs import STORAGE_FULL
from server.testing import ControlledGenerator, RunningServer, terminal

FULL = "database or disk is full"


class FillsTheDisk(ControlledGenerator):
    """Making the problem fills the disk; the engine's run store is the first to fail, as it was."""

    def __init__(self, full: threading.Event):
        super().__init__()
        self.full = full

    def generate(self, user, request):
        self.started.set()
        if request.problem.text == "fills the disk":
            self.full.set()
            raise sqlite3.OperationalError(FULL)
        return super().generate(user, request)


class StorageFullTests(unittest.TestCase):
    def setUp(self):
        self.full = threading.Event()
        self.generator = FillsTheDisk(self.full)
        self.generator.release.set()
        self.running = RunningServer(self.generator)
        self.addCleanup(self.running.close)
        self.browser = self.running.browser
        database = self.running.app.db
        real = database.transaction

        @contextmanager
        def transaction():
            # SQLite reports a full disk when the transaction commits; nothing of it is kept.
            with real() as connection:
                yield connection
                if self.full.is_set():
                    raise sqlite3.OperationalError(FULL)

        database.transaction = transaction

    def ready(self, body: bytes) -> dict:
        worksheet = self.browser.source(self.browser.worksheet(), body)
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        return self.browser.patch(worksheet).data

    def start(self, worksheet: dict):
        return self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                    {"revision": worksheet["revision"],
                                     "problemIds": [p["id"] for p in worksheet["problems"]]})

    def test_a_job_whose_disk_fills_ends_failed_and_says_so(self):
        # Given: making the only problem fills the disk
        worksheet = self.ready(b"fills the disk")
        started = self.start(worksheet)
        self.assertEqual(started.status, 202, started.data)
        identifier = started.data["jobId"]
        # When
        stream = self.browser.events(identifier)
        try:
            events = terminal(stream)
        finally:
            stream.close()
        # Then: the screen hears the end, with the reason, though it could not be stored
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual(events[-1]["message"], STORAGE_FULL)
        job = self.browser.request("GET", f"/api/jobs/{identifier}").data
        self.assertEqual(job["state"], "failed")
        self.assertEqual(job["message"], STORAGE_FULL)

    def test_once_there_is_space_the_job_is_stored_ended_and_the_sheet_can_be_made_again(self):
        # Given: a job ended while the disk was full
        worksheet = self.ready(b"fills the disk")
        identifier = self.start(worksheet).data["jobId"]
        stream = self.browser.events(identifier)
        try:
            terminal(stream)
        finally:
            stream.close()
        # When: space is freed and the teacher makes the sheet again
        self.full.clear()
        worksheet = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        again = self.start(worksheet)
        # Then: the ended job no longer holds the worksheet, and its end is what is stored
        self.assertEqual(again.status, 202, again.data)
        with self.running.app.db.lock:
            row = self.running.app.db.connection.execute("SELECT document FROM jobs WHERE id=?",
                                                         (identifier,)).fetchone()
        self.assertIn('"state":"failed"', row["document"])


if __name__ == "__main__":
    unittest.main()
