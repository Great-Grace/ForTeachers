"""The API's routes: one table, and one small function per route.

Each function answers one request through the handler it is given (`http`). The table at the end says which
method and path reach it, who may call it, and how the access log names it; `server.app` dispatches from the
table and `server.transport` logs from it."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlsplit

from server import sources
from server.account import export_account
from server.feedback import record_client_event
from server.models import (
    APIError,
    CreateWorksheet,
    FeedbackEventInput,
    Generate,
    MethodChoice,
    PatchWorksheet,
    PreviewWorksheet,
    RestoreWorksheet,
    ReviseBlock,
    Session,
    StyleInput,
    StyleRollback,
    Transcribe,
    User,
    Worksheet,
)
from server.selfcheck import degraded, health_checks, run_checks
from server.transport import Route
from server.uploads import extract_upload

if TYPE_CHECKING:
    from server.app import Application, Handler

RENDER_SEMAPHORE: threading.BoundedSemaphore = threading.BoundedSemaphore(2)
RENDER_TIMEOUT: float = 10.0
# Figure SVGs for the screen compile in-process and are small; a few at a time keeps a burst of them from
# taking every request thread, without sharing the two slots the document exports hold for seconds.
DIAGRAM_SEMAPHORE: threading.BoundedSemaphore = threading.BoundedSemaphore(4)


def _docx():
    from server.docx_export import build_docx
    return build_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _pdf():
    from server.pdf_export import build_pdf
    return build_pdf, "application/pdf"


def _hwpx():
    from server.hwpx_export import build_hwpx
    return build_hwpx, "application/hwp+zip"


# Exporters load lazily: Typst and the equation converters are only needed when someone downloads a file.
EXPORTS = {"export.docx": _docx, "export.pdf": _pdf, "export.hwpx": _hwpx}


def _figure_loader(app, worksheet: Worksheet | str):
    """The exporters' way to a figure's PNG: the current source's figures are cropped up front, a page at a time."""
    if isinstance(worksheet, str):
        worksheet_id = worksheet
        with app.db.lock:
            row = app.db.connection.execute(
                "SELECT document FROM worksheets WHERE id=?", (worksheet_id,)
            ).fetchone()
        ws = Worksheet.model_validate_json(row["document"]) if row else None
    else:
        ws = worksheet
        worksheet_id = worksheet.id

    doc_hash = ws.source.documentHash if (ws and ws.source) else None
    cache: dict[tuple[str, str], bytes] = {}
    cache_by_asset_id: dict[str, bytes] = {}

    def page_png(number: int) -> bytes | None:
        return app.jobs.page_png(worksheet_id, number)

    if ws and doc_hash:
        wanted = [(problem.id, asset) for problem in ws.problems for asset in problem.assets
                  if asset.source.documentHash == doc_hash]
        for index, img in sources.crops_by_page(page_png, [asset.source for _, asset in wanted]):
            p_id, asset = wanted[index]
            cache[(p_id, asset.id)] = img
            cache_by_asset_id[asset.id] = img

    def loader(problem, asset) -> bytes | None:
        if doc_hash is None or asset.source.documentHash != doc_hash:
            return None
        key = (problem.id, asset.id)
        if key in cache:
            return cache[key]
        if asset.id in cache_by_asset_id:
            return cache_by_asset_id[asset.id]
        for _, img in sources.crops_by_page(page_png, [asset.source]):
            cache[key] = img
            cache_by_asset_id[asset.id] = img
            return img
        return None

    return loader


@contextmanager
def _render_slot(semaphore: threading.BoundedSemaphore = RENDER_SEMAPHORE) -> Iterator[None]:
    """One document render at a time; a second request waits briefly, then is told to retry."""
    if not semaphore.acquire(timeout=RENDER_TIMEOUT):
        raise APIError(429, "render_busy", "다른 문서를 만드는 중이에요. 잠시 뒤 다시 시도해 주세요.")
    try:
        yield
    finally:
        semaphore.release()


def _file_title(worksheet: Worksheet) -> str:
    """The worksheet title as a safe download file name."""
    return "".join(c if c.isalnum() or c in " -_" else "_" for c in worksheet.title).strip() or "worksheet"


