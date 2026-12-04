"""Private SQLite storage and serialized transactions."""

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# What the history list shows for a version, stored beside the document so listing never reads documents; pinned
# versions (approval points, a job's start and end) outlive the pruning of old ones.
VERSION_COLUMNS = (
    ("updated_at", "TEXT NOT NULL DEFAULT ''"),
    ("problem_count", "INTEGER NOT NULL DEFAULT 0"),
    ("approved_count", "INTEGER NOT NULL DEFAULT 0"),
    ("pinned", "INTEGER NOT NULL DEFAULT 0"),
)


def version_summary(document: str) -> tuple[str, int, frozenset[str]]:
    """(updatedAt, number of problems, ids of the approved problems) of a stored worksheet document."""
    doc = json.loads(document)
    problems = doc.get("problems", [])
    approved = frozenset(p["id"] for p in problems if (p.get("solution") or {}).get("status") == "approved")
    return doc.get("updatedAt", ""), len(problems), approved


class Database:
    """Own one connection; mutations are serialized under the transaction lock."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.parent.chmod(0o700)
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        path.chmod(0o600)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL,
                salt BLOB NOT NULL, password BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS worksheets (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id),
                document TEXT NOT NULL, upload_id TEXT
            );
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY, worksheet TEXT NOT NULL REFERENCES worksheets(id),
                mime TEXT NOT NULL, original BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pages (
                upload_id TEXT NOT NULL REFERENCES uploads(id),
                number INTEGER NOT NULL, png BLOB NOT NULL,
                PRIMARY KEY(upload_id, number)
            );
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id),
                worksheet TEXT NOT NULL REFERENCES worksheets(id),
                document TEXT NOT NULL, expected_revision INTEGER NOT NULL,
                inputs TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS worksheet_versions (
                owner TEXT NOT NULL REFERENCES users(id),
                worksheet TEXT NOT NULL REFERENCES worksheets(id),
                revision INTEGER NOT NULL,
                document TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT '',
                problem_count INTEGER NOT NULL DEFAULT 0,
                approved_count INTEGER NOT NULL DEFAULT 0,
                pinned INTEGER NOT NULL DEFAULT 0,
                job_step INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(worksheet, revision)
            );
            CREATE TABLE IF NOT EXISTS generation_cache (
                owner TEXT NOT NULL REFERENCES users(id), key TEXT NOT NULL,
                worksheet TEXT NOT NULL, problem TEXT NOT NULL, solution TEXT NOT NULL,
                PRIMARY KEY(owner, key)
            );
            CREATE TABLE IF NOT EXISTS transcription_cache (
                owner TEXT NOT NULL REFERENCES users(id), key TEXT NOT NULL,
                worksheet TEXT NOT NULL, problems TEXT NOT NULL,
                PRIMARY KEY(owner, key)
            );
            CREATE TABLE IF NOT EXISTS feedback_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL REFERENCES users(id),
                worksheet TEXT NOT NULL, problem TEXT NOT NULL,
                generation_id TEXT, policy_version INTEGER,
                kind TEXT NOT NULL, payload TEXT NOT NULL, at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS style_dismissals (
                owner TEXT NOT NULL REFERENCES users(id), proposal TEXT NOT NULL,
                PRIMARY KEY(owner, proposal)
            );
            CREATE INDEX IF NOT EXISTS feedback_events_owner ON feedback_events(owner, at);
            CREATE INDEX IF NOT EXISTS worksheets_owner ON worksheets(owner);
            CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner);
            CREATE INDEX IF NOT EXISTS worksheet_versions_owner ON worksheet_versions(owner);
            CREATE INDEX IF NOT EXISTS uploads_worksheet ON uploads(worksheet);
            CREATE INDEX IF NOT EXISTS jobs_worksheet ON jobs(worksheet);
        """)
        self._summarize_versions()
        self._mark_job_steps()

    def _mark_job_steps(self) -> None:
        """A database from before job steps were marked gets the column; its old versions all count as the
        teacher's (nothing is recomputed, so no pin is lost)."""
        present = {row["name"] for row in self.connection.execute("PRAGMA table_info(worksheet_versions)")}
        if "job_step" not in present:
            with self.transaction() as db:
                db.execute("ALTER TABLE worksheet_versions ADD COLUMN job_step INTEGER NOT NULL DEFAULT 0")

    def _summarize_versions(self) -> None:
        """A database from before the history list had its own columns gets them, filled from the stored documents;
        the version in which a problem was first approved is pinned, like every approval recorded since."""
        present = {row["name"] for row in self.connection.execute("PRAGMA table_info(worksheet_versions)")}
        missing = [(name, ddl) for name, ddl in VERSION_COLUMNS if name not in present]
        if not missing:
            return
        with self.transaction() as db:
            for name, ddl in missing:
                db.execute(f"ALTER TABLE worksheet_versions ADD COLUMN {name} {ddl}")
            rows = db.execute("SELECT worksheet, revision, document FROM worksheet_versions "
                              "ORDER BY worksheet, revision").fetchall()
            approved_before: dict[str, frozenset[str]] = {}
            for row in rows:
                updated_at, count, approved = version_summary(row["document"])
                pinned = int(bool(approved - approved_before.get(row["worksheet"], frozenset())))
                approved_before[row["worksheet"]] = approved
                db.execute("UPDATE worksheet_versions SET updated_at=?, problem_count=?, approved_count=?, pinned=? "
                           "WHERE worksheet=? AND revision=?",
                           (updated_at, count, len(approved), pinned, row["worksheet"], row["revision"]))

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
            except BaseException:
                self.connection.rollback()
                raise
            else:
                self.connection.commit()

    def close(self) -> None:
        with self.lock:
            self.connection.close()
