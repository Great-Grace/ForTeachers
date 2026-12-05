"""Bounded generation workers and atomic persisted state subscriptions."""

from __future__ import annotations

import errno
import hashlib
import inspect
import json
import logging
import queue
import secrets
import sqlite3
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal

import server.figures
from server import feedback, generation_cache, sources
from server.config import Config
from server.database import Database
from server.figures import FigureBox, box_labels, label_page, merge_neighbours
from server.harness import GenerationInput, Generator, compose_figure_png
from server.models import (
    APIError,
    Generate,
    Job,
    JobInput,
    MissedProblem,
    Problem,
    Solution,
    Source,
    Transcribe,
    User,
    Worksheet,
)
from server.reasons import NOT_RETRIED, cause_of, failure_message, missed_problem, problem_label
from server.stage_contracts import SourceRef
from server.transcribed import (
    inline_math,  # noqa: F401  (still importable from here, where it was)
    page_anchors,
    transcribed_problem,
)
from server.uploads import source_bands, source_regions, with_bands
from server.worksheets import generation_input, now, owned, record_version, save


def _inside(band: tuple[float, float, float, float], crop: tuple[float, float, float, float]) -> bool:
    """Whether the crop's centre lies in the band (a problem's territory: its column span and heights)."""
    cx, cy = (crop[0] + crop[2]) / 2, (crop[1] + crop[3]) / 2
    return band[0] <= cx < band[2] and band[1] <= cy < band[3]


def _accepts(transcribe, keyword: str) -> bool:
    """Whether a generator's transcribe takes the keyword (older stubs take three arguments, or no anchors)."""
    try:
        parameters = inspect.signature(transcribe).parameters
    except (ValueError, TypeError):
        return False
    return keyword in parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values())


# Errors that end a whole job rather than one problem.
PREPARED_PER_TEACHER = 120  # drafts made ahead and not yet taken by a job
FATAL = ("revision_conflict", "shutdown", "budget_blocked", "agent_missing", "agent_quota")
# Of those, the ones that keep every problem not yet made from being made: each is left with the reason on it.
BUDGET_STOPS = ("budget_blocked", "agent_missing", "agent_quota")
# A job that cannot store its progress because the disk is full (SQLite: "database or disk is full"). It ended a
# route-comparison job that then stayed "running" with the server idle, which looked like a deadlock (2026-12-05).
STORAGE_FULL = "컴퓨터 저장 공간이 부족해 작업 결과를 저장하지 못했어요. 공간을 비운 뒤 다시 만들어 주세요."


def storage_full(error: BaseException | None) -> bool:
    """Whether `error`, or an error it was raised from, is a full disk."""
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, sqlite3.OperationalError) and "full" in str(error).lower():
            return True
        if isinstance(error, OSError) and error.errno == errno.ENOSPC:
            return True
        error = error.__cause__ or error.__context__
    return False

# Kinds of failure a job tries once more by itself after its first pass: a late or dropped answer, an answer that
# ran out of room, and an explanation whose sentences were rejected (the engine kept the verified solution, so the
# second try pays only for the sentences). The other kinds would fail the same way or need the teacher.
RETRIED: frozenset[str] = frozenset({"transient", "limit", "narration"})
# Failures the second try makes on the stronger route instead (harness.GenerationInput.escalate): no path passed the
# checks, or the reading of the text was refused. The same route would fail the same way; school exams lost 21-39%
# of their problems to these (QA 2026-11-24). A mixed or non-problem text needs the teacher, not a stronger model.
ESCALATED: frozenset[str] = frozenset({"no_verified_path", "unverified_solution", "source_unread"})


def retried(cause: str, code: str | None = None) -> bool:
    """Whether the job tries this failure once more by itself. A too-long input is not: the same text is the same
    length on the next try, so the second call would fail the same way and only cost money."""
    return (cause in RETRIED and code not in NOT_RETRIED) or code in ESCALATED


CANCELLING = "작업을 중단하고 있어요. 지금까지 만든 내용은 그대로 남아요."
CANCELLED = {
    "generate": "작업을 중단했어요. 지금까지 만든 해설은 그대로 남아요.",
    "transcribe": "작업을 중단했어요. 지금까지 읽은 문항은 그대로 남아요.",
    "figures": "작업을 중단했어요. 그림은 붙이지 않았어요.",
}


def retrying_message(count: int) -> str:
    """What the running card says while a job tries its transient failures once more."""
    return f"{count}문항을 한 번 더 시도하고 있어요."


def _source_identity(source: Source | None, upload_id: str | None,
                     upload_hash: str | None) -> tuple[str | None, str | None]:
    """(source id, document hash) that figures of the source point at: the source's own once it has them, else
    the upload's."""
    return ((source.sourceId if source else None) or upload_id,
            (source.documentHash if source else None) or upload_hash)


def _unread_pages(worksheet: Worksheet, page_numbers: list[int]) -> list[int]:
    """The source pages still waiting to be read: every problem on them is an unconfirmed, empty placeholder."""
    qualifying_pages = []
    for p_num in sorted(set(page_numbers)):
        page_problems = [p for p in worksheet.problems if p.page == p_num]
        if page_problems and all(not p.confirmed and not p.text.strip() for p in page_problems):
            qualifying_pages.append(p_num)
    return qualifying_pages


def _attach_figures(worksheet: Worksheet, boxes: dict[int, list[FigureBox]], pngs: dict[int, bytes],
                    regions: dict[int, tuple[bool, dict[int, tuple[float, float, float, float]]]],
                    source_id: str | None, document_hash: str | None) -> tuple[list[Problem], int]:
    """The worksheet's problems with the pictures found on their pages attached, and how many problems got one."""
    numbered = Counter((p.page, p.number) for p in worksheet.problems)
    problems, attached = [], 0
    for problem in worksheet.problems:
        # A text PDF's tables are already in its text; only pictures are attached. A picture belongs to
        # the problem whose territory holds its centre, column included: on a two-column page the problems
        # beside each other share the same heights (QA 2026-11-08, 확률과 통계 25-28 all flagged). The
        # territory is the number's band from the layer; a number the layer does not place once (not a
        # number, read twice, a run that does not increase) falls back to the problem's own band.
        territory = problem.crop
        if problem.number.isdigit() and numbered[(problem.page, problem.number)] == 1 and problem.page in regions:
            territory = regions[problem.page][1].get(int(problem.number), problem.crop)
        mine = merge_neighbours([
            box for box in boxes.get(problem.page, []) if problem.crop is not None and not problem.assets
            and not box.is_table and _inside(territory, box.crop)])
        if mine:
            refs = [SourceRef(sourceId=source_id, documentHash=document_hash, page=problem.page, crop=box.crop)
                    for box in mine]
            assets = sources.new_assets(pngs[problem.page], problem.id, refs)
            problem = problem.model_copy(update={
                "assets": assets, "sourceRefs": [*problem.sourceRefs, *refs], "needsFigure": True,
                "figureFactsConfirmed": False, "figureLayout": {
                    **problem.figureLayout,
                    **{asset.id: "right" if box.placement == "right" else "below"
                       for asset, box in zip(assets, mine)}}})
            attached += 1
        problems.append(problem)
    return problems, attached


class _Running:
    """A job while its worker runs: its latest document, the errors that end it, and the lock under which the
    problems or pages worked on side by side record their progress."""

    def __init__(self, user: User, job: Job, publish: Callable[[User, Job], None]):
        self.user, self.job, self._publish = user, job, publish
        self.fatal: list[APIError] = []
        self.progress = threading.Lock()

    def change(self, **update: object) -> None:
        """The document changes; it is stored and sent with the next report (or the job's end)."""
        self.job = self.job.model_copy(update=update)

    def report(self, **update: object) -> None:
        """The document changes, is stored and goes to the listeners."""
        self.change(**update)
        self._publish(self.user, self.job)


