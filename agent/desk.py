#!/usr/bin/env python3
"""The dashboard's work, from a shell: what a teacher does on screen, an agent can do in a conversation.

    list                       the worksheets
    new TITLE [FILE|--text T]  a worksheet, from a file (PDF, image, 한글, Word) or typed problems

ID may be the whole id, its first few characters (as `list` prints them) or the worksheet's exact title.
    open ID                    the whole worksheet as a file to read and edit
    save ID [FILE]             the edited file back; the server re-checks what changed
    read ID                    read the pages into problems        (a job the agent then answers: ./ft next)
    make ID [NUMBER ...]       make the explanations               (a job the agent then answers: ./ft next)
    job JOB                    how a job is going
    page ID N [FILE]           one page of the source as an image
    export ID pdf|docx|hwpx    the finished document
    versions ID / restore ID N earlier saves, and going back to one
    delete ID

These are the same routes the dashboard calls, so the same rules hold: an edited formula is checked again, an edit
takes the approval off, and only checked explanations are printed. Python's standard library only.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import mimetypes
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reach  # the sibling modules, found through the path set above
import term
from worker import server_url

UPLOADS = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
           ".webp": "image/webp", ".heic": "image/heic", ".heif": "image/heif", ".txt": "text/plain",
           ".hwp": "application/x-hwp", ".hwpx": "application/hwp+zip", ".doc": "application/msword",
           ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
STATUS = {"approved": "승인", "draft": "초안"}
SHORT_ID = 8  # characters of an id `list` prints; any unique prefix works
# Who the explanations are written for: a copy of AUDIENCE_IDS in server/models.py with the labels the dashboard
# shows (agent/ imports no server code; server/tests/test_agent_desk.py keeps the ids equal).
AUDIENCES = {"m1s1": "중1-1", "m1s2": "중1-2", "m1": "중1 전체", "m2s1": "중2-1", "m2s2": "중2-2", "m2": "중2 전체",
             "m3s1": "중3-1", "m3s2": "중3-2", "m3": "중3 전체", "h1s1": "고1-1", "h1s2": "고1-2", "h1": "고1 전체",
             "h2s1": "고2-1", "h2s2": "고2-2", "h2": "고2 전체", "h3": "고3·수능"}
AUDIENCE_LIST = ", ".join(f"{name}={label}" for name, label in AUDIENCES.items())


class Refused(Exception):
    """A command that cannot go on, already explained: `problem` is printed as the cause and the next step. The server's
    own refusals start with "서버가 받지 않았어요"; a worksheet that a local lookup did not find does not."""

    def __init__(self, problem: reach.Problem):
        super().__init__(problem.cause)
        self.problem = problem


# What to do after the server refused a request, by the error's code (the server's sentence says why): one status
# covers unlike refusals (409 is a save conflict, a running job and a worksheet with nothing approved). ID becomes
# the worksheet's id when the request named one.
NEXT_STEP = {
    "not_found": "./ft list 로 해설지가 아직 있는지, ID가 맞는지 확인해 주세요.",
    "revision_conflict": "다른 곳에서 먼저 저장했어요. ./ft open ID 로 새 판을 받아 다시 고친 뒤 저장해 주세요.",
    "not_exportable": ("./ft open ID 로 해설을 선생님과 확인하고, 선생님이 승인하라고 한 문항만 status를 approved로 바꿔 "
                       "./ft save ID --approve 로 저장한 뒤 다시 내보내 주세요. 승인은 선생님이 정해요."),
    "job_active": "./ft next 로 남은 요청에 답하고, ./ft job 작업ID --wait 60 으로 작업이 끝난 것을 확인한 뒤 다시 실행해 주세요.",
    "already_explained": ("선생님이 다시 만들라고 했을 때만 ./ft make ID 번호 --again 으로 지금 해설을 지우고 만들어요. "
                          "지운 판은 ./ft versions ID 와 ./ft restore 로 되돌릴 수 있어요."),
    "audience_required": f"./ft make ID --audience 대상 으로 해설 대상을 정해 다시 실행해 주세요. 대상: {AUDIENCE_LIST}.",
}
# Refusals without a code of their own above, by status.
NEXT_STEP_BY_STATUS = {404: NEXT_STEP["not_found"],
                       409: "서버의 말대로 한 뒤 다시 실행해 주세요. 해설지가 바뀌었을 수 있으니 ./ft open ID 로 지금 상태를 확인해요.",
                       429: "잠시 뒤 다시 실행해 주세요."}


def next_step(status: int, code: object, path: str) -> str:
    """The line after "다음:" for a refusal, with the worksheet's id written in when the path holds it."""
    step = (NEXT_STEP.get(code) if isinstance(code, str) else None) or NEXT_STEP_BY_STATUS.get(status) or (
        "./ft logs 로 서버 기록을 확인해 주세요." if status >= 500 else "위 문장대로 고친 뒤 다시 실행해 주세요.")
    parts = path.split("?", 1)[0].split("/")
    if parts[:3] == ["", "api", "worksheets"] and len(parts) > 3 and parts[3]:
        step = step.replace(" ID ", f" {parts[3]} ")
    return step