def _asset_png(app: Application, user: User, worksheet_id: str, problem_id: str, name: str) -> bytes:
    """A problem's figure, cropped from its source page. The asset must point at the worksheet's current source,
    so a figure from a replaced upload is never served."""
    if not name.endswith(".png"):
        raise APIError(404, "not_found", "그림을 찾을 수 없어요.")
    worksheet = app.worksheets.get(user, worksheet_id)
    problem = next((p for p in worksheet.problems if p.id == problem_id), None)
    if problem is None:
        raise APIError(404, "not_found", "문항을 찾을 수 없어요.")
    asset = next((a for a in problem.assets if a.id == name[:-4]), None)
    if asset is None or worksheet.source is None or worksheet.source.documentHash != asset.source.documentHash:
        raise APIError(404, "not_found", "그림을 찾을 수 없어요.")
    for _, png in sources.crops_by_page(lambda page: app.jobs.page_png(worksheet_id, page), [asset.source]):
        return png
    raise APIError(404, "not_found", "해당 쪽을 찾을 수 없어요.")


def _database_ok(app: Application) -> bool:
    with app.db.lock:
        try:
            app.db.connection.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False


def _send_model(http: Handler, model, status: int = 200) -> None:
    http._send(status, model.model_dump_json().encode())


def _send_json(http: Handler, value: object, *, ascii_only: bool = True) -> None:
    http._send(200, json.dumps(value, ensure_ascii=ascii_only).encode())


# --- health and session --------------------------------------------------------------------------------------

def health(http: Handler, _user: None) -> None:
    app = http.backend.app
    db_ok = _database_ok(app)
    checks = run_checks(app.config)
    http._send(
        200 if db_ok else 503,
        json.dumps({
            "ok": db_ok,
            "generation": app.capabilities.generation,
            # Readiness flags only: health is public, so no paths, versions or error text.
            "checks": {**health_checks(app.config), "db_ok": db_ok},
            "degraded": degraded(checks),
        }).encode(),
    )


def session(http: Handler, user: User) -> None:
    _send_model(http, Session(user=user, capabilities=http.backend.app.capabilities))


# --- account --------------------------------------------------------------------------------------------------

def account_export(http: Handler, user: User) -> None:
    data = export_account(http.backend.app.db, user)
    http._send_attachment(data, "forteachers-export.zip", "application/zip")


# --- figures for the screen, style and feedback ---------------------------------------------------------------

def render_diagram(http: Handler, _user: User) -> None:
    # The screen shows figure blocks as SVG drawn by the same renderer as the exports.
    from pydantic import TypeAdapter

    from server.diagrams import Diagram, DiagramError, render
    body = json.loads(http._json())
    if isinstance(body, dict):
        body.setdefault("kind", "function_graph")  # graphs were sent without their kind before scenes (F8)
    spec = TypeAdapter(Diagram).validate_python(body)
    try:
        with _render_slot(DIAGRAM_SEMAPHORE):
            svg = render(spec, "svg")
        http._send(200, svg, "image/svg+xml")
    except DiagramError as error:
        raise APIError(422, "diagram_failed", "그래프를 그리지 못했어요. 그림 설정을 확인해 주세요.") from error


def style(http: Handler, user: User) -> None:
    _send_json(http, http.backend.app.style.view(user), ascii_only=False)


def save_style(http: Handler, user: User) -> None:
    saved = http.backend.app.style.save(user, StyleInput.model_validate_json(http._json()))
    _send_json(http, saved, ascii_only=False)


def rollback_style(http: Handler, user: User) -> None:
    restored = http.backend.app.style.rollback(user, StyleRollback.model_validate_json(http._json()).version)
    _send_json(http, restored, ascii_only=False)


def approve_proposal(http: Handler, user: User, proposal: str) -> None:
    _send_json(http, http.backend.app.style.approve_proposal(user, unquote(proposal)), ascii_only=False)


def dismiss_proposal(http: Handler, user: User, proposal: str) -> None:
    _send_json(http, http.backend.app.style.dismiss_proposal(user, unquote(proposal)), ascii_only=False)


def feedback_event(http: Handler, user: User) -> None:
    event = FeedbackEventInput.model_validate_json(http._json())
    with http.backend.app.db.transaction() as db:
        record_client_event(db, user, event)
    http._send(204, b"")


# --- worksheets -----------------------------------------------------------------------------------------------

