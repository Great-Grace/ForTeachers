"""Owner-scoped worksheet mutations with optimistic concurrency."""

import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from server import sources
from server.database import Database, version_summary
from server.feedback import record_patch_events
from server.models import (
    APIError,
    Check,
    DocBlock,
    Job,
    PatchWorksheet,
    Problem,
    RestoreWorksheet,
    ReviseBlock,
    SkippedForm,
    Solution,
    Source,
    User,
    Worksheet,
)
from server.read_checks import with_read_issues

if TYPE_CHECKING:
    from server.uploads import Upload


def now() -> str:
    return datetime.now(UTC).isoformat()


def owned(db: sqlite3.Connection, owner: User, identifier: str) -> Worksheet:
    row = db.execute("SELECT document FROM worksheets WHERE id=? AND owner=?", (identifier, owner.id)).fetchone()
    if row is None:
        raise APIError(404, "not_found", "해설지를 찾을 수 없어요.")
    return Worksheet.model_validate_json(row["document"])


# Versions kept per worksheet besides the pinned ones. Every generated draft, read page and save adds a version, so
# a long job alone would leave hundreds of full documents; the history list rarely needs more than the latest ones.
KEPT_VERSIONS = 30


def record_version(db: sqlite3.Connection, owner: str, worksheet: Worksheet, *, replace: bool = False,
                   pin: bool = False, job_step: bool = False) -> None:
    """Stores the worksheet as its revision's version, with the summary the history list reads. A version is pinned,
    and so outlives pruning, when a problem was approved in it (compared with the version before) or when the caller
    pins it (the revision a job starts from, which the teacher's screen still holds, and the one it ends with)."""
    doc_json = worksheet.model_dump_json()
    updated_at, count, approved = version_summary(doc_json)
    pinned = pin
    if approved and not pinned:
        before = db.execute("SELECT revision, approved_count FROM worksheet_versions WHERE worksheet=? AND revision<? "
                            "ORDER BY revision DESC LIMIT 1", (worksheet.id, worksheet.revision)).fetchone()
        if before is None or before["approved_count"] < len(approved):
            pinned = True
        else:  # as many approved as before: only the previous document tells whether a different problem was approved
            row = db.execute("SELECT document FROM worksheet_versions WHERE worksheet=? AND revision=?",
                             (worksheet.id, before["revision"])).fetchone()
            pinned = bool(approved - version_summary(row["document"])[2])
    db.execute(
        f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO worksheet_versions"
        "(owner, worksheet, revision, document, updated_at, problem_count, approved_count, pinned, job_step) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (owner, worksheet.id, worksheet.revision, doc_json, updated_at, count, len(approved), int(pinned),
         int(job_step)),
    )
    if pin:  # the version may have been recorded already, unpinned
        db.execute("UPDATE worksheet_versions SET pinned=1 WHERE worksheet=? AND revision=?", (worksheet.id, worksheet.revision))


def prune_versions(db: sqlite3.Connection, worksheet_id: str) -> None:
    """Drops the worksheet's versions older than the latest KEPT_VERSIONS, except pinned ones. The teacher's own
    versions and a job's steps are counted apart: a 46-problem job wrote 46 steps and pushed every save of the
    teacher's out of the history (QA 2026-11-24). A step is kept only while a screen may still hold it."""
    for step in (0, 1):
        db.execute(
            "DELETE FROM worksheet_versions WHERE worksheet=? AND pinned=0 AND job_step=? AND revision NOT IN "
            "(SELECT revision FROM worksheet_versions WHERE worksheet=? AND job_step=? ORDER BY revision DESC LIMIT ?)",
            (worksheet_id, step, worksheet_id, step, KEPT_VERSIONS),
        )


def save(db: sqlite3.Connection, worksheet: Worksheet, owner: str | None = None, *,
         job_step: bool = False) -> Worksheet:
    """Writes the worksheet and records it as a new version; old versions are pruned in the same transaction. Every
    problem's reading is checked by rule on the way in (server.read_checks), so the screen never shows a stale or
    client-made warning."""
    worksheet = with_read_issues(worksheet)
    db.execute("UPDATE worksheets SET document=? WHERE id=?", (worksheet.model_dump_json(), worksheet.id))
    if owner is None:
        row = db.execute("SELECT owner FROM worksheets WHERE id=?", (worksheet.id,)).fetchone()
        owner = row["owner"] if row else None
    if owner is not None:
        record_version(db, owner, worksheet, replace=True, job_step=job_step)
        prune_versions(db, worksheet.id)
    return worksheet


