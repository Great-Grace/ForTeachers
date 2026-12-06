"""SQLite persistence for generation requests and approved teacher preferences."""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from contracts import GenerationResult, canonical_json, text_field
from stage_records import validate_event
from store_feedback import (
    StoreConflictError as StoreConflictError,  # noqa: PLC0414 - explicit re-export
)
from store_feedback import StoreFeedback, _now, _version
from store_feedback import (
    StoreValidationError as StoreValidationError,  # noqa: PLC0414 - explicit re-export
)
from style_features import valid_rules

# Who made a policy version (ADR-012): the first snapshot, the style screen, a method choice on a solution,
# an approved inferred proposal, or a rollback
POLICY_SOURCES = frozenset({"initial", "settings", "method", "proposal", "rollback"})
EDITABLE_POLICY_KEYS = frozenset({"granularity", "emphasis", "raw_instructions", "move_preferences", "style_rules"})
GRANULARITIES = frozenset({"coarse", "normal", "fine"})


class RunStore(StoreFeedback):
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.db_path, timeout=30, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS policy_snapshots (
                teacher_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                policy_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                source_event_id TEXT,
                source_version INTEGER,
                source TEXT,
                PRIMARY KEY (teacher_id, version)
            );
            CREATE TABLE IF NOT EXISTS policy_heads (
                teacher_id TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                FOREIGN KEY (teacher_id, version) REFERENCES policy_snapshots(teacher_id, version)
            );
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                teacher_id TEXT NOT NULL,
                policy_version INTEGER NOT NULL,
                policy_snapshot_json TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'in_progress',
                result_json TEXT,
                created_at TEXT NOT NULL,
                finished_at TEXT,
                UNIQUE (teacher_id, idempotency_key),
                FOREIGN KEY (teacher_id, policy_version) REFERENCES policy_snapshots(teacher_id, version)
            );
            CREATE TABLE IF NOT EXISTS feedback (
                event_id TEXT PRIMARY KEY,
                teacher_id TEXT NOT NULL,
                generation_id TEXT NOT NULL,
                policy_version INTEGER NOT NULL,
                event_json TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'proposed',
                proposed_at TEXT NOT NULL,
                approved_at TEXT,
                applied_policy_version INTEGER,
                FOREIGN KEY (generation_id) REFERENCES runs(run_id),
                FOREIGN KEY (teacher_id, policy_version) REFERENCES policy_snapshots(teacher_id, version)
            );
            CREATE TABLE IF NOT EXISTS run_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                event_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (run_id) REFERENCES runs(run_id)
            );
        """)
        # Databases from before ADR-012 have no source column; older rows read their source from the other columns
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(policy_snapshots)")}
        if "source" not in columns:
            self._db.execute("ALTER TABLE policy_snapshots ADD COLUMN source TEXT")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.rollback()
                raise
            else:
                self._db.commit()

    def _snapshot(self, db: sqlite3.Connection, teacher_id: str, version: int) -> dict:
        row = db.execute("SELECT policy_json FROM policy_snapshots WHERE teacher_id = ? AND version = ?",
                         (teacher_id, version)).fetchone()
        if row is None:
            raise KeyError("Policy snapshot not found")
        return json.loads(row["policy_json"])

    def get_policy(self, teacher_id: str, initial: dict | None = None) -> dict:
        text_field(teacher_id, "teacher_id")
        with self._transaction() as db:
            head = db.execute("SELECT version FROM policy_heads WHERE teacher_id = ?", (teacher_id,)).fetchone()
            if head is not None:
                return self._snapshot(db, teacher_id, head["version"])
            if initial is not None and not isinstance(initial, dict):
                raise StoreValidationError("Initial policy must be an object")
            policy = {"teacher_id": teacher_id, "version": 1, "rules": [], "move_preferences": {},
                      "granularity": "normal", "raw_instructions": "", "must_use": [], "must_not_use": []}
            policy.update(initial or {})
            if policy["teacher_id"] != teacher_id:
                raise StoreValidationError("Initial policy belongs to another teacher")
            _version(policy["version"])
            if not isinstance(policy["rules"], list) or not isinstance(policy["move_preferences"], dict):
                raise StoreValidationError("Invalid initial policy rules or preferences")
            for move, score in policy["move_preferences"].items():
                text_field(move, "move")
                if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
                    raise StoreValidationError("Move preferences must be finite numbers")
            encoded = canonical_json(policy)
            db.execute("INSERT INTO policy_snapshots (teacher_id, version, policy_json, created_at, source) "
                       "VALUES (?, ?, ?, ?, 'initial')", (teacher_id, policy["version"], encoded, _now()))
            db.execute("INSERT INTO policy_heads (teacher_id, version) VALUES (?, ?)", (teacher_id, policy["version"]))
            return json.loads(encoded)

    def get_policy_snapshot(self, teacher_id: str, version: int) -> dict:
        with self._lock:
            return self._snapshot(self._db, teacher_id, _version(version))

    def save_initial_policy(self, teacher_id: str, initial: dict) -> dict:
        return self.get_policy(teacher_id, initial)

    def save_policy(self, teacher_id: str, expected_version: int, changes: dict, source: str) -> dict:
        """The style screen's save (ADR-012 §3): the head snapshot with only the keys in `changes` replaced, as one
        new version. The screen sends the version it showed; a head that moved since is a conflict, not a merge."""
        text_field(teacher_id, "teacher_id")
        _version(expected_version)
        if source not in POLICY_SOURCES:
            raise StoreValidationError(f"Policy source must be one of {sorted(POLICY_SOURCES)}")
        if not isinstance(changes, dict) or not changes.keys() <= EDITABLE_POLICY_KEYS:
            raise StoreValidationError(f"Policy changes may only set {sorted(EDITABLE_POLICY_KEYS)}")
        if "granularity" in changes and changes["granularity"] not in GRANULARITIES:
            raise StoreValidationError(f"granularity must be one of {sorted(GRANULARITIES)}")
        if "emphasis" in changes and (not isinstance(changes["emphasis"], list)
                                      or any(not isinstance(item, str) for item in changes["emphasis"])):
            raise StoreValidationError("emphasis must be a list of strings")
        if "raw_instructions" in changes and not isinstance(changes["raw_instructions"], str):
            raise StoreValidationError("raw_instructions must be a string")
        if "style_rules" in changes and changes["style_rules"] != valid_rules(changes["style_rules"]):
            raise StoreValidationError("style_rules holds only the rules style_features knows")
        if "move_preferences" in changes:
            if not isinstance(changes["move_preferences"], dict):
                raise StoreValidationError("move_preferences must be an object")
            for move, score in changes["move_preferences"].items():
                text_field(move, "move")
                if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
                    raise StoreValidationError("Move preferences must be finite numbers")
        with self._transaction() as db:
            head = db.execute("SELECT version FROM policy_heads WHERE teacher_id = ?", (teacher_id,)).fetchone()
            if head is None:
                raise KeyError("Teacher policy not found")
            if head["version"] != expected_version:
                raise StoreConflictError("Teacher policy changed before this update")
            policy = self._snapshot(db, teacher_id, head["version"])
            policy.update(json.loads(canonical_json(changes)))
            return self._advance_policy(db, teacher_id, head["version"], policy, source=source)

    def list_policy_versions(self, teacher_id: str) -> list[dict]:
        """[{version, created_at, source}] newest first; rows written before the source column read it from the
        other columns (a rollback names a source_version, an approved feedback its event)."""
        with self._lock:
            rows = self._db.execute("SELECT version, created_at, source, source_event_id, source_version FROM "
                                    "policy_snapshots WHERE teacher_id = ? ORDER BY version DESC", (teacher_id,)).fetchall()
        versions = []
        for row in rows:
            source = row["source"]
            if source is None:
                if row["source_version"] is not None:
                    source = "rollback"
                elif row["source_event_id"] is not None:
                    source = "method"
                else:
                    source = "initial" if row["version"] == 1 else "settings"
            versions.append({"version": row["version"], "created_at": row["created_at"], "source": source})
        return versions

    @staticmethod
    def _run(row: sqlite3.Row) -> dict:
        value = dict(row)
        value["policy_snapshot"] = json.loads(value.pop("policy_snapshot_json"))
        result_json = value.pop("result_json")
        value["result"] = GenerationResult(**json.loads(result_json)) if result_json is not None else None
        return value

    def begin_run(self, run_id: str, teacher_id: str, policy_version: int,
                  request_hash: str, idempotency_key: str) -> dict:
        for name, value in (("run_id", run_id), ("teacher_id", teacher_id), ("request_hash", request_hash),
                            ("idempotency_key", idempotency_key)):
            text_field(value, name)
        _version(policy_version)
        with self._transaction() as db:
            prior = db.execute("SELECT * FROM runs WHERE teacher_id = ? AND idempotency_key = ?",
                               (teacher_id, idempotency_key)).fetchone()
            if prior is not None:
                if prior["request_hash"] != request_hash:
                    raise StoreConflictError("Idempotency key was already used for a different request")
                return {**self._run(prior), "created": False}
            snapshot = self._snapshot(db, teacher_id, policy_version)
            if db.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone() is not None:
                raise StoreConflictError("Generation ID already exists")
            db.execute("""INSERT INTO runs
                (run_id, teacher_id, policy_version, policy_snapshot_json, request_hash, idempotency_key, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                       (run_id, teacher_id, policy_version, canonical_json(snapshot), request_hash, idempotency_key, _now()))
            return {**self._run(db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()), "created": True}

    def find_request(self, teacher_id: str, idempotency_key: str, request_hash: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE teacher_id = ? AND idempotency_key = ?",
                                   (teacher_id, idempotency_key)).fetchone()
            if row is None:
                return None
            if row["request_hash"] != request_hash:
                raise StoreConflictError("Idempotency key was already used for a different request")
            return {**self._run(row), "created": False}

    def save_result(self, result: GenerationResult) -> None:
        if not isinstance(result, GenerationResult):
            raise StoreValidationError("Expected a GenerationResult")
        encoded = canonical_json(result.to_dict())
        with self._transaction() as db:
            row = db.execute("SELECT * FROM runs WHERE run_id = ?", (result.generation_id,)).fetchone()
            if row is None:
                raise KeyError("Generation not found")
            if row["teacher_id"] != result.teacher_id or row["policy_version"] != result.policy_version:
                raise StoreValidationError("Result does not match the generation's teacher and policy")
            if row["result_json"] is not None:
                if row["result_json"] != encoded:
                    raise StoreConflictError("A finished generation cannot be overwritten")
                return
            db.execute("UPDATE runs SET result_json = ?, state = 'finished', finished_at = ? WHERE run_id = ?",
                       (encoded, _now(), result.generation_id))

    def get_result(self, run_id: str) -> GenerationResult | None:
        with self._lock:
            row = self._db.execute("SELECT result_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None or row["result_json"] is None:
                return None
            return GenerationResult(**json.loads(row["result_json"]))

    def add_event(self, run_id: str, event: dict) -> dict:
        forbidden = {"api_key", "authorization", "access_token", "refresh_token", "secret", "secrets",
                     "reasoning", "reasoning_content", "chain_of_thought", "hidden_reasoning", "raw_response"}

        def validate(value: object) -> None:
            if isinstance(value, dict):
                if any(key.lower() in forbidden for key in value):
                    raise StoreValidationError("Stage events cannot contain credentials or hidden reasoning")
                for item in value.values():
                    validate(item)
            elif isinstance(value, list):
                for item in value:
                    validate(item)

        if not isinstance(event, dict):
            raise StoreValidationError("Stage event must be an object")
        validate(event)
        try:
            validate_event(event)
        except ValueError as error:
            raise StoreValidationError("Invalid or unsafe stage event") from error
        if event.get("generation_id", run_id) != run_id:
            raise StoreValidationError("Stage event belongs to another run")
        encoded = canonical_json(event)
        with self._transaction() as db:
            if db.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone() is None:
                raise KeyError("Generation not found")
            created_at = _now()
            cursor = db.execute("INSERT INTO run_events (run_id, event_json, created_at) VALUES (?, ?, ?)",
                                (run_id, encoded, created_at))
            return {"sequence": cursor.lastrowid, "run_id": run_id, "event": json.loads(encoded), "created_at": created_at}

    def list_events(self, run_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM run_events WHERE run_id = ? ORDER BY sequence", (run_id,)).fetchall()
            return [{"sequence": row["sequence"], "run_id": row["run_id"], "event": json.loads(row["event_json"]),
                     "created_at": row["created_at"]} for row in rows]

    def delete_teacher(self, teacher_id: str) -> list[str]:
        text_field(teacher_id, "teacher_id")
        with self._transaction() as db:
            rows = db.execute("SELECT run_id FROM runs WHERE teacher_id = ?", (teacher_id,)).fetchall()
            run_ids = [row["run_id"] for row in rows]
            db.execute("DELETE FROM run_events WHERE run_id IN (SELECT run_id FROM runs WHERE teacher_id = ?)", (teacher_id,))
            db.execute("DELETE FROM feedback WHERE teacher_id = ?", (teacher_id,))
            db.execute("DELETE FROM runs WHERE teacher_id = ?", (teacher_id,))
            db.execute("DELETE FROM policy_heads WHERE teacher_id = ?", (teacher_id,))
            db.execute("DELETE FROM policy_snapshots WHERE teacher_id = ?", (teacher_id,))
            return run_ids