def worksheets(http: Handler, user: User) -> None:
    summaries = [{"id": w.id, "title": w.title, "problemCount": len(w.problems), "updatedAt": w.updatedAt}
                 for w in http.backend.app.worksheets.list(user)]
    _send_json(http, {"worksheets": summaries})


def create_worksheet(http: Handler, user: User) -> None:
    request = CreateWorksheet.model_validate_json(http._json())
    _send_model(http, http.backend.app.worksheets.create(user, request.title), 201)


def worksheet(http: Handler, user: User, identifier: str) -> None:
    _send_model(http, http.backend.app.worksheets.get(user, identifier))


def patch_worksheet(http: Handler, user: User, identifier: str) -> None:
    app = http.backend.app
    result = app.worksheets.patch(user, (identifier, PatchWorksheet.model_validate_json(http._json())))
    app.jobs.prepare(user, identifier)  # an edited problem or a newly chosen audience starts its draft
    _send_model(http, result)


def delete_worksheet(http: Handler, user: User, identifier: str) -> None:
    http.backend.app.worksheets.delete(user, identifier)
    http._send(200, b"{}")


def export(http: Handler, user: User, identifier: str, *, name: str) -> None:
    app = http.backend.app
    edition = http._edition()
    build, mime = EXPORTS[name]()
    with _render_slot():
        document = app.worksheets.get(user, identifier)
        data = build(document, edition, figures=_figure_loader(app, document))
    suffix = "교사용" if edition == "teacher" else "학생용"
    http._send_attachment(data, f"{_file_title(document)}-{suffix}.{name.split('.')[1]}", mime)


def preview(http: Handler, user: User, identifier: str) -> None:
    app = http.backend.app
    edition = http._edition()
    with _render_slot():
        build_pdf, mime = _pdf()
        request = PreviewWorksheet.model_validate_json(http._json())
        document = app.worksheets.get(user, identifier).model_copy(
            update={"title": request.title, "frame": request.frame, "problems": request.problems})
        data = build_pdf(document, edition, preview=True, figures=_figure_loader(app, document))
    http._send_attachment(data, f"{_file_title(document)}-미리보기.pdf", mime, inline=True)


def versions(http: Handler, user: User, identifier: str) -> None:
    _send_json(http, {"versions": http.backend.app.worksheets.list_versions(user, identifier)})


def version(http: Handler, user: User, identifier: str, number: str) -> None:
    if not number.isdecimal():
        raise APIError(404, "not_found", "해당 판본을 찾을 수 없어요.")
    _send_model(http, http.backend.app.worksheets.get_version(user, identifier, int(number)))


def restore(http: Handler, user: User, identifier: str) -> None:
    request = RestoreWorksheet.model_validate_json(http._json())
    _send_model(http, http.backend.app.worksheets.restore(user, (identifier, request)))


def _send_started(http: Handler, job) -> None:
    http._send(202, json.dumps({"jobId": job.id}).encode())


def generate(http: Handler, user: User, identifier: str) -> None:
    _send_started(http, http.backend.app.jobs.start(user, (identifier, Generate.model_validate_json(http._json()))))


def find_figures(http: Handler, user: User, identifier: str) -> None:
    revision = Transcribe.model_validate_json(http._json()).revision
    _send_started(http, http.backend.app.jobs.start_figures(user, identifier, revision))


def transcribe(http: Handler, user: User, identifier: str) -> None:
    app = http.backend.app
    request = Transcribe.model_validate_json(http._json())
    generator = app.jobs.generator
    if generator is None or not hasattr(generator, "transcribe"):
        raise APIError(503, "generation_unavailable", "문항 인식을 사용할 수 없어요. 서버의 생성 연결 설정을 확인해 주세요.")
    _send_started(http, app.jobs.start_transcribe(user, (identifier, request)))


def revise_block(http: Handler, user: User, identifier: str) -> None:
    app = http.backend.app
    request = ReviseBlock.model_validate_json(http._json())
    generator = app.jobs.generator
    if generator is None or not hasattr(generator, "revise"):
        raise APIError(503, "generation_unavailable", "AI 제안을 사용할 수 없어요. 서버의 생성 연결 설정을 확인해 주세요.")
    document, problem, block = app.worksheets.revision_target(user, (identifier, request))
    _send_model(http, generator.revise(user, document, problem, block, request.instruction))