def rebased_on_drafts(db: sqlite3.Connection, owner: User, current: Worksheet, patch: PatchWorksheet) -> PatchWorksheet:
    """A save made while explanations are being generated: when everything since the teacher's revision is the job
    starting and new drafts arriving, the drafts are kept and the save applies; any other change is a conflict."""
    conflict = APIError(409, "revision_conflict", "다른 곳에서 해설지가 바뀌었어요. 새로 불러온 뒤 저장해 주세요.")
    row = db.execute("SELECT document FROM worksheet_versions WHERE worksheet=? AND revision=? AND owner=?",
                     (current.id, patch.revision, owner.id)).fetchone()
    if row is None:
        raise conflict
    base = Worksheet.model_validate_json(row["document"])
    settings = {"revision", "updatedAt", "jobId", "problems"}
    if (base.model_dump(exclude=settings) != current.model_dump(exclude=settings)
            or [p.id for p in base.problems] != [p.id for p in current.problems]):
        raise conflict
    drafts: dict[str, Solution] = {}
    for before, after in zip(base.problems, current.problems):
        if before.model_dump(exclude={"solution"}) != after.model_dump(exclude={"solution"}):
            raise conflict
        if before.solution != after.solution:
            if before.solution is not None or after.solution is None or after.solution.status != "draft":
                raise conflict
            drafts[after.id] = after.solution
    if patch.problems is None:
        return patch.model_copy(update={"revision": current.revision})
    problems = [p.model_copy(update={"solution": drafts[p.id]}) if p.id in drafts and p.solution is None else p
                for p in patch.problems]
    return patch.model_copy(update={"revision": current.revision, "problems": problems})


def document_math(solution: Solution) -> list[tuple[str, str, str | None]]:
    """Blocks carrying formulas (check, mistake, concept with $...$); editing them is a mathematical edit."""
    return [(block.kind, block.body, block.latex) for block in solution.document if block.latex or "$" in block.body]


def check_notes(document: list[DocBlock], old: list[Check], new: list[Check]) -> list[DocBlock]:
    """Teacher notes copied from checks (same id) must follow the checks, or the teacher edition shows stale passes."""
    if not document:
        return document
    from server.doc_blocks import STATUS_HEADINGS
    stale = {check.id for check in old if check.id is not None}
    kept = [block for block in document if not (block.kind == "teacher_note" and block.id in stale)]
    return kept + [DocBlock(id=check.id, kind="teacher_note", edition="teacher", heading=STATUS_HEADINGS[check.status],
                            body=check.message) for check in new]


def content(solution: Solution) -> dict:
    """What approval covers: locking a block, acknowledging checks or ticking proof steps does not change the explanation.
    Nor does the unconfirmed-figure mark: the server owns it (figure_marked) and the screen clears it locally when the
    facts are confirmed, which must not read as an edit that sends the approval back to draft."""
    return solution.approval_content()


DEFAULT_TITLE = "새 해설지"  # the title the web app gives a new worksheet
TEACHER_WRITTEN = "선생님이 직접 쓴 해설이에요. 자동 검산을 거치지 않았으니 풀이와 정답을 확인한 뒤 승인해 주세요."


def generation_input(problem: Problem) -> tuple:
    """What an explanation is made from: changing any of it makes the explanation stale. Confirming the figure facts
    is not a change of them: the draft stays and only its unconfirmed mark goes (reconcile_solution). Whether the
    problem needs its figure is: a draft made from the figure's facts and image is remade without them (review S1;
    the screen's changeProblem drops it by the same rule). The band of the page the problem is shown from (crop) is
    not: the server sets it after a page is read or by backfill, nothing is made from it, and a save that carries an
    older band must not drop the draft (the screen's changeProblem agrees)."""
    return (problem.text, problem.memo, problem.depth, problem.page, problem.confirmed,
            problem.needsFigure, problem.figureFacts, problem.graphChoice)


def figure_marked(problem: Problem, solution: Solution) -> Solution:
    """The unconfirmed-figure mark follows the problem's figure state, never a client claim or an older version's
    field; an approval whose figure facts are not confirmed (any more) goes back to draft and waits for them."""
    mark = problem.figure_facts_unconfirmed()
    return solution.model_copy(update={"unconfirmedFigureFacts": mark, "status": "draft" if mark else solution.status})