@dataclass
class _Made:
    """What a generation job keeps across its two passes."""
    inputs: JobInput
    workers: int
    # Each problem's failure code from this job's last try, for the codes a retry cannot fix (reasons.NOT_RETRIED);
    # a MissedProblem keeps only the kind, and the second pass needs to tell a too-long input from a too-long answer.
    codes: dict[str, str] = field(default_factory=dict)
    # Every problem that ended in this job, with a draft or a reason, across both passes.
    ended: set[str] = field(default_factory=set)


class _PageFigures:
    """Figure boxes per page as the layout model finds them: a page's reading waits only for its own page, so the
    first pages are read while the model is still on the later ones (it took 1.2-2 s a page before any reading
    started, about half of a 20-page reading, 2026-11-24). A page the model never reached has no figures."""

    def __init__(self, pages: list[int]):
        self._boxes: dict[int, list[FigureBox]] = {}
        self._ready = {page: threading.Event() for page in pages}

    def put(self, page: int, boxes: list[FigureBox]) -> None:
        self._boxes[page] = boxes
        if page in self._ready:
            self._ready[page].set()

    def finish(self) -> None:
        for event in self._ready.values():
            event.set()

    def get(self, page: int, default: list[FigureBox] | None = None) -> list[FigureBox]:
        event = self._ready.get(page)
        if event is not None:
            event.wait()
        return self._boxes.get(page, [] if default is None else default)


@dataclass(frozen=True)
class _Reading:
    """What the pages of one transcription job are read with."""
    user: User
    job: Job
    pngs: dict[int, bytes]
    started_from: Worksheet | None  # the worksheet as the job found it: its placeholders anchor the reading
    upload_id: str | None
    source_id: str | None
    document_hash: str | None
    figures: _PageFigures
    bands: dict[int, dict[int, tuple[float, float, float, float]]]
    takes_figure_labels: bool
    takes_anchors: bool
    identity: object