def attach_source(http: Handler, user: User, identifier: str) -> None:
    app = http.backend.app
    expected = app.worksheets.get(user, identifier)
    filename = unquote(http.headers.get("X-File-Name", ""), errors="strict")
    if not app.upload_slots.acquire(blocking=False):
        raise APIError(429, "upload_limit", "다른 문제지를 처리하고 있어요. 잠시 뒤 다시 올려 주세요.")
    try:
        upload = extract_upload(http._body(app.config.max_upload), http.headers.get("Content-Type", ""), filename,
                                text_problems=app.config.text_problems)
    finally:
        app.upload_slots.release()
    result = app.worksheets.attach(user, (expected, upload))
    app.jobs.prepare(user, identifier)  # a text upload's problems are already read
    _send_model(http, result)


def _send_artifact(http: Handler, user: User, identifier: str, page: int | None) -> None:
    body, mime, _name = http.backend.app.worksheets.artifact(user, (identifier, page))
    # PDF/image may be viewed inline; text is never served as active markup.
    http._send(200, body, mime)


def source(http: Handler, user: User, identifier: str) -> None:
    _send_artifact(http, user, identifier, None)


def page(http: Handler, user: User, identifier: str, number: str) -> None:
    if not number.isdecimal():
        raise APIError(404, "not_found", "해당 쪽을 찾을 수 없어요.")
    _send_artifact(http, user, identifier, int(number))


def asset(http: Handler, user: User, identifier: str, problem: str, name: str) -> None:
    http._send(200, _asset_png(http.backend.app, user, identifier, problem, name), mime="image/png",
               cache="private, max-age=3600")


def methods(http: Handler, user: User, identifier: str, problem: str) -> None:
    _send_json(http, http.backend.app.style.methods(user, identifier, problem), ascii_only=False)


def method_feedback(http: Handler, user: User, identifier: str, problem: str) -> None:
    choice = MethodChoice.model_validate_json(http._json())
    _send_json(http, http.backend.app.style.method_feedback(user, identifier, problem, choice))


# --- jobs -----------------------------------------------------------------------------------------------------

def cancel_job(http: Handler, user: User, identifier: str) -> None:
    _send_model(http, http.backend.app.jobs.cancel(user, identifier))


def job_events(http: Handler, user: User, identifier: str) -> None:
    http._events(user, identifier)


def job(http: Handler, user: User, identifier: str) -> None:
    _send_model(http, http.backend.app.jobs.get(user, identifier))


# --- the teacher's agent ---------------------------------------------------------------------------------------

def agent_status(http: Handler, _user: User) -> None:
    """Whether an agent is connected and how much is waiting for it: what the dashboard shows beside its buttons."""
    app = http.backend.app
    _send_json(http, {"provider": app.config.provider, **app.broker.status()})


def _worker(http: Handler) -> tuple[str, str]:
    query = parse_qs(urlsplit(http.path).query)
    name = (query.get("worker", [""])[0] or http.headers.get("X-Agent-Worker", ""))[:64] or "agent"
    return name, query.get("backend", [""])[0][:32]


def agent_next(http: Handler, _user: User) -> None:
    """The next stage request for this worker, held open up to `wait` seconds (20 at most, inside the
    connection's own limit); 204 when there is none."""
    name, backend = _worker(http)
    try:
        wait = float(parse_qs(urlsplit(http.path).query).get("wait", ["0"])[0])
    except ValueError:
        wait = 0.0
    request = http.backend.app.broker.claim(name, backend=backend, wait=min(max(wait, 0.0), 20.0))
    if request is None:
        http._send(204, b"")
    else:
        _send_json(http, request, ascii_only=False)


def agent_image(http: Handler, _user: User, identifier: str) -> None:
    image = http.backend.app.broker.image(identifier)
    if image is None:
        raise APIError(404, "not_found", "요청을 찾을 수 없어요.")
    http._send(200, image[0], image[1])