class ApprovalBlocked(APIError):
    """One problem's approval is refused. `blockers` are (code, sentence) pairs, everything that is still pending
    for that problem; a save of several problems gathers them into one message (blocked_message)."""

    def __init__(self, blockers: list[tuple[str, str]], message: str | None = None):
        super().__init__(422, blockers[0][0],
                         message or " ".join(dict.fromkeys(sentence for _code, sentence in blockers)))
        self.blockers = blockers


# What a source review item asks for, by the kind in its id (solution_builder.source_review, figure_review). A
# condition the solution never used was reported as "원문과 다르게 읽은 곳", which it is not (2022 수능 dogfood).
SOURCE_ITEMS = (("unused-", "풀이에 쓰이지 않은 원문 조건을 원문과 비교해 확인해야 승인할 수 있어요."),
                ("figure-", "해설 그림과 맞지 않는 길이 관계를 확인해야 승인할 수 있어요."),
                ("", "원문과 다르게 읽은 곳을 원문과 비교해 확인해야 승인할 수 있어요."))


def approval_blockers(problem: Problem, solution: Solution) -> list[tuple[str, str]]:
    """Everything that keeps this explanation from being approved, as (error code, what to do), in the order the
    codes were checked one at a time before."""
    blockers = []
    todo = [name for pending, name in (
        (not problem.confirmed or not problem.text.strip(), "문항 확인"),
        (not solution.finalAnswer.strip(), "정답 입력"),
        (any(c.status == "fail" and c.id not in solution.acknowledgedChecks for c in solution.checks),
         "검산 경고 처리")) if pending]
    if todo:
        particle = "를" if todo[-1].endswith("처리") else "을"
        blockers.append(("approval_blocked", f"{', '.join(todo)}{particle} 마쳐야 승인할 수 있어요."))
    if solution.proof_unconfirmed():
        blockers.append(("proof_unconfirmed", "증명의 모든 단계를 확인하고 체크해야 승인할 수 있어요."))
    kinds = {next(sentence for prefix, sentence in SOURCE_ITEMS if item.id.startswith(prefix))
             for item in solution.sourceReview if not item.confirmed}
    blockers.extend(("source_unconfirmed", sentence) for _prefix, sentence in SOURCE_ITEMS if sentence in kinds)
    return blockers


def problem_labels(problems: list[Problem]) -> dict[str, str]:
    """How a message names each problem: its number, with the subject in front when the number repeats (a 수능
    paper's 미적분 29번 and 기하 29번)."""
    counts: dict[str, int] = {}
    for problem in problems:
        counts[problem.number] = counts.get(problem.number, 0) + 1
    labels = {}
    for problem in problems:
        subject = (getattr(problem, "subject", None) or "").strip()
        labels[problem.id] = (f"{subject} {problem.number}번" if subject and counts[problem.number] > 1
                              else f"{problem.number}번")
    return labels


BLOCKED_NAMED = 6      # problems named per reason; the rest are counted
BLOCKED_LENGTH = 300   # the whole message; the dashboard shows it in one line of a toast


def blocked_message(blocked: list[tuple[str, ApprovalBlocked]]) -> ApprovalBlocked:
    """One refusal for a save in which several problems cannot be approved: each reason once, with the problems it
    holds back in front. The code is the first problem's first reason, as when they were refused one at a time."""
    by_sentence: dict[str, list[str]] = {}
    for label, error in blocked:
        for _code, sentence in error.blockers:
            by_sentence.setdefault(sentence, []).append(label)
    parts: list[str] = []
    for sentence, labels in by_sentence.items():
        named = ", ".join(labels[:BLOCKED_NAMED])
        if len(labels) > BLOCKED_NAMED:
            named += f" 외 {len(labels) - BLOCKED_NAMED}문항"
        part = f"{named}: {sentence}"
        if parts and len(" ".join([*parts, part])) > BLOCKED_LENGTH:
            break
        parts.append(part)
    return ApprovalBlocked([pair for _label, each in blocked for pair in each.blockers],
                           " ".join(parts)[:BLOCKED_LENGTH])


