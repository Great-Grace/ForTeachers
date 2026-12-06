"""Existing feedback and policy transitions extracted from RunStore."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from threading import RLock

from contracts import canonical_json, text_field


class StoreConflictError(ValueError):
    """An idempotency key, saved result, or policy version conflicts."""


class StoreValidationError(ValueError):
    """An operation cannot be applied to the referenced stored data."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _version(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise StoreValidationError("policy_version must be a positive integer")
    return value


class StoreFeedback:
    _db: sqlite3.Connection
    _lock: RLock
    _transaction: Callable[[], AbstractContextManager[sqlite3.Connection]]
    _snapshot: Callable[[sqlite3.Connection, str, int], dict]

    @staticmethod
    def _feedback(row: sqlite3.Row) -> dict:
        event = json.loads(row["event_json"])
        event.update(state=row["state"], proposed_at=row["proposed_at"], approved_at=row["approved_at"],
                     applied_policy_version=row["applied_policy_version"])
        return event

    @staticmethod
    def _candidate_moves(result: dict) -> set[str]:
        moves: set[str] = set()
        for candidate in result.get("candidates", []):
            if not isinstance(candidate, dict):
                continue
            path = candidate.get("path", candidate)
            if isinstance(path, dict):
                moves.update(move for move in path.get("moves", []) if isinstance(move, str))
        return moves

    def propose_feedback(self, event: dict) -> dict:
        required = {"event_id", "generation_id", "teacher_id", "policy_version", "chosen", "rejected", "rewrite", "reason"}
        if not isinstance(event, dict) or not required <= event.keys():
            raise StoreValidationError(f"Feedback requires fields: {sorted(required)}")
        for name in ("event_id", "generation_id", "teacher_id"):
            text_field(event[name], name)
        _version(event["policy_version"])
        text_field(event["reason"], "reason", allow_empty=True)
        if event["chosen"] is not None:
            text_field(event["chosen"], "chosen")
        if (not isinstance(event["rejected"], list) or
                any(not isinstance(move, str) or not move.strip() for move in event["rejected"]) or
                len(set(event["rejected"])) != len(event["rejected"])):
            raise StoreValidationError("Rejected moves must be a list of distinct move IDs")
        if event["chosen"] in event["rejected"]:
            raise StoreValidationError("A chosen move cannot also be rejected")
        if event["rewrite"] is not None and not isinstance(event["rewrite"], (str, dict)):
            raise StoreValidationError("Rewrite must be text, an object, or null")
        reserved = {"state", "proposed_at", "approved_at", "applied_policy_version", "unsupported_moves", "can_apply"}
        proposal = {key: value for key, value in event.items() if key not in reserved}
        with self._transaction() as db:
            run = db.execute("SELECT * FROM runs WHERE run_id = ? AND teacher_id = ?",
                             (event["generation_id"], event["teacher_id"])).fetchone()
            if run is None:
                raise KeyError("Generation not found for this teacher")
            if run["result_json"] is None or run["state"] != "finished":
                raise StoreValidationError("Feedback requires a finished generation")
            stored_result = json.loads(run["result_json"])
            if stored_result["state"] not in {"draft_ready", "needs_review"}:
                raise StoreValidationError("Feedback requires a completed generation with candidate solutions")
            if run["policy_version"] != event["policy_version"]:
                raise StoreValidationError("Feedback must reference the generation's original policy version")
            candidate_moves = self._candidate_moves(stored_result)
            requested_moves = set(event["rejected"])
            if event["chosen"] is not None:
                requested_moves.add(event["chosen"])
            proposal["unsupported_moves"] = sorted(requested_moves - candidate_moves)
            proposal["can_apply"] = bool(requested_moves) and not proposal["unsupported_moves"]
            encoded = canonical_json(proposal)
            prior = db.execute("SELECT * FROM feedback WHERE event_id = ?", (event["event_id"],)).fetchone()
            if prior is not None:
                if prior["teacher_id"] != event["teacher_id"] or prior["event_json"] != encoded:
                    raise StoreConflictError("Feedback event ID already exists")
                return self._feedback(prior)
            db.execute("""INSERT INTO feedback
                (event_id, teacher_id, generation_id, policy_version, event_json, proposed_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                       (event["event_id"], event["teacher_id"], event["generation_id"], event["policy_version"], encoded, _now()))
            return self._feedback(db.execute("SELECT * FROM feedback WHERE event_id = ?", (event["event_id"],)).fetchone())

    def _advance_policy(self, db: sqlite3.Connection, teacher_id: str, current_version: int, policy: dict, *,
                        source: str, event_id: str | None = None, source_version: int | None = None) -> dict:
        policy["version"] = current_version + 1
        encoded = canonical_json(policy)
        db.execute("""INSERT INTO policy_snapshots
            (teacher_id, version, policy_json, created_at, source_event_id, source_version, source)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
                   (teacher_id, policy["version"], encoded, _now(), event_id, source_version, source))
        changed = db.execute("UPDATE policy_heads SET version = ? WHERE teacher_id = ? AND version = ?",
                             (policy["version"], teacher_id, current_version))
        if changed.rowcount != 1:
            raise StoreConflictError("Teacher policy changed before this update")
        return json.loads(encoded)

    def approve_feedback(self, event_id: str, teacher_id: str) -> dict:
        with self._transaction() as db:
            row = db.execute("SELECT * FROM feedback WHERE event_id = ? AND teacher_id = ?", (event_id, teacher_id)).fetchone()
            if row is None:
                raise KeyError("Feedback event not found for this teacher")
            if row["state"] == "approved":
                return self._snapshot(db, teacher_id, row["applied_policy_version"])
            event = self._feedback(row)
            if not event["can_apply"]:
                raise StoreValidationError("Feedback does not reference applicable stored candidate moves")
            # Applied to the current head even when the policy moved since the proposal: preference changes are
            # sums, so they combine in any order (ADR-012 §4). Only a head that moves during this transaction conflicts.
            head = db.execute("SELECT version FROM policy_heads WHERE teacher_id = ?", (teacher_id,)).fetchone()
            if head is None:
                raise KeyError("Teacher policy not found")
            policy = self._snapshot(db, teacher_id, head["version"])
            preferences = policy["move_preferences"]
            if event["chosen"] is not None:
                preferences[event["chosen"]] = preferences.get(event["chosen"], 0.0) + 0.5
            for move in event["rejected"]:
                preferences[move] = preferences.get(move, 0.0) - 0.25
            updated = self._advance_policy(db, teacher_id, head["version"], policy, source="method", event_id=event_id)
            db.execute("UPDATE feedback SET state = 'approved', approved_at = ?, applied_policy_version = ? WHERE event_id = ?",
                       (_now(), updated["version"], event_id))
            return updated

    def rollback_policy(self, teacher_id: str, version: int) -> dict:
        _version(version)
        with self._transaction() as db:
            head = db.execute("SELECT version FROM policy_heads WHERE teacher_id = ?", (teacher_id,)).fetchone()
            if head is None:
                raise KeyError("Teacher policy not found")
            previous = self._snapshot(db, teacher_id, version)
            return self._advance_policy(db, teacher_id, head["version"], previous, source="rollback",
                                        source_version=version)

    def list_feedback(self, teacher_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM feedback WHERE teacher_id = ? ORDER BY proposed_at, event_id",
                                    (teacher_id,)).fetchall()
            return [self._feedback(row) for row in rows]