def call(method: str, path: str, body=None, *, raw: bytes | None = None, headers: dict | None = None,
         timeout: float = 180):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    request = urllib.request.Request(server_url() + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content, kind = response.read(), response.headers.get_content_type()
    except urllib.error.HTTPError as error:
        text = error.read()
        blocked = reach.http_problem(error.code, text, server_url())
        if blocked:  # a sandbox proxy's answer, not the server's
            raise reach.Unreachable(blocked) from None
        try:
            said = json.loads(text)["error"]
            message, code = said["message"], said.get("code")
        except (ValueError, KeyError, TypeError, AttributeError):
            message = code = None
        if not isinstance(message, str) or not message:  # not the server's own answer: no raw HTML on screen
            raise Refused(reach.server_answer(error.code, text, server_url())) from None
        raise Refused(reach.Problem("refused", f"서버가 받지 않았어요: {message} ({error.code})",
                                    [next_step(error.code, code, path)])) from None
    return json.loads(content) if kind == "application/json" and content else content


def resolve(identifier: str) -> str:
    """The worksheet an ID names: its whole id, a unique start of it, or its exact title. A person types the eight
    characters `list` prints; an agent may pass the whole id."""
    rows = call("GET", "/api/worksheets")["worksheets"]
    if any(row["id"] == identifier for row in rows):
        return identifier
    found = [row for row in rows if row["id"].startswith(identifier)] if len(identifier) >= 4 else []
    found = found or [row for row in rows if row["title"] == identifier]
    if len(found) == 1:
        return found[0]["id"]
    if not found:
        raise Refused(reach.Problem("lookup", f"'{identifier}'에 맞는 해설지가 없어요.",
                                    ["./ft list 로 ID(앞 8글자)나 제목을 확인해 주세요."]))
    names = ", ".join(f"{row['id'][:SHORT_ID]} {row['title']}" for row in found[:5])
    raise Refused(reach.Problem("lookup", f"'{identifier}'에 맞는 해설지가 여럿이에요({names}).",
                                ["ID를 더 길게 적어 주세요(./ft list 에 나온 8글자나 전체 id)."]))


def local_time(stamp: str) -> str:
    """A server time (ISO, UTC) as this computer's local time, the way the dashboard shows it."""
    try:
        moment = datetime.datetime.fromisoformat(stamp)  # the server writes +00:00, which Python 3.9 reads too
    except (AttributeError, ValueError):
        return str(stamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)  # noqa: UP017 - datetime.UTC needs 3.11; macOS ships 3.9
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def folder(identifier: str) -> Path:
    path = ROOT / ".forteachers" / "worksheets" / identifier
    path.mkdir(parents=True, exist_ok=True)
    return path


def label(problem: dict) -> str:
    """How a problem is named: "24번", or "미적분 24번" when the source names its section, which is what tells apart
    the numbers a paper repeats (a CSAT paper's 23 to 30). The server's reasons.problem_label has the same rule."""
    subject = (problem.get("subject") or "").strip()
    return f"{subject} {problem['number']}번" if subject else f"{problem['number']}번"


def outline(worksheet: dict) -> str:
    """The worksheet at a glance: each problem, its state, and its blocks by id."""
    lines = [(f"# {worksheet['title']}  (id {worksheet['id']}, revision {worksheet['revision']}, "
              f"양식 {worksheet['frame']}, 대상 {worksheet['audience']})")]
    for problem in worksheet["problems"]:
        solution = problem.get("solution")
        state = "해설 없음" if not solution else STATUS.get(solution["status"], solution["status"])
        text = " ".join(problem["text"].split())
        lines.append(f"\n## {label(problem)}  [{state}]  problems[].id = {problem['id']}"
                     f"{'' if problem.get('confirmed') else '  (문항 확인 전)'}")
        lines.append(f"문제: {text[:160]}{'…' if len(text) > 160 else ''}")
        if not solution:
            continue
        lines.append(f"답: {solution['finalAnswer']}")
        for check in solution.get("checks", []):
            if check["status"] != "pass":
                lines.append(f"  ! {check['status']}: {check['message']}")
        for block in solution.get("document", []):
            body = " ".join((block.get("body") or "").split())
            marks = "".join(mark for mark, on in ((" 잠금", block.get("locked")), (" 교사용", block.get("edition") == "teacher")) if on)
            lines.append(f"  - [{block['kind']}{marks}] id={block['id']}  {block.get('heading') or ''}")
            if body:
                lines.append(f"      {body[:200]}{'…' if len(body) > 200 else ''}")
            if block.get("latex"):
                lines.append(f"      수식: {block['latex'][:160]}")
    return "\n".join(lines) + "\n"


def write_out(worksheet: dict) -> Path:
    path = folder(worksheet["id"])
    (path / "worksheet.json").write_text(json.dumps(worksheet, ensure_ascii=False, indent=1))
    (path / "outline.md").write_text(outline(worksheet))
    return path


def listing(_args) -> int:
    rows = call("GET", "/api/worksheets")["worksheets"]
    if not rows:
        print("해설지가 아직 없어요. ./ft new 로 만들 수 있어요.")
    if rows and term.enabled():
        print(term.table(["ID", "문항", "고친 때", "제목"],
                         [[row["id"][:SHORT_ID], f"{row['problemCount']}", local_time(row["updatedAt"]), row["title"]] for row in rows],
                         right={1}, styles={0: ("cyan",)}, max_width=shutil.get_terminal_size().columns))
        print(term.hint("열기: ./ft open ID   새로 만들기: ./ft new 제목 파일"))
        return 0
    for row in rows:
        print(f"{row['id'][:SHORT_ID]}  {row['title']}  ({row['problemCount']}문항, {local_time(row['updatedAt'])})")
    return 0


def new(args) -> int:
    upload = None
    if args.file:  # read before the worksheet exists: a wrong path must not leave an empty worksheet behind
        source = Path(args.file).expanduser()
        mime = UPLOADS.get(source.suffix.lower()) or mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        upload = mime, source.read_bytes(), source.name
    elif args.text:
        upload = "text/plain", args.text.encode(), "problems.txt"
    worksheet = call("POST", "/api/worksheets", {"title": args.title})
    if upload:
        mime, data, name = upload
        try:
            worksheet = call("POST", f"/api/worksheets/{worksheet['id']}/source", raw=data, timeout=600,
                             headers={"Content-Type": mime, "X-File-Name": urllib.parse.quote(name)})
        except (Refused, OSError):
            with contextlib.suppress(Refused, OSError):  # the upload's own failure is the one to report
                call("DELETE", f"/api/worksheets/{worksheet['id']}")
            raise
    path = write_out(worksheet)
    unread = (worksheet.get("source") or {}).get("unreadable")
    print(json.dumps({"id": worksheet["id"], "problems": len(worksheet["problems"]), "outline": str(path / "outline.md"),
                      "next": f"./ft read {worksheet['id']}" if unread else f"./ft open {worksheet['id']}"},
                     ensure_ascii=False, indent=1))
    return 0


def open_(args) -> int:
    worksheet = call("GET", f"/api/worksheets/{args.id}")
    path = write_out(worksheet)
    print(outline(worksheet))
    print(json.dumps({"edit": str(path / "worksheet.json"), "outline": str(path / "outline.md"),
                      "then_run": f"./ft save {args.id}"}, ensure_ascii=False, indent=1))
    return 0


def _states(worksheet: dict) -> dict[str, str]:
    return {p["id"]: (p["solution"]["status"] if p.get("solution") else "none") for p in worksheet["problems"]}


def save(args) -> int:
    path = Path(args.file) if args.file else folder(args.id) / "worksheet.json"
    edited = reach.read_json(path, "고친 파일", f"./ft open {args.id} 로 다시 내려받거나, 고친 곳을 바로잡은 뒤 다시 저장해 주세요.")
    if edited is None:
        return 2
    before = call("GET", f"/api/worksheets/{args.id}")
    was = _states(before)
    newly = [label(p) for p in edited.get("problems", [])
             if (p.get("solution") or {}).get("status") == "approved" and was.get(p["id"]) != "approved"]
    if newly and not args.approve:
        reach.report(reach.Problem("approval", f"{', '.join(newly)}을 승인으로 바꾸려 해요. 승인은 선생님이 정해요.",
                                   [(f"선생님이 승인하라고 했다면 ./ft save {args.id} --approve 로 다시 실행하고, 아니면 "
                                     "status를 draft로 두세요.")]))
        return 5
    body = {key: edited[key] for key in ("revision", "title", "frame", "audience", "problems") if key in edited}
    after = call("PATCH", f"/api/worksheets/{args.id}", body)
    write_out(after)
    now = _states(after)
    print(f"저장했어요. revision {after['revision']}")
    for problem in after["problems"]:
        was_state, state = was.get(problem["id"], "new"), now[problem["id"]]
        wanted = next((p for p in edited["problems"] if p["id"] == problem["id"]), {})
        wanted_state = (wanted.get("solution") or {}).get("status", "none") if wanted else "none"
        notes = []
        if was_state != state:
            notes.append(f"{was_state} → {state}")
        if wanted_state != state:
            notes.append("서버가 상태를 바꿨어요(고친 내용 때문에 해설이 지워졌거나 승인이 풀렸어요)")
        notes += [f"{check['status']}: {check['message']}" for check in (problem.get("solution") or {}).get("checks", [])
                  if check["status"] != "pass"]
        if notes:
            print(f"  {label(problem)}: " + " | ".join(notes))
    print(f"다시 볼 파일: {folder(args.id) / 'outline.md'}")
    return 0


def _start(path: str, body: dict, what: str) -> int:
    job = call("POST", path, body)
    print(json.dumps({"job": job["jobId"], "what": what,
                      "answer_with": "./ft next  (요청이 끝날 때까지 반복; ./ft worker 가 켜져 있으면 저절로 답해요)",
                      "then_check": f"./ft job {job['jobId']}"}, ensure_ascii=False, indent=1))
    return 0


def read(args) -> int:
    worksheet = call("GET", f"/api/worksheets/{args.id}")
    return _start(f"/api/worksheets/{args.id}/transcribe", {"revision": worksheet["revision"]}, "쪽 읽기")


def picked(problem: dict, wanted: set[str]) -> bool:
    """Whether a problem is one of the wanted: by number (23: every 23), or by subject and number (미적분:29) when a
    paper repeats numbers under its electives."""
    subject = (problem.get("subject") or "").strip()
    return problem["number"] in wanted or bool(subject) and f"{subject}:{problem['number']}" in wanted


def make(args) -> int:
    worksheet = call("GET", f"/api/worksheets/{args.id}")
    wanted = set(args.numbers)
    chosen = [p for p in worksheet["problems"] if not wanted or picked(p, wanted)]
    missing = {token for token in wanted if not any(picked(p, {token}) for p in chosen)}
    if missing or not chosen:
        reach.report(reach.Problem("numbers", f"없는 문항 번호예요: {', '.join(sorted(missing))}." if missing else
                                   "이 해설지에는 아직 문항이 없어요.",
                                   [f"./ft open {args.id} 로 문항 번호를 확인해 주세요." if missing else
                                    f"문제지를 올리거나(./ft new) 쪽을 읽은 뒤(./ft read {args.id}) 다시 실행해 주세요."]))
        return 2
    # --again: the chosen explanations are removed in the same save, since a draft never replaces one (the earlier
    # save stays in ./ft versions).
    again = bool(getattr(args, "again", False)) and any(p.get("solution") for p in chosen)
    if again or any(not p.get("confirmed") for p in chosen) or worksheet.get("audience") == "auto" and args.audience is None:
        for problem in chosen:
            problem["confirmed"] = True
            if again:
                problem["solution"] = None
        body = {"revision": worksheet["revision"], "problems": worksheet["problems"]}
        if args.audience:
            body["audience"] = args.audience
        worksheet = call("PATCH", f"/api/worksheets/{args.id}", body)
    elif args.audience and args.audience != worksheet.get("audience"):
        worksheet = call("PATCH", f"/api/worksheets/{args.id}", {"revision": worksheet["revision"], "audience": args.audience})
    ids = [p["id"] for p in worksheet["problems"] if not wanted or picked(p, wanted)]
    return _start(f"/api/worksheets/{args.id}/generate", {"revision": worksheet["revision"], "problemIds": ids},
                  f"해설 만들기 {len(ids)}문항")


JOB_NAMES = {"generate": "해설", "transcribe": "쪽 읽기", "figures": "그림 찾기"}
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def job(args) -> int:
    started = time.monotonic()
    deadline = started + args.wait
    live = args.wait > 0 and term.enabled(sys.stderr)
    tick = 0
    while True:
        state = call("GET", f"/api/jobs/{args.job}")
        if state["state"] in ("completed", "failed") or time.monotonic() >= deadline:
            break
        if live:  # one line rewritten in place on the terminal; the JSON below is what a script or agent reads
            spent = int(time.monotonic() - started)
            unit = "문항" if state.get("kind") == "generate" else "쪽"
            sys.stderr.write(f"\r\x1b[2K{term.paint(SPINNER[tick % len(SPINNER)], 'cyan', stream=sys.stderr)} "
                             f"{JOB_NAMES.get(state.get('kind'), '작업')} {state.get('completed', 0)}/{state.get('total', 0)}{unit}"
                             f" {term.paint(f'· {spent // 60}분 {spent % 60:02d}초', 'muted', stream=sys.stderr)}")
            sys.stderr.flush()
            tick += 1
        time.sleep(2)
    if live:
        sys.stderr.write("\r\x1b[2K")
        done = state["state"] == "completed"
        sys.stderr.write(f"{term.mark('ok' if done else 'fail' if state['state'] == 'failed' else 'wait', sys.stderr)} "
                         f"{JOB_NAMES.get(state.get('kind'), '작업')} {state.get('completed', 0)}/{state.get('total', 0)}"
                         f" {'끝났어요' if done else '멈췄어요' if state['state'] == 'failed' else '아직 하는 중이에요'}\n")
    shown = {key: state.get(key) for key in ("state", "kind", "completed", "total", "message", "missed") if key in state}
    if shown.get("missed") and state.get("worksheetId"):  # a missed problem by its name, not only its id
        with contextlib.suppress(Refused, OSError, KeyError, TypeError):
            names = {p["id"]: label(p) for p in call("GET", f"/api/worksheets/{state['worksheetId']}")["problems"]}
            shown["missed"] = [{"problem": names.get(item.get("problemId"), "?"), **item} for item in shown["missed"]]
    print(json.dumps(shown, ensure_ascii=False, indent=1))
    return 0 if state["state"] != "failed" else 1


def page(args) -> int:
    data = call("GET", f"/api/worksheets/{args.id}/pages/{args.number}")
    path = Path(args.file) if args.file else folder(args.id) / f"page-{args.number}.png"
    path.write_bytes(data)
    print(path)
    return 0


def export(args) -> int:
    edition = "?edition=student" if args.student else ""
    data = call("GET", f"/api/worksheets/{args.id}/export.{args.format}{edition}", timeout=600)
    path = Path(args.out) if args.out else folder(args.id) / f"export-{'student' if args.student else 'teacher'}.{args.format}"
    path.write_bytes(data)
    print(path)
    return 0


def versions(args) -> int:
    rows = call("GET", f"/api/worksheets/{args.id}/versions")["versions"]
    if rows and term.enabled():
        print(term.table(["판", "저장한 때", "문항", "승인"],
                         [[f"{row['revision']}", local_time(row["updatedAt"]), f"{row['problemCount']}", f"{row['approvedCount']}"] for row in rows],
                         right={0, 2, 3}, styles={0: ("cyan",)}))
        print(term.hint(f"되돌리기: ./ft restore {args.id[:SHORT_ID]} 판"))
        return 0
    for row in rows:
        print(f"revision {row['revision']}  {local_time(row['updatedAt'])}  "
              f"{row['problemCount']}문항, 승인 {row['approvedCount']}")
    return 0


def restore(args) -> int:
    worksheet = call("GET", f"/api/worksheets/{args.id}")
    after = call("POST", f"/api/worksheets/{args.id}/restore", {"revision": worksheet["revision"], "fromRevision": args.version})
    write_out(after)
    print(f"revision {args.version}의 내용으로 되돌렸어요. 지금 revision {after['revision']}")
    return 0


def delete(args) -> int:
    if not args.yes:
        reach.report(reach.Problem("confirm", "지우면 되돌릴 수 없어서 아직 지우지 않았어요.",
                                   [f"선생님이 지우라고 했다면 ./ft delete {args.id} --yes 로 다시 실행해 주세요."]))
        return 5
    call("DELETE", f"/api/worksheets/{args.id}")
    print("지웠어요.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = term.Parser(prog="./ft", description="ForTeachers 해설지 작업")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list").set_defaults(handler=listing)
    adder = commands.add_parser("new")
    adder.add_argument("title", metavar="제목")
    adder.add_argument("file", nargs="?", metavar="파일")
    adder.add_argument("--text", metavar="문제", help="파일 대신 직접 쓴 문제")
    adder.set_defaults(handler=new)
    for name, handler in (("open", open_), ("read", read), ("versions", versions)):
        one = commands.add_parser(name)
        one.add_argument("id", metavar="ID")
        one.set_defaults(handler=handler)
    saver = commands.add_parser("save")
    saver.add_argument("id", metavar="ID")
    saver.add_argument("file", nargs="?", metavar="파일")
    saver.add_argument("--approve", action="store_true", help="선생님이 승인하라고 한 문항의 승인을 저장")
    saver.set_defaults(handler=save)
    maker = commands.add_parser("make")
    maker.add_argument("id", metavar="ID")
    maker.add_argument("numbers", nargs="*", metavar="번호",
                       help="문항 번호(없으면 전부). 번호가 과목마다 겹치면 과목:번호 (예: 미적분:29)")
    maker.add_argument("--again", action="store_true",
                       help="이미 해설이 있는 문항의 해설을 지우고 다시 만들기(지난 판은 ./ft versions 로 되돌릴 수 있어요)")
    maker.add_argument("--audience", metavar="대상", choices=tuple(AUDIENCES),
                       help=f"해설 대상(시험지의 학년·학기): {AUDIENCE_LIST}. 없으면 해설지에 정해진 것")
    maker.set_defaults(handler=make)
    watcher = commands.add_parser("job")
    watcher.add_argument("job", metavar="작업ID")
    watcher.add_argument("--wait", type=float, default=0, metavar="초", help="끝날 때까지 기다릴 시간(초)")
    watcher.set_defaults(handler=job)
    pager = commands.add_parser("page")
    pager.add_argument("id", metavar="ID")
    pager.add_argument("number", type=int, metavar="쪽")
    pager.add_argument("file", nargs="?", metavar="파일")
    pager.set_defaults(handler=page)
    exporter = commands.add_parser("export")
    exporter.add_argument("id", metavar="ID")
    exporter.add_argument("format", choices=("pdf", "docx", "hwpx"), metavar="형식")
    exporter.add_argument("--student", action="store_true", help="학생용 판본")
    exporter.add_argument("-o", "--out", metavar="파일", help="저장할 파일(기본 .forteachers/worksheets/ID/)")
    exporter.set_defaults(handler=export)
    back = commands.add_parser("restore")
    back.add_argument("id", metavar="ID")
    back.add_argument("version", type=int, metavar="판", help="되돌아갈 revision (./ft versions 의 값)")
    back.set_defaults(handler=restore)
    remover = commands.add_parser("delete")
    remover.add_argument("id", metavar="ID")
    remover.add_argument("--yes", action="store_true", help="선생님이 지우라고 했을 때만")
    remover.set_defaults(handler=delete)
    args = parser.parse_args(argv)
    try:
        if getattr(args, "id", None):
            args.id = resolve(args.id)
        return args.handler(args)
    except Refused as error:  # the server said no, or a local lookup found no worksheet
        reach.report(error.problem)
        return 1
    except OSError as error:  # no answer from the server (off, or a sandbox in the way) or a file that could not be written
        reach.report(reach.problem_of(error, server_url()))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
