"""What teachers do with generated explanations, kept as `feedback_events` (ADR-012).

The server sees approvals, block edits, added or removed blocks, title edits and regenerations in the worksheet
save and in generation; the screen reports AI proposals taken or refused. Each event names the generation and
style version the explanation came from, so a later export can tell how a teacher changed what a style produced.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from server.models import APIError, FeedbackEventInput, Problem, Solution, User, Worksheet

PROSE_KINDS = ("concept", "step", "check", "mistake", "teacher_note", "alternative")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def record(db: sqlite3.Connection, owner: str, worksheet: str, problem: str, solution: Solution | None, kind: str,
           payload: dict | None = None) -> None:
    db.execute("INSERT INTO feedback_events(owner, worksheet, problem, generation_id, policy_version, kind, payload, at) "
               "VALUES (?,?,?,?,?,?,?,?)",
               (owner, worksheet, problem, solution.generationId if solution else None,
                solution.policyVersion if solution else None, kind,
                json.dumps(payload or {}, ensure_ascii=False), _now()))


def _block_text(block) -> dict:
    return {"heading": block.heading, "body": block.body, "latex": block.latex}


def solution_events(before: Problem, after: Problem) -> list[tuple[str, dict]]:
    """The events one saved problem shows against its stored state: only for an explanation the teacher kept
    (a removed or replaced one is not an edit of it)."""
    old, new = before.solution, after.solution
    if old is None or new is None or (old.generationId, old.policyVersion) != (new.generationId, new.policyVersion):
        return []
    events: list[tuple[str, dict]] = []
    if old.status != "approved" and new.status == "approved":
        events.append(("approved", {}))
    elif old.status == "approved" and new.status != "approved" and old.approval_content() == new.approval_content():
        events.append(("unapproved", {}))
    if old.title != new.title:
        events.append(("title_edited", {"before": old.title, "after": new.title}))
    # Teacher notes copied from checks share the check's id and are remade on every recheck (worksheets.check_notes);
    # they are the server's, so their churn is not something the teacher did.
    check_ids = {c.id for c in (*old.checks, *new.checks) if c.id is not None}
    old_blocks = {b.id: b for b in old.document if b.id is not None and b.id not in check_ids}
    new_blocks = {b.id: b for b in new.document if b.id is not None and b.id not in check_ids}
    for block_id, block in new_blocks.items():
        prior = old_blocks.get(block_id)
        if prior is None:
            events.append(("block_added", {"blockId": block_id, "kind": block.kind}))
        elif _block_text(prior) != _block_text(block):
            events.append(("block_edited", {"blockId": block_id, "kind": block.kind,
                                            "before": _block_text(prior), "after": _block_text(block)}))
    for block_id, block in old_blocks.items():
        if block_id not in new_blocks:
            events.append(("block_removed", {"blockId": block_id, "kind": block.kind}))
    return events


def record_patch_events(db: sqlite3.Connection, owner: str, before: Worksheet, after: Worksheet) -> None:
    prior = {p.id: p for p in before.problems}
    for problem in after.problems:
        previous = prior.get(problem.id)
        if previous is None:
            continue
        for kind, payload in solution_events(previous, problem):
            record(db, owner, after.id, problem.id, problem.solution, kind, payload)


def record_client_event(db: sqlite3.Connection, user: User, event: FeedbackEventInput) -> None:
    """An assist event is accepted only for the sender's own worksheet and problem."""
    row = db.execute("SELECT document FROM worksheets WHERE id=? AND owner=?", (event.worksheetId, user.id)).fetchone()
    if row is None:
        raise APIError(404, "not_found", "해설지를 찾을 수 없어요.")
    worksheet = Worksheet.model_validate_json(row["document"])
    problem = next((p for p in worksheet.problems if p.id == event.problemId), None)
    if problem is None:
        raise APIError(404, "not_found", "문항을 찾을 수 없어요.")
    record(db, user.id, worksheet.id, problem.id, problem.solution, event.kind,
           {"blockId": event.blockId, "instruction": event.instruction})


def list_events(db: sqlite3.Connection, owner: str, since: str | None = None) -> list[dict]:
    """A teacher's events, oldest first; `since` keeps those at or after that ISO time."""
    rows = db.execute("SELECT * FROM feedback_events WHERE owner=? AND (? IS NULL OR at >= ?) ORDER BY id",
                      (owner, since, since)).fetchall()
    return [{"id": r["id"], "worksheetId": r["worksheet"], "problemId": r["problem"], "generationId": r["generation_id"],
             "policyVersion": r["policy_version"], "kind": r["kind"], "payload": json.loads(r["payload"]), "at": r["at"]}
            for r in rows]