def reconciled(problems: list[Problem], prior: dict[str, Problem]) -> list[Problem]:
    """Every problem of a save reconciled with its stored version. Approvals that cannot go through are gathered and
    refused together, naming the problems, instead of the first one alone with no number (2022 수능 dogfood)."""
    labels = problem_labels(problems)
    done, blocked = [], []
    for problem in problems:
        try:
            done.append(reconcile_solution(problem, prior.get(problem.id)))
        except ApprovalBlocked as error:
            blocked.append((labels[problem.id], error))
    if blocked:
        raise blocked_message(blocked)
    return done


def reconcile_solution(new: Problem, previous: Problem | None) -> Problem:
    if previous is None or generation_input(new) != generation_input(previous):
        return new.model_copy(update={"solution": None})
    candidate = new.solution
    original = previous.solution
    if candidate is None:
        return new
    if original is None:
        # A teacher may write an explanation without a generated draft (when generation failed or is not wanted).
        # It carries no verification: the server sets its checks and provenance, never the client.
        checks = [Check(status="warning", message=TEACHER_WRITTEN)]
        teacher_written = candidate.model_copy(update={
            "checks": checks, "document": check_notes(candidate.document, candidate.checks, checks),
            "model": None, "reference": None, "generationId": None, "policyVersion": None,
            "verification": None, "artifact": None, "contractStatus": "legacy_unverified", "proofReview": [], "sourceReview": [],
            "acknowledgedChecks": [], "status": "draft"})
        original = teacher_written.model_copy(update={"status": "draft"})
        candidate = teacher_written.model_copy(update={"status": candidate.status})
    # Check reports, model provenance and the generation link are server-owned, never client claims.
    candidate = candidate.model_copy(update={"checks": original.checks, "model": original.model, "reference": original.reference,
                                             "generationId": original.generationId, "policyVersion": original.policyVersion})
    # The proof checklist's items are the server's; the teacher only ticks them.
    ticked = {item.id for item in candidate.proofReview if item.confirmed}
    read = {item.id for item in candidate.sourceReview if item.confirmed}
    candidate = candidate.model_copy(update={"proofReview": [
        item.model_copy(update={"confirmed": item.id in ticked}) for item in original.proofReview], "sourceReview": [
        item.model_copy(update={"confirmed": item.id in read}) for item in original.sourceReview]})
    candidate_step_latex = [(b.id, b.latex) for b in candidate.document if b.kind == "step"]
    original_step_latex = [(b.id, b.latex) for b in original.document if b.kind == "step"]
    step_or_answer_changed = (
        candidate_step_latex != original_step_latex
        or candidate.finalAnswer != original.finalAnswer
        or candidate.steps != original.steps
        or any(b.edited and b.kind in ("step", "answer") for b in candidate.document)
    )
    mathematical_edit = (candidate.steps, candidate.finalAnswer, document_math(candidate)) != (
        original.steps, original.finalAnswer, document_math(original))
    if mathematical_edit:
        if step_or_answer_changed:
            from server.edit_checks import recheck
            checks = recheck(candidate, original)
            stage_msg = "Teacher-edited mathematics was rechecked."
        else:
            checks = [Check(status="warning", message="Teacher-edited mathematics requires human review.")]
            stage_msg = "Teacher-edited mathematics requires human review."
        from server.stage_contracts import StageCheck
        update_fields: dict[str, object] = {
            "checks": checks,
            "document": check_notes(candidate.document, original.checks, checks),
            "status": "draft",
            "acknowledgedChecks": [],
            # Edited proof steps must be confirmed again.
            "proofReview": [item.model_copy(update={"confirmed": False}) for item in candidate.proofReview],
        }
        if candidate.artifact is not None:
            update_fields["artifact"] = candidate.artifact.model_copy(update={
                "artifactId": f"{candidate.artifact.artifactId}-edited", "status": "needs_review",
                "checks": [StageCheck(stage="verify", status="warning", message=stage_msg)],
            })
        candidate = candidate.model_copy(update=update_fields)
    elif content(candidate) != content(original):
        candidate = candidate.model_copy(update={"status": "draft"})
    valid_check_ids = {c.id for c in candidate.checks if c.id is not None}
    candidate = candidate.model_copy(update={
        "acknowledgedChecks": [cid for cid in candidate.acknowledgedChecks if cid in valid_check_ids]
    })
    # Approving a draft made from figure facts not yet confirmed is refused; an approval made before the teacher took
    # the confirmation back goes back to draft instead, so unticking it never blocks the save (review S3).
    blockers: list[tuple[str, str]] = []
    if candidate.status == "approved" and original.status != "approved" and new.figure_facts_unconfirmed():
        blockers.append(("figure_unconfirmed", "그림에서 읽은 조건을 그림과 비교해 확인해야 승인할 수 있어요."))
    else:
        candidate = figure_marked(new, candidate)
    if candidate.status == "approved":
        blockers.extend(approval_blockers(new, candidate))
        if blockers:
            raise ApprovalBlocked(blockers)
        if candidate.artifact is not None:
            candidate = candidate.model_copy(update={
                "artifact": candidate.artifact.model_copy(update={"status": "approved"})
            })
    return new.model_copy(update={"solution": candidate})