class Jobs:
    """A lock orders registration, snapshots, persistence and notifications."""

    def __init__(self, db: Database, generator: Generator | None, config: Config, store=None):
        self.db, self.generator, self.config, self.store = db, generator, config, store
        self.lock = threading.RLock()
        self.listeners: dict[str, list[queue.Queue[Job]]] = {}
        self.executor = ThreadPoolExecutor(max_workers=config.workers, thread_name_prefix="generation")
        self.slots = threading.BoundedSemaphore(config.problem_workers)
        self.prepare_pool = ThreadPoolExecutor(max_workers=config.problem_workers, thread_name_prefix="prepare")
        self.prepared: dict[tuple[str, str], Future[Solution]] = {}
        # Figure boxes found ahead of the reading, by page image hash: detection starts when a file is uploaded, so
        # the teacher's 읽기 click finds the first pages done (the model takes 1.2-2 s a page, 2026-11-24).
        self.figure_memo: OrderedDict[str, list[FigureBox]] = OrderedDict()
        self.figure_pending: dict[str, threading.Event] = {}
        self.figure_lock = threading.Lock()
        self.cancelled: set[str] = set()  # jobs the teacher stopped; their workers end between problems
        # Jobs that ended while their end could not be stored (a full disk): read from here instead of the stored
        # "running", and stored with the next job write that succeeds (_writing). A restart marks them failed.
        self.unsaved: dict[str, Job] = {}
        self.closing = False
        with db.transaction() as connection:
            for row in connection.execute("SELECT id,document FROM jobs"):
                job = Job.model_validate_json(row["document"])
                if job.state in ("queued", "running"):
                    job = job.model_copy(update={"state": "failed", "message": "서버가 다시 시작됐어요. 완료된 해설은 보관했고, 남은 문항은 다시 만들 수 있어요."})
                    connection.execute("UPDATE jobs SET document=? WHERE id=?", (job.model_dump_json(), job.id))

    def _policy(self, user: User) -> tuple[int, str | None, dict | None]:
        """The teacher's current policy: version, content hash and snapshot (part of what a draft is made from).
        A generator that keeps its own policy answers; otherwise the app's run store, where the style screen
        saves, so a style change changes the hash and thus the cache key (ADR-012)."""
        try:
            if hasattr(self.generator, "get_policy"):
                policy = self.generator.get_policy(user)
            elif self.store is not None:
                policy = self.store.get_policy(user.id)
            else:
                policy = None
            if isinstance(policy, dict):
                encoded = json.dumps(policy, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                return int(policy.get("version", 1)), "sha256:" + hashlib.sha256(encoded).hexdigest(), policy
        except (KeyError, ValueError):
            pass
        return 1, None, None

    def prepare(self, user: User, worksheet_id: str) -> None:
        """Starts drafts for the worksheet's problems as soon as they are read, while the teacher is still checking
        them (ADR-010). Nothing is shown or saved: a generation job later takes a prepared draft
        whose inputs (text, memo, depth, frame, audience, policy) are unchanged, so an edited problem is made again.
        Problems whose figure has no facts yet, and worksheets without an audience yet, wait for the teacher."""
        identity = getattr(self.generator, "cache_identity", None)
        if self.generator is None or not isinstance(identity, str) or not self.config.prepare or self.closing:
            return
        with self.db.lock:
            row = self.db.connection.execute("SELECT document FROM worksheets WHERE id=? AND owner=?",
                                              (worksheet_id, user.id)).fetchone()
            if row is None:
                return
            jobs = [Job.model_validate_json(r["document"]) for r in self.db.connection.execute(
                "SELECT document FROM jobs WHERE worksheet=? AND owner=?", (worksheet_id, user.id))]
        if any(j.kind == "generate" and j.state in ("queued", "running") for j in jobs):
            return  # a running job makes its own problems; preparing them too would make them twice
        worksheet = Worksheet.model_validate_json(row["document"])
        if worksheet.audience == "auto":
            return
        version, digest, snapshot = self._policy(user)
        for problem in worksheet.problems:
            if problem.solution is not None or not problem.text.strip() or problem.figure_facts_missing():
                continue
            if problem.readIssues:
                continue  # the reading looks wrong by rule: nothing is paid for until the teacher has looked at it
            request = GenerationInput(problem, f"prepare:{worksheet.id}:{problem.id}:{secrets.token_hex(4)}",
                                      worksheet.frame, audience=worksheet.audience, policy_version=version,
                                      policy_hash=digest, policy_snapshot=snapshot,
                                      figure_png=self._figure_png_for(worksheet.id, problem))
            key = (user.id, self._draft_key(identity, problem, request))
            with self.db.lock:  # an explanation the teacher already has elsewhere is reused by the job for free
                if generation_cache.lookup(self.db.connection, user.id, key[1], worksheet.id, problem.id) is not None:
                    continue
            with self.lock:
                if key in self.prepared:
                    continue
                if sum(k[0] == user.id for k in self.prepared) >= PREPARED_PER_TEACHER:
                    # finished drafts no job took (the problem was edited, or the worksheet abandoned) make room
                    for stale in [k for k, f in self.prepared.items() if k[0] == user.id and f.done()]:
                        del self.prepared[stale]
                    if sum(k[0] == user.id for k in self.prepared) >= PREPARED_PER_TEACHER:
                        continue
                self.prepared[key] = self.prepare_pool.submit(self._make, user, request)

    @staticmethod
    def _draft_key(identity: str, problem: Problem, request: GenerationInput) -> str:
        inputs = {"frame": request.frame, "audience": request.audience, "policy_version": request.policy_version,
                  "policy_hash": request.policy_hash}
        return generation_cache.cache_key(identity, problem, inputs, request.figure_png)

    def _make(self, user: User, request: GenerationInput) -> Solution:
        """One model generation; the slots bound the calls in flight across jobs and prepared drafts."""
        assert self.generator is not None
        with self.slots:
            return self.generator.generate(user, request)

    def get(self, user: User, identifier: str) -> Job:
        with self.db.lock:
            row = self.db.connection.execute("SELECT document FROM jobs WHERE id=? AND owner=?",
                                              (identifier, user.id)).fetchone()
            if row is None:
                raise APIError(404, "not_found", "작업을 찾을 수 없어요.")
            job = Job.model_validate_json(row["document"])
        return self.unsaved.get(job.id, job)

    def cancel(self, user: User, identifier: str) -> Job:
        """The teacher stops a job: problems (or pages) not yet started are skipped, those under way finish and are
        kept, and the job ends failed with a message saying so. A finished job cannot be stopped (409)."""
        with self._writing() as db:
            row = db.execute("SELECT document FROM jobs WHERE id=? AND owner=?", (identifier, user.id)).fetchone()
            if row is None:
                raise APIError(404, "not_found", "작업을 찾을 수 없어요.")
            job = Job.model_validate_json(row["document"])
            if job.state not in ("queued", "running"):
                raise APIError(409, "job_finished", "이미 끝난 작업이에요.")
            self.cancelled.add(job.id)
            job = job.model_copy(update={"message": CANCELLING})
            db.execute("UPDATE jobs SET document=? WHERE id=?", (job.model_dump_json(), job.id))
            self._publish(job)
            return job

    def _interrupted(self, job: Job) -> APIError | None:
        """Why no further problem or page of the job may start: the server is closing, or the teacher stopped it."""
        if self.closing:
            return APIError(503, "shutdown", "서버가 멈췄어요. 완료된 해설은 보관했어요.")
        if job.id in self.cancelled:
            return APIError(409, "job_cancelled", CANCELLED[job.kind])
        return None

    def _admit(self, db: sqlite3.Connection, user: User, identifier: str) -> None:
        """The limits every job start shares (generation, page reading, figure search): two running jobs per
        teacher, the server's total and one per worksheet. Also keeps the history bounded without removing
        active jobs or their listeners."""
        rows = db.execute("SELECT owner,document FROM jobs ORDER BY rowid").fetchall()
        jobs_with_owner = [(row["owner"], Job.model_validate_json(row["document"])) for row in rows]
        jobs = [j for _, j in jobs_with_owner]
        active = [job for job in jobs if job.state in ("queued", "running")]
        if self.closing:
            raise APIError(429, "job_limit", "지금은 작업이 많아요. 잠시 뒤 다시 시도해 주세요.")
        owner_active = [job for owner, job in jobs_with_owner if owner == user.id and job.state in ("queued", "running")]
        if len(owner_active) >= 2:
            raise APIError(429, "too_many_jobs", "진행 중인 작업이 끝난 뒤 다시 시도해 주세요.")
        if len(active) >= self.config.max_jobs:
            raise APIError(429, "job_limit", "지금은 작업이 많아요. 잠시 뒤 다시 시도해 주세요.")
        if any(job.worksheetId == identifier for job in active):
            raise APIError(409, "job_active", "이 해설지에서 진행 중인 작업이 있어요. 끝난 뒤 다시 시도해 주세요.")
        terminal = [job for job in jobs if job.state in ("completed", "failed") and job.id not in self.listeners]
        for old in terminal[:max(0, len(jobs) - 999)]:
            db.execute("DELETE FROM jobs WHERE id=?", (old.id,))

    def _start(self, user: User, identifier: str, revision: int, kind: Literal["generate", "transcribe", "figures"],
               conflict: str, plan: Callable[[sqlite3.Connection, Worksheet], tuple[int, Callable[[], str], tuple]],
               worker: Callable[..., None]) -> Job:
        """What every job start shares, in one transaction: the worksheet is at the revision the screen holds
        (else `conflict`), `plan` says what there is to do (how many problems or pages, the stored inputs, the
        worker's further arguments) or refuses, the shared limits admit the job, the version it starts from is
        pinned, and the worksheet carries the job at its next revision. The worker starts after the commit."""
        with self._writing() as db:
            worksheet = owned(db, user, identifier)
            if worksheet.revision != revision:
                raise APIError(409, "revision_conflict", conflict)
            total, inputs, arguments = plan(db, worksheet)
            self._admit(db, user, identifier)
            job = Job(id=secrets.token_hex(16), state="queued", completed=0, total=total, message="",
                      worksheetId=identifier, kind=kind)
            # The teacher's screen keeps this revision while the job runs; a save from it is rebased on this version.
            record_version(db, user.id, worksheet, pin=True)
            stored = inputs()
            updated = worksheet.model_copy(update={"jobId": job.id, "revision": worksheet.revision + 1, "updatedAt": now()})
            save(db, updated, user.id, job_step=True)  # only the job's mark; the pinned version above is the start
            db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?)",
                       (job.id, user.id, identifier, job.model_dump_json(), updated.revision, stored))
        self.executor.submit(worker, user, job, *arguments)
        return job

    def _job_input(self, user: User, worksheet: Worksheet, problems: list[Problem]) -> str:
        """What a generation job is made from, as stored with it: the problems, the frame, the audience and the
        teacher's policy as of the start."""
        policy_version, policy_hash, policy_snapshot = self._policy(user)
        return JobInput(
            problems=problems,
            frame=worksheet.frame,
            audience=worksheet.audience,
            policyVersion=policy_version,
            policyHash=policy_hash,
            policySnapshot=policy_snapshot,
        ).model_dump_json()

    def start(self, user: User, request: tuple[str, Generate]) -> Job:
        if self.generator is None:
            raise APIError(503, "generation_unavailable", "해설 제작을 사용할 수 없어요. 서버의 모델 연결 설정을 확인해 주세요.")
        identifier, specification = request

        def plan(_db: sqlite3.Connection, worksheet: Worksheet) -> tuple[int, Callable[[], str], tuple]:
            selected = {p.id: p for p in worksheet.problems}
            if any(p not in selected for p in specification.problemIds):
                raise APIError(422, "invalid_problems", "이 해설지에 없는 문항이 포함되어 있어요.")
            inputs = [selected[p] for p in specification.problemIds]
            if any(not p.confirmed or not p.text.strip() for p in inputs):
                raise APIError(422, "confirmation_required", "문항 내용을 확인한 뒤 해설을 제작해 주세요.")
            if worksheet.audience == "auto":  # ADR-006 amendment 2026-10-20: the teacher chooses the audience
                raise APIError(422, "audience_required", "해설 대상(시험지의 학년·학기)을 고른 뒤 해설을 제작해 주세요.")
            return len(inputs), lambda: self._job_input(user, worksheet, inputs), ()

        return self._start(user, identifier, specification.revision, "generate",
                           "해설지가 바뀌었어요. 새로 불러온 뒤 다시 제작해 주세요.", plan, self._run)

    def start_transcribe(self, user: User, request: tuple[str, Transcribe]) -> Job:
        if self.generator is None or not hasattr(self.generator, "transcribe"):
            raise APIError(503, "generation_unavailable", "문항 인식을 사용할 수 없어요. 서버의 생성 연결 설정을 확인해 주세요.")
        identifier, specification = request

        def plan(db: sqlite3.Connection, worksheet: Worksheet) -> tuple[int, Callable[[], str], tuple]:
            qualifying_pages = _unread_pages(worksheet, sources.page_numbers(db, identifier))
            if not qualifying_pages:
                raise APIError(422, "nothing_to_transcribe", "인식할 수 있는 빈 페이지가 없어요.")
            return (len(qualifying_pages), lambda: json.dumps({"type": "transcribe", "pages": qualifying_pages}),
                    (qualifying_pages,))

        return self._start(user, identifier, specification.revision, "transcribe",
                           "해설지가 바뀌었어요. 새로 불러온 뒤 다시 읽어 주세요.", plan, self._run_transcribe)

    def start_figures(self, user: User, identifier: str, revision: int) -> Job:
        """Find figures on a text PDF's pages and give each to the problem whose territory holds it (no model call).
        Problems read from page images get their figures from the reader instead: a file every page of which is
        read (a 한글/Word drawing, a layer of codes) has nothing to detect, and `_run_figures` leaves out the pages
        read from their images of a file that mixes them with text pages."""
        def plan(_db: sqlite3.Connection, worksheet: Worksheet) -> tuple[int, Callable[[], str], tuple]:
            pages = sorted({p.page for p in worksheet.problems if p.crop is not None and p.text.strip() and not p.assets})
            if (not pages or worksheet.source is None or worksheet.source.kind != "pdf"
                    or worksheet.source.unreadable in ("office", "codes")):
                raise APIError(422, "nothing_to_detect", "그림을 찾을 문항이 없어요.")
            return len(pages), lambda: json.dumps({"type": "figures", "pages": pages}), (pages,)

        return self._start(user, identifier, revision, "figures",
                           "해설지가 바뀌었어요. 새로 불러온 뒤 다시 시도해 주세요.", plan, self._run_figures)

    def _started(self, user: User, job: Job) -> _Running:
        """A worker's first step: the job is running, and says so."""
        job = job.model_copy(update={"state": "running"})
        self._update(user, job)
        return _Running(user, job, self._update)

    @contextmanager
    def _ending(self, run: _Running, *, log: str, failed: str, stopped: Callable[[APIError], None] | None = None,
                last: Callable[[Job], None] | None = None) -> Iterator[None]:
        """A worker's boundary: whatever happens inside, the job ends in a stored terminal state that its
        listeners hear. An APIError ends it failed with the error's own sentence (or as `stopped` decides); anything
        else is logged under `log` and ends it failed with `failed` (or as a full disk), never echoing a provider's
        payload. When the end itself cannot be stored, it is still heard and read (_end_unsaved)."""
        try:
            yield
        except APIError as error:
            if stopped is not None:
                stopped(error)
            else:
                run.change(state="failed", message=error.message)
        except Exception as error:
            logging.getLogger(__name__).exception(log)
            run.change(state="failed", message=STORAGE_FULL if storage_full(error) else failed)
        try:
            if last is not None:
                last(run.job)
            self._update(run.user, run.job)
        except (sqlite3.Error, OSError) as error:
            self._end_unsaved(run, error, failed)

    def _each[T, R](self, run: _Running, items: list[T], work: Callable[[T], R], done: Callable[[T, R], None], *,
                    workers: int, prefix: str) -> None:
        """A job's problems or pages, several at a time. `work` makes one; `done` records its result under the
        job's progress lock, so the screen hears of each as it ends. An APIError out of `work` ends the whole job
        (`run.fatal`), as does the server closing or the teacher stopping it: items not yet started are skipped."""
        def one(item: T) -> None:
            if run.fatal:
                return
            stop = self._interrupted(run.job)
            if stop is not None:
                run.fatal.append(stop)
                return
            try:
                result = work(item)
            except APIError as error:
                run.fatal.append(error)
                return
            with run.progress:
                done(item, result)

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=prefix) as pool:
            list(pool.map(one, items))

    def _run_figures(self, user: User, job: Job, pages: list[int]) -> None:
        run = self._started(user, job)
        with self._ending(run, log="figures.worker_failed", failed="그림을 찾지 못했어요. 그림이 있는 문항은 직접 확인해 주세요."):
            source_id, document_hash = self._upload_identity(job.worksheetId)
            # The upload worker says, from the file itself, which of these pages the text path made problems for
            # and gives each number's untightened band of its column, the problem's territory (uploads.page_regions).
            # A page read from its image (its math lost in the layer, or no layer) is left out: the reader attached
            # its figures, and its problems carry a band too since 2026-11-17, so the band alone no longer tells them
            # apart. The territory, not the band shown to the teacher (tightened to the content since 2026-11-19),
            # decides whose figure a box is, so a figure lands where it did before.
            regions = self._source_regions(job.worksheetId, pages)
            if regions:
                pages = [page for page in pages if regions.get(page, (False, {}))[0]]
                run.report(total=len(pages))
            pngs = self._page_pngs(job.worksheetId, pages)

            def advance(done: int) -> None:
                """The detector finished another page: the card moves from 0 / N쪽 instead of jumping at the end."""
                run.report(completed=min(done, len(pages)))

            boxes = self._detect_page_figures(pngs, tolerate_unavailable=False, progress=advance) if pngs else {}
            with self.lock, self.db.transaction() as db:
                stop = self._interrupted(job)
                if stop is not None:
                    raise stop
                # The figures go into the latest worksheet (the teacher may have saved meanwhile): each to the problem
                # whose territory still holds it and that still has none. Only a replaced source makes the result unusable.
                worksheet = owned(db, user, job.worksheetId)
                if self._source_replaced(db, job.worksheetId, source_id):
                    raise APIError(409, "revision_conflict", "그림을 찾는 동안 문제지가 바뀌어 결과를 반영하지 않았어요.")
                problems, attached = _attach_figures(worksheet, boxes, pngs, regions, source_id, document_hash)
                record_version(db, user.id, worksheet)
                update: dict[str, object] = {"problems": problems, "revision": worksheet.revision + 1, "updatedAt": now()}
                if worksheet.source is not None:  # assets are served only for the source they point at
                    new_sid, new_dhash = _source_identity(worksheet.source, source_id, document_hash)
                    update["source"] = worksheet.source.model_copy(update={"sourceId": new_sid, "documentHash": new_dhash})
                save(db, worksheet.model_copy(update=update), user.id)
            run.change(state="completed", completed=len(pages),
                       message=f"그림이 있는 문항 {attached}개를 찾았어요. 그림의 조건을 적고 확인해 주세요."
                       if attached else "그림이 있는 문항을 찾지 못했어요.")

    def page_png(self, worksheet_id: str, page: int) -> bytes | None:
        """The rendered PNG of one source page, or None when the worksheet has no such page."""
        with self.db.lock:
            return sources.page_png(self.db.connection, worksheet_id, page)

    FIGURE_MEMO_PAGES = 400

    def prefetch_figures(self, user: User, worksheet_id: str) -> None:
        """Starts finding the figures of an uploaded file's unread pages in the background; the reading job takes
        what is done and waits for the rest. Nothing is charged: the layout model runs on this machine."""
        if not self.config.prefetch_figures:
            return
        with self.db.lock:
            row = self.db.connection.execute("SELECT document FROM worksheets WHERE id=? AND owner=?",
                                             (worksheet_id, user.id)).fetchone()
            pages = sources.page_numbers(self.db.connection, worksheet_id) if row else []
        if not row or not pages:
            return
        unread = _unread_pages(Worksheet.model_validate_json(row["document"]), pages)
        pngs = self._page_pngs(worksheet_id, unread)
        todo = self._claim_figures(pngs)
        if todo:
            threading.Thread(target=self._find_figures, args=(todo,), name=f"prefetch-{worksheet_id}",
                             daemon=True).start()

    @staticmethod
    def _png_key(png: bytes) -> str:
        return hashlib.sha256(png).hexdigest()

    def _claim_figures(self, pngs: dict[int, bytes]) -> dict[int, bytes]:
        """The pages no one has found or is finding the figures of, now marked as being found."""
        todo = {}
        with self.figure_lock:
            for page, png in pngs.items():
                key = self._png_key(png)
                if key not in self.figure_memo and key not in self.figure_pending:
                    self.figure_pending[key] = threading.Event()
                    todo[page] = png
        return todo

    def _find_figures(self, pngs: dict[int, bytes],
                      on_page: Callable[[int, list[FigureBox]], None] | None = None) -> None:
        """Runs the layout model over these pages, keeping each page's boxes as it is done. A page the model never
        reached is released with no entry, so whoever waits on it finds it again or reads it without figures."""
        order = list(pngs)

        def keep(index: int, boxes: list[FigureBox]) -> None:
            key = self._png_key(pngs[order[index]])
            with self.figure_lock:
                self.figure_memo[key] = boxes
                self.figure_memo.move_to_end(key)
                while len(self.figure_memo) > self.FIGURE_MEMO_PAGES:
                    self.figure_memo.popitem(last=False)
                event = self.figure_pending.pop(key, None)
            if event is not None:
                event.set()
            if on_page is not None:
                on_page(index, boxes)

        try:
            self._detect_page_figures(pngs, tolerate_unavailable=True, on_page=keep)
        except Exception:  # the pages are read without figures rather than not at all
            logging.getLogger(__name__).exception("figures.prefetch_failed")
        finally:
            with self.figure_lock:
                for png in pngs.values():
                    event = self.figure_pending.pop(self._png_key(png), None)
                    if event is not None:
                        event.set()

    def _page_pngs(self, worksheet_id: str, pages: list[int]) -> dict[int, bytes]:
        """The rendered PNG of each of these pages that the worksheet's source has."""
        return {p: png for p in pages if (png := self.page_png(worksheet_id, p)) is not None}

    @staticmethod
    def _source_replaced(db, worksheet_id: str, upload_id: str | None) -> bool:
        """Whether the worksheet's source is no longer the upload a job read: its pages, bands and crops are gone."""
        if upload_id is None:
            return False
        row = db.execute("SELECT upload_id FROM worksheets WHERE id=?", (worksheet_id,)).fetchone()
        return row is not None and row["upload_id"] != upload_id

    def _upload_identity(self, worksheet_id: str) -> tuple[str | None, str | None]:
        """(upload id, sha256 fingerprint of the original file) for the worksheet's source, if it has one."""
        row = self._source_row(worksheet_id)
        if row is None:
            return None, None
        return row["id"], sources.fingerprint(row["original"])

    def _source_bands(self, worksheet_id: str, pages: list[int]) -> dict[int, dict[int, tuple[float, float, float, float]]]:
        """The bands the stored source's text layer gives the problem numbers of these pages (uploads.source_bands),
        for problems read from the page images; {} when the source is not a PDF or its layer shows no numbers."""
        row = self._source_row(worksheet_id)
        return source_bands(row["original"], row["mime"], pages) if row is not None else {}

    def _source_regions(self, worksheet_id: str, pages: list[int]) -> dict[int, tuple[bool, dict[int, tuple[float, float, float, float]]]]:
        """Per page of the stored source: whether the text path made its problems, and each number's territory
        (uploads.source_regions), for the figure job; {} when the source is not a PDF or the worker could not read it."""
        row = self._source_row(worksheet_id)
        return source_regions(row["original"], row["mime"], pages) if row is not None else {}

    def _source_row(self, worksheet_id: str):
        with self.db.lock:
            return sources.upload(self.db.connection, worksheet_id)

    def _publish(self, job: Job) -> None:
        for listener in self.listeners.get(job.id, []):
            # At most 203 transitions per job (running, 100 problems, the second pass's start and up to 100
            # problems tried again, the end); queues hold the complete bounded flow.
            listener.put_nowait(job)

    @contextmanager
    def _writing(self) -> Iterator[sqlite3.Connection]:
        """A job write under the jobs lock. It first stores the ends that could not be stored before (`unsaved`),
        so the limits of a new job and the stored history count them as ended; they leave `unsaved` once it
        commits."""
        with self.lock:
            with self.db.transaction() as db:
                pending = dict(self.unsaved)
                for job in pending.values():
                    db.execute("UPDATE jobs SET document=? WHERE id=?", (job.model_dump_json(), job.id))
                yield db
            for identifier, job in pending.items():
                if self.unsaved.get(identifier) is job:
                    del self.unsaved[identifier]

    def _end_unsaved(self, run: _Running, error: Exception, failed: str) -> None:
        """A job whose end could not be stored still ends: its listeners hear it and `get` reads it, so the screen
        does not wait on a job nothing is working on, and a full disk is named as the reason."""
        logging.getLogger(__name__).error("job.end_not_saved", exc_info=error)
        job = run.job.model_copy(update={"state": "failed",
                                         "message": STORAGE_FULL if storage_full(error) else failed})
        run.job = job
        with self.lock:
            self.unsaved[job.id] = job
            self.cancelled.discard(job.id)
            self._publish(job)

    def _update(self, user: User, job: Job) -> None:
        with self._writing() as db:
            if job.state in ("queued", "running"):
                if job.id in self.cancelled:  # progress of problems already under way keeps the stopping notice
                    job = job.model_copy(update={"message": CANCELLING})
            else:
                self.cancelled.discard(job.id)
            db.execute("UPDATE jobs SET document=? WHERE id=? AND owner=?",
                       (job.model_dump_json(), job.id, user.id))
            self._publish(job)

    def _generate_or_reuse(self, user: User, job: Job, problem: Problem, request: GenerationInput) -> Solution:
        """A generator that names its identity can have its verified explanations reused for the same teacher."""
        assert self.generator is not None
        identity = getattr(self.generator, "cache_identity", None)
        if not isinstance(identity, str):
            return self._make(user, request)
        key = self._draft_key(identity, problem, request)
        with self.db.lock:
            reused = generation_cache.lookup(self.db.connection, user.id, key, job.worksheetId, problem.id)
        if reused is not None:
            return reused
        with self.lock:
            prepared = self.prepared.pop((user.id, key), None)
        # A prepared draft is used once, finished or still being made; its failure (unverified, above the audience)
        # is this job's failure, and "다시 제작" asks again.
        solution = prepared.result() if prepared is not None else self._make(user, request)
        with self.db.transaction() as db:
            # The same problem made again under other inputs (style, memo, frame) is a "regenerated" signal (ADR-012).
            earlier = db.execute("SELECT 1 FROM generation_cache WHERE owner=? AND worksheet=? AND problem=? AND key<>?",
                                 (user.id, job.worksheetId, problem.id, key)).fetchone()
            if earlier is not None:
                feedback.record(db, user.id, job.worksheetId, problem.id, solution, "regenerated", {})
            generation_cache.store(db, user.id, key, job.worksheetId, problem.id, solution)
        return solution

    def _persist(self, user: User, request: tuple[Job, JobInput, Problem, Solution]) -> bool:
        """The draft goes into the latest worksheet (the teacher may be reviewing other problems meanwhile) unless
        the teacher has since changed, removed or already explained this problem, or changed the frame."""
        job, inputs, problem, solution = request
        with self.lock, self.db.transaction() as db:
            worksheet = owned(db, user, job.worksheetId)
            current = next((p for p in worksheet.problems if p.id == problem.id), None)
            if (current is None or current.solution is not None or generation_input(current) != generation_input(problem)
                    or (worksheet.frame, worksheet.audience) != (inputs.frame, inputs.audience)):
                return False
            record_version(db, user.id, worksheet)
            # Made from facts the teacher has not confirmed (as of now, not of the job's start): the draft says so
            # and cannot be approved until they are.
            solution = solution.model_copy(update={"status": "draft",
                                                   "unconfirmedFigureFacts": current.figure_facts_unconfirmed()})
            updated = worksheet.model_copy(update={
                "problems": [p.model_copy(update={"solution": solution}) if p.id == problem.id else p for p in worksheet.problems],
                "revision": worksheet.revision + 1, "updatedAt": now(),
            })
            save(db, updated, user.id, job_step=True)
            db.execute("UPDATE jobs SET expected_revision=? WHERE id=?", (updated.revision, job.id))
            return True

    def _persist_transcribe(
        self,
        user: User,
        job: Job,
        page_num: int,
        new_problems: list[Problem],
        source_id: str | None = None,
        document_hash: str | None = None,
        upload_id: str | None = None,
    ) -> bool:
        """The page's problems go into the latest worksheet in place of that page's placeholders, so a title or another
        page saved meanwhile is kept. False, and nothing saved, when the teacher typed into this page meanwhile (their
        text wins) or replaced the source the page was read from."""
        with self.lock, self.db.transaction() as db:
            worksheet = owned(db, user, job.worksheetId)
            if self._source_replaced(db, job.worksheetId, upload_id):
                return False
            if any(p.text.strip() or p.confirmed for p in worksheet.problems if p.page == page_num):
                return False
            record_version(db, user.id, worksheet)
            # The placeholder carries the section its page's header named (read for free from the text layer when
            # the page had one); the problems read from the image keep it unless the reader named one itself.
            subject = next((p.subject for p in worksheet.problems if p.page == page_num and p.subject), None)
            if subject:
                new_problems = [p if p.subject else p.model_copy(update={"subject": subject}) for p in new_problems]
            new_worksheet_problems = []
            replaced = False
            for p in worksheet.problems:
                if p.page == page_num:
                    if not replaced:
                        new_worksheet_problems.extend(new_problems)
                        replaced = True
                else:
                    new_worksheet_problems.append(p)
            if not replaced:
                new_worksheet_problems.extend(new_problems)
            update_data: dict[str, object] = {
                "problems": new_worksheet_problems,
                "revision": worksheet.revision + 1,
                "updatedAt": now(),
            }
            if worksheet.source is not None:
                new_sid, new_dhash = _source_identity(worksheet.source, source_id, document_hash)
                if new_sid is not None or new_dhash is not None:
                    update_data["source"] = worksheet.source.model_copy(update={
                        "sourceId": new_sid,
                        "documentHash": new_dhash,
                    })
            updated = worksheet.model_copy(update=update_data)
            save(db, updated, user.id, job_step=True)
            db.execute("UPDATE jobs SET expected_revision=? WHERE id=?", (updated.revision, job.id))
            return True

    def _solve(self, user: User, job: Job, inputs: JobInput, problem: Problem, *,
               again: bool = False, escalate: bool = False) -> tuple[MissedProblem | None, str | None]:
        """One problem of a job: (None, None) when its draft was saved, else why it was left without one (a figure
        with no facts to solve from, unverified, edited while it was being made, or a failure by kind with the
        teacher's next step) and the failure code behind that kind, which tells the job's second pass whether a
        retry can change anything (jobs.retried). Errors that end the whole job are raised. `again` is the job's
        second try of the problem: a run of its own for the engine, whose run store answers a key it has seen with
        the stored failure (mistakes 2026-10-21). What the draft is made from is unchanged, so the generation cache
        and the engine's kept solution apply."""
        if problem.figure_facts_missing():
            return missed_problem(problem.id, "figure"), None
        try:
            # The harness appends the figure facts to the text it sends; the stored text stays the teacher's.
            generation_request = GenerationInput(
                problem,
                f"{job.id}:{problem.id}" + (":retry" if again else ""),
                inputs.frame,
                audience=inputs.audience,
                policy_version=inputs.policyVersion,
                policy_hash=inputs.policyHash,
                policy_snapshot=inputs.policySnapshot,
                figure_png=self._figure_png_for(job.worksheetId, problem),
                escalate=escalate,
            )
            solution = self._generate_or_reuse(user, job, problem, generation_request)
            if self._persist(user, (job, inputs, problem, solution)):
                return None, None
            return missed_problem(problem.id, "changed"), None
        except APIError as error:
            if error.code in FATAL:
                raise
            # The code names the kind (server.reasons); the message is the generator's own Korean sentence when it
            # reads as one, else the kind's.
            return missed_problem(problem.id, cause_of(error.code), error), error.code
        except Exception:  # one problem's unexpected failure must not stop the rest of the job
            logging.getLogger(__name__).exception("generation.problem_failed")
            return missed_problem(problem.id, "unknown"), None

    def _run(self, user: User, job: Job) -> None:
        """Problems are made several at a time (each one's drafts are saved as soon as it is done, and each one's
        failure is on the job as soon as it happens); the first error that ends the job stops problems not yet
        started."""
        assert self.generator is not None
        run = self._started(user, job)
        with self.db.lock:
            row = self.db.connection.execute("SELECT inputs FROM jobs WHERE id=?", (job.id,)).fetchone()
        inputs = JobInput.model_validate_json(row["inputs"])
        made = _Made(inputs, workers=max(1, min(self.config.problem_workers, len(inputs.problems))))
        with self._ending(run, log="generation.worker_failed",
                          failed="해설을 만드는 중 문제가 생겼어요. 이미 만든 초안은 남겨 두었어요.",
                          stopped=lambda error: self._stopped(run, made, error), last=self._pin_result):
            self._solve_pass(run, made, inputs.problems)
            if run.fatal:
                raise run.fatal[0]
            self._retry_pass(run, made)
            if run.fatal:
                raise run.fatal[0]
            message = self._summary(run, made)
            run.change(state="failed" if run.job.missed else "completed", message=message)

    def _solve_pass(self, run: _Running, made: _Made, problems: list[Problem], again: bool = False) -> set[str]:
        """Makes the problems several at a time; the ids of those that ended, with a draft or a reason."""
        ended: set[str] = set()

        def done(problem: Problem, outcome: tuple[MissedProblem | None, str | None]) -> None:
            # The screen shows a failed problem as failed the moment it fails, not when the job ends.
            missed, code = outcome
            ended.add(problem.id)
            made.ended.add(problem.id)
            if code is not None:
                made.codes[problem.id] = code
            run.report(completed=run.job.completed + 1,
                       missed=[*run.job.missed, missed] if missed is not None else run.job.missed)

        self._each(run, problems, lambda problem: self._solve(
            run.user, run.job, made.inputs, problem, again=again,
            escalate=again and made.codes.get(problem.id) in ESCALATED),
                   done, workers=made.workers, prefix="problem")
        return ended

    def _retry_pass(self, run: _Running, made: _Made) -> None:
        """One more try, by the job itself, of the problems whose failure may not happen twice (RETRIED). While
        it runs they are being made again, not missed: the card counts them as not yet done and says so. A
        problem made this time leaves the missed list; one that fails again carries its newer reason. A pass
        cut short (the teacher stopped the job, the month's limit was reached, the server is closing) gives
        the problems it did not finish their first reason back, and the job ends as that stop ends it."""
        first = {item.problemId: item for item in run.job.missed
                 if retried(item.cause, made.codes.get(item.problemId))}
        if not first or not self.config.job_retry:
            return
        stop = self._interrupted(run.job)
        if stop is not None:
            raise stop
        with run.progress:
            run.report(completed=run.job.completed - len(first), message=retrying_message(len(first)),
                       missed=[item for item in run.job.missed if item.problemId not in first])
        # A figure problem left unverified or unread failed on its figure facts as often as on its solving (QA
        # 2026-11-24: a missing vertex, a misread coordinate): its page is read again for them before the second try.
        refreshed = {}
        for problem in made.inputs.problems:
            if problem.id in first and problem.needsFigure and made.codes.get(problem.id) in ESCALATED:
                updated = self._reread_figure(run, problem)
                if updated is not None:
                    refreshed[problem.id] = updated
        if refreshed:
            made.inputs = made.inputs.model_copy(update={"problems": [refreshed.get(p.id, p)
                                                                      for p in made.inputs.problems]})
        ended = self._solve_pass(run, made, [p for p in made.inputs.problems if p.id in first], again=True)
        unfinished = [item for identifier, item in first.items() if identifier not in ended]
        if unfinished:
            run.change(completed=run.job.completed + len(unfinished), missed=[*run.job.missed, *unfinished])

    def _reread_figure(self, run: _Running, problem: Problem) -> Problem | None:
        """The problem with its figure facts read again from its page on the stronger route, saved to the worksheet
        unconfirmed (the draft then asks the teacher to confirm them); None when the reader cannot be asked, the
        page reads no new facts for it, or the teacher changed the problem meanwhile. Never fails the job."""
        transcribe = getattr(self.generator, "transcribe", None)
        if transcribe is None or not _accepts(transcribe, "focus") or problem.page is None:
            return None
        try:
            image_png = self.page_png(run.job.worksheetId, problem.page)
            if image_png is None:
                return None
            boxes = self._detect_page_figures({problem.page: image_png}, tolerate_unavailable=True).get(problem.page, [])
            image = label_page(image_png, boxes) if boxes else image_png
            focus = {"number": problem.number, "text": problem.text, "figure_facts_read": problem.figureFacts}
            keywords: dict[str, object] = {"focus": focus}
            if _accepts(transcribe, "figure_labels"):
                keywords["figure_labels"] = box_labels(boxes) if boxes else None
            read = transcribe(run.user, image, f"{run.job.id}:figure-{problem.id}", **keywords)
        except APIError as error:
            if error.code in FATAL:
                raise
            return None
        except Exception:
            logging.getLogger(__name__).exception("generation.figure_reread_failed")
            return None
        again = next((p for p in read if str(p.get("number", "")).strip() == problem.number), None)
        facts = [str(f).strip() for f in (again or {}).get("figure_facts") or [] if str(f).strip()]
        if not facts or facts == problem.figureFacts:
            return None
        updated = problem.model_copy(update={"figureFacts": facts, "figureFactsConfirmed": False})
        with self.lock, self.db.transaction() as db:
            worksheet = owned(db, run.user, run.job.worksheetId)
            current = next((p for p in worksheet.problems if p.id == problem.id), None)
            if current is None or current.solution is not None or generation_input(current) != generation_input(problem):
                return None
            record_version(db, run.user.id, worksheet)
            saved = worksheet.model_copy(update={
                "problems": [updated if p.id == problem.id else p for p in worksheet.problems],
                "revision": worksheet.revision + 1, "updatedAt": now()})
            save(db, saved, run.user.id, job_step=True)
            db.execute("UPDATE jobs SET expected_revision=? WHERE id=?", (saved.revision, run.job.id))
        return updated

    @staticmethod
    def _summary(run: _Running, made: _Made) -> str:
        """The job's last word on what is still missed, in the worksheet's order (the missed list too)."""
        labels = {p.id: problem_label(p) for p in made.inputs.problems}
        order = {p.id: at for at, p in enumerate(made.inputs.problems)}
        run.change(missed=sorted(run.job.missed, key=lambda item: order.get(item.problemId, len(order))))
        return failure_message([(labels.get(item.problemId, "?"), item) for item in run.job.missed])

    def _stopped(self, run: _Running, made: _Made, error: APIError) -> None:
        """A stopped or cut-short job still says which problems had failed before it ended, and why."""
        message = " ".join(filter(None, [error.message, self._summary(run, made)]))
        if error.code in BUDGET_STOPS:
            # The month's limit leaves the problems it kept from being made with that reason on them, so the
            # problem's panel says why it has no draft after the job card is gone (QA 2026-11-21: "아직 해설이
            # 없어요" with no word of the budget once the banner left). The job's message already names it.
            listed = {item.problemId for item in run.job.missed}
            order = {p.id: at for at, p in enumerate(made.inputs.problems)}
            stopped = [missed_problem(p.id, "unknown", error) for p in made.inputs.problems
                       if p.id not in made.ended and p.id not in listed]
            # Ended problems count as completed (the card's made = completed - missed).
            run.change(completed=run.job.completed + len(stopped), missed=sorted(
                [*run.job.missed, *stopped], key=lambda item: order.get(item.problemId, len(order))))
        run.change(state="failed", message=message)

    def _pin_result(self, job: Job) -> None:
        """The version a generation job last wrote holds every draft it made; it is kept beyond the pruning of old
        versions so the first generated form of each draft can still be found (training export, ADR-012)."""
        with self.lock, self.db.transaction() as db:
            db.execute("UPDATE worksheet_versions SET pinned=1 WHERE worksheet=? AND revision="
                       "(SELECT expected_revision FROM jobs WHERE id=?)", (job.worksheetId, job.id))

    def _figure_png_for(self, worksheet_id: str, problem: Problem) -> bytes | None:
        """The problem's figures cropped from their pages and stacked into one image for the independent solve (and
        for a figure the reader found only illustrates the text, F5)."""
        if not problem.assets:
            return None
        refs = [asset.source for asset in problem.assets if asset.source is not None and asset.source.crop]
        found = dict(sources.crops_by_page(lambda page: self.page_png(worksheet_id, page), refs))
        crops = [found[index] for index in sorted(found)]
        return compose_figure_png(crops) if crops else None

    def _detect_page_figures(self, pngs: dict[int, bytes], tolerate_unavailable: bool,
                             progress: Callable[[int], None] | None = None,
                             on_page: Callable[[int, list[FigureBox]], None] | None = None,
                             ) -> dict[int, list[FigureBox]]:
        """Figure boxes per page from the layout model. When the model is unavailable (503) and that is tolerated,
        the pages simply have no figures. `progress` hears how many pages are done as the model reads them."""
        if not pngs:
            return {}
        models_dir = self.config.data_path / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        try:
            streams = on_page is not None and _accepts(server.figures.detect_figures, "on_page")
            found = server.figures.detect_figures(list(pngs.values()), cache_dir=models_dir, progress=progress,
                                                  **({"on_page": on_page} if streams else {}))
        except APIError as exc:
            if tolerate_unavailable and exc.status == 503:
                return {}
            raise
        if on_page is not None:  # a detector that answers all pages at once (and every page, once more)
            for index, boxes in enumerate(found):
                on_page(index, boxes)
        return dict(zip(pngs, found))

    def _run_transcribe(self, user: User, job: Job, pages: list[int]) -> None:
        assert self.generator is not None
        run = self._started(user, job)
        with self._ending(run, log="transcribe.worker_failed",
                          failed="쪽을 읽는 중 문제가 생겼어요. 이미 만든 초안은 남겨 두었어요."):
            reading = self._reading(user, job, pages)
            failures = collisions = 0

            def done(_page: int, outcome: tuple[bool, bool]) -> None:
                nonlocal failures, collisions
                failures += outcome[0]
                collisions += outcome[1]
                run.report(completed=run.job.completed + 1)

            self._each(run, pages, lambda page_num: self._read(reading, page_num), done,
                       workers=max(1, min(self.config.read_workers, len(pages))), prefix="page")
            if run.fatal:
                raise run.fatal[0]
            notes = ([f"{failures}쪽을 읽지 못했어요. 직접 입력해 주세요."] if failures else []) + (
                [f"{collisions}쪽은 읽는 동안 문항이 입력돼 읽은 결과를 반영하지 않았어요."] if collisions else [])
            run.change(state="failed" if notes else "completed", message=" ".join(notes))

    def _reading(self, user: User, job: Job, pages: list[int]) -> _Reading:
        """What the job's pages are read with: their images, the worksheet as it was, the ids its figures point
        at, the figure boxes and number bands of the pages, and what the generator's reader takes."""
        assert self.generator is not None
        pngs = self._page_pngs(job.worksheetId, pages)
        with self.db.lock:
            ws_row = self.db.connection.execute("SELECT document FROM worksheets WHERE id=?", (job.worksheetId,)).fetchone()
        started_from = Worksheet.model_validate_json(ws_row["document"]) if ws_row else None
        upload_id, upload_hash = self._upload_identity(job.worksheetId)
        source_id, document_hash = _source_identity(started_from.source if started_from else None, upload_id, upload_hash)
        # Figures are kept as crops of the original upload; without one there is nothing to point at.
        can_attach_figures = source_id is not None and document_hash is not None
        figures_by_page = _PageFigures(list(pngs))
        if can_attach_figures and pngs:
            threading.Thread(target=self._gather_figures, args=(pngs, figures_by_page), name=f"figures-{job.id}",
                             daemon=True).start()
        else:
            figures_by_page.finish()
        # The text layer of a PDF read from its images (a 한글 export, a LibreOffice drawing) still places the
        # problem numbers: each problem read takes the band its number heads, so the source pane shows it alone.
        bands_by_page = self._source_bands(job.worksheetId, pages) if upload_id is not None else {}
        return _Reading(
            user=user, job=job, pngs=pngs, started_from=started_from, upload_id=upload_id, source_id=source_id,
            document_hash=document_hash, figures=figures_by_page, bands=bands_by_page,
            takes_figure_labels=_accepts(self.generator.transcribe, "figure_labels"),
            takes_anchors=_accepts(self.generator.transcribe, "expected"),
            identity=getattr(self.generator, "cache_identity", None))

    def _gather_figures(self, pngs: dict[int, bytes], figures: _PageFigures) -> None:
        """Each page's figure boxes into `figures` as soon as they are known: found at upload (prefetch_figures),
        being found there, or found now."""
        try:
            todo = self._claim_figures(pngs)
            waiting = []
            for page, png in pngs.items():
                if page in todo:
                    continue
                key = self._png_key(png)
                with self.figure_lock:
                    boxes, event = self.figure_memo.get(key), self.figure_pending.get(key)
                if boxes is not None:
                    figures.put(page, boxes)
                elif event is not None:
                    waiting.append((page, key, event))
            if todo:
                order = list(todo)
                finder = threading.Thread(target=self._find_figures, args=(
                    todo, lambda index, boxes: figures.put(order[index], boxes)), daemon=True)
                finder.start()
            for page, key, event in waiting:
                event.wait(timeout=600)
                with self.figure_lock:
                    boxes = self.figure_memo.get(key)
                if boxes is not None:
                    figures.put(page, boxes)
            if todo:
                finder.join()
        except Exception:
            logging.getLogger(__name__).exception("transcription.figures_failed")
        finally:
            figures.finish()

    def _ask(self, reading: _Reading, page_num: int, image: bytes, labels: list[str] | None,
             expected: list[dict] | None, again: bool = False) -> list[dict]:
        """One call of the generator's reader for a page, with the keywords it takes."""
        key = f"{reading.job.id}:page-{page_num}" + ("" if expected is None else ":anchored") + (":again" if again else "")
        keywords: dict[str, object] = {}
        if reading.takes_figure_labels:
            keywords["figure_labels"] = labels
        if expected is not None:
            keywords["expected"] = expected
        return self.generator.transcribe(reading.user, image, key, **keywords)  # type: ignore[union-attr]

    def _read_page(self, reading: _Reading, page_num: int, image_png: bytes, boxes: list[FigureBox]) -> list[dict]:
        """The page's reading: the teacher's earlier reading of the same page image when there is one (a
        file uploaded or read again), else the reader's. With anchors from the text layer the reading must
        match them; when it cannot (the layer itself may be wrong), the page is read once more without
        them rather than lost, and the rule checks on the saved problems say what to look at."""
        user, identity = reading.user, reading.identity
        expected = page_anchors(reading.started_from, page_num) if reading.takes_anchors else None
        cache = generation_cache.page_key(identity, image_png, boxes, expected) if isinstance(identity, str) else None
        if cache is not None:
            with self.db.lock:
                reused = generation_cache.lookup_page(self.db.connection, user.id, cache)
            if reused is not None:
                return reused
        image = label_page(image_png, boxes) if boxes else image_png
        labels = box_labels(boxes) if boxes else None
        try:
            canned = self._ask(reading, page_num, image, labels, expected)
        except APIError as error:
            if error.code != "transcription_failed":
                raise
            # Read once more, without the anchors when there were some (the layer itself may be wrong), and on a
            # read that stalled or dropped too: a page left unread is a page of problems the teacher types in
            canned = self._ask(reading, page_num, image, labels, None, again=True)
        if cache is not None:
            with self.db.transaction() as db:
                generation_cache.store_page(db, user.id, cache, reading.job.worksheetId, canned)
        return canned

    def _read(self, reading: _Reading, page_num: int) -> tuple[bool, bool]:
        """One page, read alongside the others; its problems replace that page's placeholder in place. Says
        whether the page failed and whether its reading was left out; an error that ends the whole job is raised."""
        user, job = reading.user, reading.job
        image_png = reading.pngs.get(page_num)
        if image_png is None:
            return True, False
        boxes = reading.figures.get(page_num, [])
        try:
            canned = self._read_page(reading, page_num, image_png, boxes)
            new_problems = with_bands([
                transcribed_problem(p, idx, page_num, image_png, boxes, reading.source_id, reading.document_hash)
                for idx, p in enumerate(canned, 1)], reading.bands)
            if self._persist_transcribe(user, job, page_num, new_problems, source_id=reading.source_id,
                                        document_hash=reading.document_hash, upload_id=reading.upload_id):
                self.prepare(user, job.worksheetId)  # this page's problems start while the rest are read
                return False, False
            return False, True  # the teacher typed this page in meanwhile; the other pages still land
        except APIError as error:
            if error.code in FATAL:
                raise
            return True, False
        except Exception:
            logging.getLogger(__name__).exception("transcription.page_failed")
            return True, False

    @contextmanager
    def subscribe(self, user: User, identifier: str) -> Iterator[tuple[queue.Queue[Job], Job]]:
        listener: queue.Queue[Job] = queue.Queue(maxsize=208)
        with self.lock:
            if sum(map(len, self.listeners.values())) >= 32:
                raise APIError(429, "stream_limit", "열린 작업 화면이 너무 많아요. 다른 창을 닫고 다시 시도해 주세요.")
            self.listeners.setdefault(identifier, []).append(listener)
            try:
                snapshot = self.get(user, identifier)
            except APIError:
                self.listeners[identifier].remove(listener)
                if not self.listeners[identifier]:
                    del self.listeners[identifier]
                raise
        try:
            yield listener, snapshot
        finally:
            with self.lock:
                self.listeners[identifier].remove(listener)
                if not self.listeners[identifier]:
                    del self.listeners[identifier]

    def close(self) -> None:
        with self.lock:
            self.closing = True
        self.prepare_pool.shutdown(wait=False, cancel_futures=True)
        self.executor.shutdown(wait=True, cancel_futures=False)
