"""Version history: pruning keeps the latest versions and every approval; the list never reads documents."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from server.database import Database
from server.testing import ControlledGenerator, RunningServer, draft, terminal
from server.worksheets import KEPT_VERSIONS


class VersionPruningTests(unittest.TestCase):
    def setUp(self):
        self.generator = ControlledGenerator()
        self.generator.release.set()
        self.running = RunningServer(self.generator)
        self.addCleanup(self.running.close)
        self.browser = self.running.browser

    def versions(self, worksheet: dict) -> list[dict]:
        response = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions")
        self.assertEqual(response.status, 200, response.data)
        return response.data["versions"]

    def test_the_history_keeps_the_latest_versions_and_every_approval(self):
        # Given: a worksheet whose one problem is approved early, then saved many more times
        worksheet = self.browser.source(self.browser.worksheet(), b"1. x=2")
        worksheet["problems"][0]["confirmed"] = True
        worksheet = self.browser.patch(worksheet).data
        worksheet["problems"][0]["solution"] = {**draft().model_dump(mode="json"), "status": "approved"}
        approved = self.browser.patch(worksheet)
        self.assertEqual(approved.status, 200, approved.data)
        worksheet = approved.data
        approval_point = worksheet["revision"]
        for index in range(KEPT_VERSIONS + 5):
            worksheet["title"] = f"제목 {index}"
            worksheet = self.browser.patch(worksheet).data
        # When
        versions = self.versions(worksheet)
        # Then: the latest KEPT_VERSIONS and the approval remain, as summaries; older plain saves are gone
        latest = worksheet["revision"]
        self.assertEqual([v["revision"] for v in versions],
                         list(range(latest, latest - KEPT_VERSIONS, -1)) + [approval_point])
        self.assertEqual(set(versions[0]), {"revision", "updatedAt", "problemCount", "approvedCount"})
        self.assertEqual((versions[-1]["approvedCount"], versions[-1]["problemCount"]), (1, 1))
        self.assertEqual(self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{approval_point}").status, 200)
        self.assertEqual(self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/1").status, 404)
        self.assertEqual(self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{approval_point + 1}").status, 404)

    def test_a_save_from_before_a_long_job_is_still_rebased_on_its_drafts(self):
        # Given: more problems than versions are kept, confirmed, and the screen at the revision the job starts from
        count = KEPT_VERSIONS + 5
        worksheet = self.browser.source(self.browser.worksheet(), "\n".join(f"{i}. x={i}" for i in range(1, count + 1)).encode())
        self.assertEqual(len(worksheet["problems"]), count)
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        screen = self.browser.patch(worksheet).data
        response = self.browser.request("POST", f"/api/worksheets/{screen['id']}/generate",
                                        {"revision": screen["revision"], "problemIds": [p["id"] for p in screen["problems"]]})
        self.assertEqual(response.status, 202, response.data)
        stream = self.browser.events(response.data["jobId"])
        self.addCleanup(stream.close)
        self.assertEqual(terminal(stream)[-1]["state"], "completed")
        # When: the teacher renames the worksheet from that screen, after every draft arrived
        screen["title"] = "제목만 바꿈"
        saved = self.browser.patch(screen)
        # Then: the save is rebased on the drafts (the job's start version was kept), not refused
        self.assertEqual(saved.status, 200, saved.data)
        self.assertEqual(saved.data["title"], "제목만 바꿈")
        self.assertTrue(all(p["solution"] for p in saved.data["problems"]))
        self.assertLessEqual(len(self.versions(saved.data)), KEPT_VERSIONS + 3)

    def test_a_job_lists_its_start_and_end_not_every_draft(self):
        # QA 2026-11-24: one 46-problem run left 73 versions, one per draft, and the teacher's saves fell out
        worksheet = self.browser.source(self.browser.worksheet(), "\n".join(f"{i}. x={i}" for i in range(1, 11)).encode())
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        worksheet["title"] = "내 저장"
        screen = self.browser.patch(worksheet).data
        before = [v["revision"] for v in self.versions(screen)]
        response = self.browser.request("POST", f"/api/worksheets/{screen['id']}/generate",
                                        {"revision": screen["revision"], "problemIds": [p["id"] for p in screen["problems"]]})
        stream = self.browser.events(response.data["jobId"])
        self.addCleanup(stream.close)
        self.assertEqual(terminal(stream)[-1]["state"], "completed")
        latest = self.browser.request("GET", f"/api/worksheets/{screen['id']}").data
        after = [v["revision"] for v in self.versions(latest)]
        # the teacher's versions stay, the job adds only its end (its start is the teacher's last save, pinned)
        self.assertEqual(after, [latest["revision"], *before])
        # a draft step is still there for a screen that holds it, just not listed
        self.assertEqual(self.browser.request(
            "GET", f"/api/worksheets/{screen['id']}/versions/{latest['revision'] - 1}").status, 200)


class VersionMigrationTests(unittest.TestCase):
    def test_an_older_database_gets_its_version_summaries_and_approval_pins(self):
        # Given: a database made before the summary columns, with two versions where the second approves a problem
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "app.sqlite3"
            raw = sqlite3.connect(path)
            raw.executescript("""
                CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, salt BLOB NOT NULL, password BLOB NOT NULL);
                CREATE TABLE worksheets (id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id),
                                         document TEXT NOT NULL, upload_id TEXT);
                CREATE TABLE worksheet_versions (owner TEXT NOT NULL REFERENCES users(id),
                    worksheet TEXT NOT NULL REFERENCES worksheets(id), revision INTEGER NOT NULL,
                    document TEXT NOT NULL, PRIMARY KEY(worksheet, revision));
                INSERT INTO users VALUES ('u', 'u@example.com', x'00', x'00');
                INSERT INTO worksheets VALUES ('w', 'u', '{}', NULL);
                INSERT INTO worksheet_versions VALUES ('u', 'w', 1,
                    '{"updatedAt": "2026-11-01T00:00:00Z", "problems": [{"id": "p", "solution": {"status": "draft"}}]}');
                INSERT INTO worksheet_versions VALUES ('u', 'w', 2,
                    '{"updatedAt": "2026-11-02T00:00:00Z", "problems": [{"id": "p", "solution": {"status": "approved"}}]}');
            """)
            raw.close()
            # When
            db = Database(path)
            self.addCleanup(db.close)
            rows = db.connection.execute("SELECT revision, updated_at, problem_count, approved_count, pinned "
                                         "FROM worksheet_versions ORDER BY revision").fetchall()
            # Then
            self.assertEqual([tuple(row) for row in rows],
                             [(1, "2026-11-01T00:00:00Z", 1, 0, 0), (2, "2026-11-02T00:00:00Z", 1, 1, 1)])


if __name__ == "__main__":
    unittest.main()