class Worksheets:
    def __init__(self, db: Database):
        self.db = db

    def get(self, user: User, identifier: str) -> Worksheet:
        with self.db.lock:
            return owned(self.db.connection, user, identifier)

    def list(self, user: User) -> list[Worksheet]:
        with self.db.lock:
            rows = self.db.connection.execute("SELECT document FROM worksheets WHERE owner=? ORDER BY rowid DESC",
                                              (user.id,)).fetchall()
        return [Worksheet.model_validate_json(row["document"]) for row in rows]

    def create(self, user: User, title: str) -> Worksheet:
        worksheet = Worksheet(id=secrets.token_hex(16), title=title, revision=1, updatedAt=now())
        with self.db.transaction() as db:
            db.execute("INSERT INTO worksheets(id,owner,document) VALUES (?,?,?)",
                       (worksheet.id, user.id, worksheet.model_dump_json()))
            record_version(db, user.id, worksheet, replace=True)
        return worksheet

    def delete(self, user: User, identifier: str) -> None:
        with self.db.transaction() as db:
            row = db.execute("SELECT id FROM worksheets WHERE id=? AND owner=?", (identifier, user.id)).fetchone()
            if row is None:
                raise APIError(404, "not_found", "해설지를 찾을 수 없어요.")
            for j in db.execute("SELECT document FROM jobs WHERE worksheet=?", (identifier,)).fetchall():
                if Job.model_validate_json(j["document"]).state in ("queued", "running"):
                    raise APIError(409, "job_active", "제작 중인 해설지는 삭제할 수 없어요. 작업이 끝난 뒤 다시 시도해 주세요.")
            db.execute("DELETE FROM pages WHERE upload_id IN (SELECT id FROM uploads WHERE worksheet=?)", (identifier,))
            db.execute("DELETE FROM uploads WHERE worksheet=?", (identifier,))
            db.execute("DELETE FROM worksheet_versions WHERE worksheet=?", (identifier,))
            db.execute("DELETE FROM generation_cache WHERE owner=? AND worksheet=?", (user.id, identifier))
            db.execute("DELETE FROM transcription_cache WHERE owner=? AND worksheet=?", (user.id, identifier))
            db.execute("DELETE FROM jobs WHERE worksheet=?", (identifier,))
            db.execute("DELETE FROM worksheets WHERE id=?", (identifier,))

    def get_version(self, user: User, identifier: str, revision: int) -> Worksheet:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT document FROM worksheet_versions WHERE worksheet=? AND revision=? AND owner=?",
                (identifier, revision, user.id),
            ).fetchone()
            if row is None:
                raise APIError(404, "not_found", "해당 판본을 찾을 수 없어요.")
            return Worksheet.model_validate_json(row["document"])

    def list_versions(self, user: User, identifier: str) -> "list[dict[str, object]]":
        """The history list: summaries only, never the documents, so listing stays cheap however many versions exist."""
        with self.db.lock:
            _ = owned(self.db.connection, user, identifier)
            # A job's steps (a draft or a read page each) are not listed: the job's start and end are, pinned, and
            # so is the latest version while a job is still writing (46 steps for one run, QA 2026-11-24)
            rows = self.db.connection.execute(
                "SELECT revision, updated_at, problem_count, approved_count FROM worksheet_versions "
                "WHERE worksheet=? AND owner=? AND (job_step=0 OR pinned=1 OR revision="
                "(SELECT MAX(revision) FROM worksheet_versions WHERE worksheet=?)) ORDER BY revision DESC",
                (identifier, user.id, identifier),
            ).fetchall()
        return [{"revision": int(row["revision"]), "updatedAt": row["updated_at"],
                 "problemCount": int(row["problem_count"]), "approvedCount": int(row["approved_count"])} for row in rows]

    def restore(self, user: User, request: tuple[str, RestoreWorksheet]) -> Worksheet:
        identifier, restore_req = request
        with self.db.transaction() as db:
            current = owned(db, user, identifier)
            record_version(db, user.id, current)
            if current.revision != restore_req.revision:
                raise APIError(409, "revision_conflict", "다른 곳에서 해설지가 바뀌었어요. 새로 불러온 뒤 저장해 주세요.")
            row = db.execute("SELECT document FROM worksheet_versions WHERE worksheet=? AND revision=? AND owner=?",
                             (identifier, restore_req.fromRevision, user.id)).fetchone()
            if row is None:
                raise APIError(404, "not_found", "해당 판본을 찾을 수 없어요.")
            from_doc = Worksheet.model_validate_json(row["document"])
            if current.source and any(p.page > current.source.pageCount for p in from_doc.problems):
                raise APIError(422, "invalid_page", "원문에 없는 쪽 번호예요.")
            # An older version may predate the figure mark or hold an approval made before the facts lost their
            # confirmation: the mark is set again from each problem, as every save sets it (reconcile_solution).
            updated = current.model_copy(update={
                "title": from_doc.title, "frame": from_doc.frame, "audience": from_doc.audience,
                "problems": [p.model_copy(update={"solution": figure_marked(p, p.solution)}) if p.solution else p
                             for p in from_doc.problems], "revision": current.revision + 1,
                "updatedAt": now(),
            })
            updated = save(db, updated, user.id)
            return updated

    def patch(self, user: User, request: tuple[str, PatchWorksheet]) -> Worksheet:
        """Reconciling an edited explanation may re-run the CAS check in a subprocess (seconds per problem), so
        the new document is computed outside the database lock from a snapshot. The write re-checks that the
        snapshot is still the latest revision; when a draft landed meanwhile the save is simply redone on the
        newer snapshot, and only a change that cannot be rebased answers a conflict, as any stale save does."""
        identifier, patch = request
        for _attempt in range(3):
            updated = self._patch_once(user, identifier, patch)
            if updated is not None:
                return updated
        raise APIError(409, "revision_conflict", "다른 곳에서 해설지가 바뀌었어요. 새로 불러온 뒤 저장해 주세요.")

    def _patch_once(self, user: User, identifier: str, patch: PatchWorksheet) -> Worksheet | None:
        with self.db.transaction() as db:
            current = owned(db, user, identifier)
            record_version(db, user.id, current)
            if current.revision != patch.revision:
                patch = rebased_on_drafts(db, user, current, patch)
        changes = patch.model_dump(exclude_unset=True, exclude={"revision", "problems"})
        if any(value is None for value in changes.values()) or (
                "problems" in patch.model_fields_set and patch.problems is None):
            raise APIError(422, "invalid_patch", "비어 있으면 안 되는 항목이 있어요.")
        if patch.problems is not None:
            prior = {p.id: p for p in current.problems}
            if current.source and any(p.page > current.source.pageCount for p in patch.problems):
                raise APIError(422, "invalid_page", "원문에 없는 쪽 번호예요.")
            # The band is the server's, read from the source (uploads.with_bands, which keeps
            # the revision): a stored band stays whatever a tab opened before it sends (none, or the band it
            # loaded). Only a problem without a stored band takes the band it is sent (test_http's crop round-trip).
            kept = [p.model_copy(update={"crop": prior[p.id].crop}) if p.id in prior and prior[p.id].crop is not None else p
                    for p in patch.problems]
            changes["problems"] = reconciled(kept, prior)
        if (patch.frame is not None and patch.frame != current.frame) or (
                patch.audience is not None and patch.audience != current.audience):
            problems = changes.get("problems", current.problems)
            changes["problems"] = [p.model_copy(update={"solution": None}) for p in problems]
        updated = current.model_copy(update={**changes, "revision": current.revision + 1, "updatedAt": now()})
        with self.db.transaction() as db:
            latest = owned(db, user, identifier)
            if latest.revision != current.revision:
                return None  # a draft or another save landed during the recheck: redo on the newer snapshot
            updated = save(db, updated, user.id)
            record_patch_events(db, user.id, current, updated)  # what the teacher changed in a generated draft (ADR-012)
            return updated

    def attach(self, user: User, request: tuple[Worksheet, "Upload"]) -> Worksheet:
        expected, upload = request
        with self.db.transaction() as db:
            current = owned(db, user, expected.id)
            record_version(db, user.id, current)
            if current.revision != expected.revision:
                raise APIError(409, "revision_conflict", "올리는 동안 해설지가 바뀌었어요. 다시 올려 주세요.")
            # A replaced file's pages (up to tens of MB) are of no use once the worksheet points at the new one:
            # every figure is cropped from the current source only, so the old rows are dropped here instead of
            # staying until the worksheet is deleted.
            db.execute("DELETE FROM pages WHERE upload_id IN (SELECT id FROM uploads WHERE worksheet=?)", (current.id,))
            db.execute("DELETE FROM uploads WHERE worksheet=?", (current.id,))
            # An upload whose figures already point at it (a HWPX read from its XML) comes with its id.
            identifier = upload.source_id or secrets.token_hex(16)
            db.execute("INSERT INTO uploads VALUES (?,?,?,?)", (identifier, current.id, upload.mime, upload.original))
            for index, png in enumerate(upload.pages, 1):
                db.execute("INSERT INTO pages VALUES (?,?,?)", (identifier, index, png))
            # A worksheet still called by its default name takes the uploaded file's name, so the list can tell them apart.
            title = current.title if current.title != DEFAULT_TITLE else (Path(upload.name).stem.strip()[:120] or current.title)
            updated = current.model_copy(update={
                "title": title, "revision": current.revision + 1, "updatedAt": now(), "jobId": None,
                "source": Source(name=upload.name, kind=upload.kind, pageCount=upload.page_count,
                                 url=f"/api/worksheets/{current.id}/source", unreadable=upload.unreadable,
                                 sourceId=upload.source_id,
                                 documentHash=sources.fingerprint(upload.original) if upload.source_id else None,
                                 skippedForm=SkippedForm(**upload.skipped_form) if upload.skipped_form else None),
                "problems": list(upload.problems),
            })
            updated = save(db, updated, user.id)
            db.execute("UPDATE worksheets SET upload_id=? WHERE id=?", (identifier, current.id))
            return updated

    def artifact(self, user: User, request: tuple[str, int | None]) -> tuple[bytes, str, str]:
        identifier, page = request
        with self.db.lock:
            worksheet = owned(self.db.connection, user, identifier)
            if worksheet.source is None:
                raise APIError(404, "not_found", "원문 파일을 찾을 수 없어요.")
            if page is None:
                row = sources.upload(self.db.connection, identifier)
                return row["original"], row["mime"], worksheet.source.name
            png = sources.page_png(self.db.connection, identifier, page)
            if png is None:
                raise APIError(404, "not_found", "쪽 미리보기를 찾을 수 없어요.")
            return png, "image/png", f"page-{page}.png"

    def revision_target(self, user: User, request: tuple[str, ReviseBlock]) -> tuple[Worksheet, Problem, DocBlock]:
        identifier, rev = request
        with self.db.lock:
            worksheet = owned(self.db.connection, user, identifier)
            if worksheet.revision != rev.revision:
                raise APIError(409, "revision_conflict", "해설지가 바뀌었어요. 저장하거나 새로 불러온 뒤 AI 제안을 받아 주세요.")
            problem = next((p for p in worksheet.problems if p.id == rev.problemId), None)
            if problem is None:
                raise APIError(404, "not_found", "문항을 찾을 수 없어요.")
            if problem.solution is None:
                raise APIError(422, "invalid_solution", "해설 초안이 있어야 AI 제안을 받을 수 있어요.")
            from server.doc_blocks import solution_document
            blocks = problem.solution.document or solution_document(problem.solution)
            block = next((b for b in blocks if b.id == rev.blockId), None)
            if block is None:
                raise APIError(404, "not_found", "블록을 찾을 수 없어요.")
            if block.locked:
                raise APIError(409, "block_locked", "잠근 블록은 AI 제안을 받을 수 없어요. 잠금을 풀고 다시 시도해 주세요.")
            if block.kind not in ("concept", "step", "check", "mistake", "teacher_note", "alternative"):
                raise APIError(422, "unsupported_block", "정답과 그림 블록은 AI로 바꿀 수 없어요. 직접 수정해 주세요.")
            return worksheet, problem, block