def agent_answer(http: Handler, _user: User, identifier: str) -> None:
    """A worker's answer: `{"output": {...}}`, or `{"error": code, "message": ...}` when it has none. The run
    that asked checks the output; a rejected one comes back as that stage's next request. The response says what
    the check made of it when that is known quickly: `{"verdict": "accepted" | "rejected" | "pending", "reason"}`."""
    name, _backend = _worker(http)
    answer = json.loads(http._json())
    if not isinstance(answer, dict):
        raise APIError(422, "invalid_input", "요청 형식이 올바르지 않아요.")
    app = http.backend.app
    if not app.broker.answer(identifier, name, answer):
        raise APIError(409, "request_gone", "이 요청은 이미 끝났거나 다른 에이전트로 넘어갔어요.")
    # The run's check of this answer usually ends within a second or two; the worker is told when it does inside
    # the short wait (config.agent_verdict_wait), otherwise "pending". `verdict_wait` in the query may shorten it
    # (0: do not wait), never lengthen it.
    wait = app.config.agent_verdict_wait
    try:
        wait = min(wait, max(0.0, float(parse_qs(urlsplit(http.path).query).get("verdict_wait", [wait])[0])))
    except ValueError:
        pass
    _send_json(http, app.broker.verdict(identifier, wait), ascii_only=False)


# How the access log names the routes that share a shape: every download, and every one-word action.
_FILE = "/api/worksheets/{id}/{file}"
_ACTION = "/api/worksheets/{id}/{action}"

# "open" is answered before any check and "agent" routes take a worker's token; every other route is the
# dashboard's. `log=None` routes are logged by the request's own path, as they were before this table.
ROUTES: tuple[Route, ...] = (
    Route("GET", "/api/health", health, access="open"),
    Route("GET", "/api/session", session),
    Route("GET", "/api/account/export", account_export),
    Route("GET", "/api/agent/status", agent_status),
    Route("GET", "/api/agent/next", agent_next, access="agent"),
    Route("GET", "/api/agent/requests/{id}/image", agent_image, access="agent"),
    Route("POST", "/api/agent/requests/{id}/answer", agent_answer, access="agent"),
    Route("POST", "/api/diagrams/render", render_diagram),
    Route("GET", "/api/style", style),
    Route("PUT", "/api/style", save_style),
    Route("POST", "/api/style/rollback", rollback_style),
    Route("POST", "/api/style/proposals/{id}/approve", approve_proposal, log=None),
    Route("POST", "/api/style/proposals/{id}/dismiss", dismiss_proposal, log=None),
    Route("POST", "/api/feedback-events", feedback_event),
    Route("GET", "/api/worksheets", worksheets),
    Route("POST", "/api/worksheets", create_worksheet),
    Route("GET", "/api/worksheets/{id}", worksheet),
    Route("PATCH", "/api/worksheets/{id}", patch_worksheet),
    Route("DELETE", "/api/worksheets/{id}", delete_worksheet),
    Route("GET", "/api/worksheets/{id}/export.docx", partial(export, name="export.docx"), log=_FILE),
    Route("GET", "/api/worksheets/{id}/export.pdf", partial(export, name="export.pdf"), log=_FILE),
    Route("GET", "/api/worksheets/{id}/export.hwpx", partial(export, name="export.hwpx"), log=_FILE),
    Route("POST", "/api/worksheets/{id}/preview.pdf", preview, log=_FILE),
    Route("GET", "/api/worksheets/{id}/versions", versions, log=_ACTION),
    Route("GET", "/api/worksheets/{id}/versions/{n:int}", version),
    Route("POST", "/api/worksheets/{id}/restore", restore, log=_ACTION),
    Route("POST", "/api/worksheets/{id}/generate", generate, log=_ACTION),
    Route("POST", "/api/worksheets/{id}/figures", find_figures, log=_ACTION),
    Route("POST", "/api/worksheets/{id}/transcribe", transcribe, log=_ACTION),
    Route("POST", "/api/worksheets/{id}/revise-block", revise_block, log=_ACTION),
    Route("POST", "/api/worksheets/{id}/source", attach_source, log=_ACTION),
    Route("GET", "/api/worksheets/{id}/source", source, log=_ACTION),
    Route("GET", "/api/worksheets/{id}/pages/{n:int}", page),
    Route("GET", "/api/worksheets/{id}/problems/{pid}/assets/{name}", asset),
    Route("GET", "/api/worksheets/{id}/problems/{pid}/methods", methods, log=None),
    Route("POST", "/api/worksheets/{id}/problems/{pid}/method-feedback", method_feedback, log=None),
    Route("POST", "/api/jobs/{id}/cancel", cancel_job),
    Route("GET", "/api/jobs/{id}/events", job_events),
    Route("GET", "/api/jobs/{id}", job),
)
