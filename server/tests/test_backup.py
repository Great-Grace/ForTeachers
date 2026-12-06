"""Backup and restore against a running server's data directory."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from server.backup import create, restore
from server.testing import RunningServer


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.stopped = False
        self.addCleanup(lambda: self.running.temporary.cleanup() if self.stopped else self.running.close())
        self.browser = self.running.browser
        self.target = tempfile.TemporaryDirectory(prefix="forteachers-backup-")
        self.addCleanup(self.target.cleanup)

    def test_snapshot_while_running_then_restore_after_changes(self):
        # Given: a saved worksheet and a snapshot taken while the server runs
        worksheet = self.browser.source(self.browser.worksheet(), b"x-2=0")
        snapshot = create(self.running.config.data_path, Path(self.target.name))
        # When: the worksheet changes after the snapshot, then the snapshot is restored
        changed = self.browser.patch({**worksheet, "title": "바뀐 제목"}).data
        self.assertEqual(changed["title"], "바뀐 제목")
        self.stop()
        restore(snapshot, self.running.config.data_path)
        # Then: the restored database holds the worksheet again and passes the integrity check
        with sqlite3.connect(self.running.config.data_path / "app.sqlite3") as restored:
            ids = [(row[0], json.loads(row[1])["title"]) for row in restored.execute("SELECT id, document FROM worksheets")]
            verdict = restored.execute("PRAGMA integrity_check").fetchone()[0]
        self.assertEqual(ids, [(worksheet["id"], worksheet["title"])])
        self.assertEqual(verdict, "ok")

    def stop(self):
        """Stop serving but keep the data directory, as an operator would before a restore."""
        self.running.server.shutdown()
        self.running.server.server_close()
        self.running.thread.join(5)
        self.running.app.close()
        self.stopped = True

    def test_snapshot_files_are_private(self):
        # Given / When
        snapshot = create(self.running.config.data_path, Path(self.target.name))
        # Then
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o700)
        self.assertTrue(all(path.stat().st_mode & 0o077 == 0 for path in snapshot.rglob("*")))


if __name__ == "__main__":
    unittest.main()
