#!/usr/bin/env python3
"""The teacher's side of ForTeachers: takes stage requests from the local server and answers them with an AI
the teacher already pays for.

    python3 agent/worker.py run [--backend claude|codex] [--parallel 2]   # answer requests until stopped
    python3 agent/worker.py next [--wait 600]                             # for an agent: take one request
    python3 agent/worker.py answer <id> <answer.json>                     # for an agent: hand its answer back
    python3 agent/worker.py status
    python3 agent/worker.py report [usage.jsonl]                          # what the requests so far used
    python3 agent/worker.py usage                                         # how full the subscription is now

Every answered request adds one line of sizes, times and token counts (never the problem or the answer) to
`.forteachers/usage.jsonl`; `report` adds them up per stage and per problem, which is how a worksheet's use of the
teacher's subscription is measured.

`run` drives `claude -p` or `codex exec` once per request: the stage's instructions and input go in, the JSON the
stage's schema describes comes out. `next` and `answer` are the same exchange done by hand, for an agent that reads
the request files and writes the answer itself (skills/forteachers/SKILL.md).

The server checks every answer (schema, then the mathematics); a rejected one comes back as a new request whose
input carries `repair_feedback`. This file needs only Python's standard library.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "agent") not in sys.path:  # the sibling modules (reach, term), also when a test loads this file by path
    sys.path.insert(0, str(ROOT / "agent"))
import reach  # needs the path above

DEFAULT_URL = "http://127.0.0.1:8030"
POLL_SECONDS = 20
QUOTA_WORDS = ("quota", "rate limit", "usage limit", "hit your", "limit reached")


class WorkerError(Exception):
    """An answer could not be made; `code` is what the server is told."""

    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


# --- the server ---------------------------------------------------------------------------------------------------

def server_url() -> str:
    return os.environ.get("FORTEACHERS_URL", DEFAULT_URL).rstrip("/")


def token() -> str:
    """The server writes its agent token into its data folder; a worker on the same machine reads it there."""
    given = os.environ.get("FORTEACHERS_TOKEN", "").strip()
    if given:
        return given
    path, value, error = reach.find_token()
    if error is not None:  # a sandbox that hides data/, or the file's mode; the value is never printed
        raise SystemExit(reach.render(reach.token_problem(path, error), sys.stderr))
    if value is None:
        raise SystemExit(reach.render(reach.token_problem(ROOT / "data" / "agent-token"), sys.stderr))
    return value


def call(method: str, path: str, body: dict | None = None, *, timeout: float = 30) -> tuple[int, bytes, str]:
    request = urllib.request.Request(
        server_url() + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), response.headers.get_content_type()
    except urllib.error.HTTPError as error:
        body = error.read()
        problem = reach.http_problem(error.code, body, server_url())
        if problem:  # a rejected token, or a sandbox proxy answering for the server
            raise reach.Unreachable(problem) from None
        return error.code, body, error.headers.get_content_type()


def claim(worker: str, backend: str, wait: float) -> dict | None:
    status, body, _ = call("GET", f"/api/agent/next?wait={wait:g}&worker={worker}&backend={backend}", timeout=wait + 15)
    if status == 204:
        return None
    if status != 200:  # reached, but answered with an error: the cause and the server's log, never "not reached"
        raise reach.Unreachable(reach.server_answer(status, body, server_url()))
    try:
        return json.loads(body)
    except ValueError:
        raise reach.Unreachable(reach.Problem(
            "server-error", f"서버 주소({server_url()})에서 ForTeachers가 아닌 답이 왔어요.",
            ["FORTEACHERS_URL 과 포트에 다른 프로그램이 있지 않은지 ./ft doctor 로 확인해 주세요."])) from None


def fetch_image(request: dict) -> tuple[bytes, str] | None:
    if not request.get("image"):
        return None
    status, body, mime = call("GET", f"/api/agent/requests/{request['id']}/image")
    if status != 200:
        raise reach.Unreachable(reach.server_answer(status, body, server_url()))
    return body, mime


def deliver(request_id: str, worker: str, answer: dict) -> tuple[bool, dict]:
    """Hands an answer over: whether the server took it, and what it said about it. A server that checks the answer
    before it replies says `{"verdict": "accepted" | "rejected" | "pending", "reason": ...}`; an older one says `{}`."""
    status, body, _ = call("POST", f"/api/agent/requests/{request_id}/answer?worker={worker}", answer)
    try:
        said = json.loads(body or b"{}")
    except ValueError:
        said = None
    return status == 200, said if status == 200 and isinstance(said, dict) else {}


def send(request_id: str, worker: str, answer: dict) -> bool:
    return deliver(request_id, worker, answer)[0]


# --- backends: one model call per request ---------------------------------------------------------------------------

def _run(command: list[str], stdin: str, cwd: str, timeout: float, name: str) -> subprocess.CompletedProcess:
    try:
        done = subprocess.run(command, input=stdin, capture_output=True, text=True, cwd=cwd, timeout=timeout,
                              env={**os.environ, "NO_COLOR": "1", "PWD": cwd}, check=False)
    except subprocess.TimeoutExpired:
        raise WorkerError("timeout", f"{name}가 {timeout:.0f}초 안에 답하지 않았어요") from None
    except OSError as error:
        raise WorkerError("unsupported", f"{name}를 실행하지 못했어요({reach.problem_of(error).cause})") from None
    if done.returncode != 0:
        tail = ((done.stderr or done.stdout).strip().splitlines() or [""])[-1][:200]
        text = (done.stderr + done.stdout).lower()
        raise WorkerError("quota" if any(word in text for word in QUOTA_WORDS) else "network",
                          f"{name}가 {done.returncode}로 끝났어요: {tail}")
    return done


class Claude:
    """`claude -p` with no tools, settings, MCP servers or session files: only the stage's text in, JSON out."""

    name = "claude"
    MODELS = (("haiku", "haiku"), ("opus", "opus"), ("sonnet", "sonnet"))
    EFFORTS = ("low", "medium", "high", "xhigh", "max")

    def __init__(self, model: str | None, timeout: float):
        self.model, self.timeout = model, timeout
        self.executable = shutil.which("claude")
        if self.executable is None:
            raise SystemExit("claude 명령을 찾지 못했어요. Claude Code를 설치하고 로그인한 뒤 다시 실행해 주세요.")

    def _model(self, hint: dict) -> str:
        if self.model:
            return self.model
        wanted = str(hint.get("model") or "")
        return next((ours for word, ours in self.MODELS if word in wanted), "sonnet")

    # The sentence the engine adds to a stage's task on a repair (stage_execution.REPAIR_TASK). Left in the system
    # prompt it made every repair call miss the cache the first call wrote; it goes before the user text instead.
    REPAIR_TASK = (" Your previous output was rejected; repair_feedback lists the verifier's reasons. Fix every listed "
                   "problem and return the complete output again.")

    @staticmethod
    def _split(request: dict) -> tuple[str, str]:
        """The system prompt and the user text. What many calls of a stage send unchanged (request["shared"]: the
        contract, the method catalog, the audience guide, the semester's standards) goes behind the instructions,
        where Claude Code caches it: an extract call was 11k input tokens of which the problem itself was a few
        hundred, all at full price on every problem (measured 2026-12-04). A different semester is another cached
        prompt. The model reads the same keys and values either way."""
        instructions, note = request["instructions"], ""
        if Claude.REPAIR_TASK in instructions:
            instructions, note = instructions.replace(Claude.REPAIR_TASK, "", 1), Claude.REPAIR_TASK.strip() + "\n\n"
        try:
            context = json.loads(request["input"])
        except ValueError:
            context = None
        keys = [key for key in request.get("shared") or [] if isinstance(context, dict) and key in context]
        if not keys or len(keys) == len(context):
            return instructions, note + request["input"]
        # In the server's order, most stable first; the order is fixed per stage, so the prefix still repeats.
        common = json.dumps({key: context[key] for key in keys}, ensure_ascii=False)
        rest = json.dumps({key: value for key, value in context.items() if key not in keys}, ensure_ascii=False,
                          sort_keys=True)
        return (f"{instructions}\n\nThese keys of the input are the same for every problem and are given "
                f"here; read them as part of the input JSON:\n{common}"), note + rest

    def answer(self, request: dict, image: tuple[bytes, str] | None) -> dict:
        hint = request.get("hint") or {}
        system, text = self._split(request)
        command = [self.executable, "-p", "--model", self._model(hint), "--system-prompt", system,
                   "--tools", "", "--setting-sources", "", "--no-session-persistence", "--strict-mcp-config",
                   "--disable-slash-commands", "--input-format", "stream-json", "--output-format", "stream-json",
                   "--verbose", "--json-schema", json.dumps(request["schema"])]
        if hint.get("effort") in self.EFFORTS:
            command += ["--effort", hint["effort"]]
        content: list[dict] = [{"type": "text", "text": text}]
        if image:
            content.append({"type": "image", "source": {"type": "base64", "media_type": image[1],
                                                        "data": base64.b64encode(image[0]).decode("ascii")}})
        stdin = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
        # An empty working directory keeps project instructions, hooks and files out of the call.
        with tempfile.TemporaryDirectory(prefix="ft-agent-") as cwd:
            done = _run(command, stdin, cwd, self.timeout, self.name)
        final = None
        limits: dict[str, dict] = {}
        for line in done.stdout.splitlines():
            if line.strip():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and event.get("type") == "result":
                    final = event
                elif isinstance(event, dict) and event.get("type") == "rate_limit_event":
                    reading = _limit_reading(event.get("rate_limit_info"))
                    if reading:
                        limits[reading[0]] = reading[1]
        if final is None or final.get("is_error") or final.get("subtype") != "success":
            text = json.dumps(final or {}, ensure_ascii=False).lower()
            raise WorkerError("quota" if any(word in text for word in QUOTA_WORDS) else "incomplete",
                              f"claude가 결과를 주지 않았어요({(final or {}).get('subtype')})")
        output = final.get("structured_output")
        if not isinstance(output, dict):
            raise WorkerError("incomplete", "claude가 스키마에 맞는 답을 주지 않았어요")
        raw = final.get("usage") or {}
        cached = int(raw.get("cache_read_input_tokens") or 0)
        written = int(raw.get("cache_creation_input_tokens") or 0)
        usage = {"input_tokens": int(raw.get("input_tokens") or 0) + cached + written,
                 "output_tokens": int(raw.get("output_tokens") or 0),
                 "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written}}
        models = list((final.get("modelUsage") or {}).keys())
        return {"output": output, "usage": usage, "model": models[0] if len(models) == 1 else self._model(hint),
                "limits": limits or None}


def _limit_reading(info) -> tuple[str, dict] | None:
    """How full one subscription window is after a call, as Claude Code reports it in its stream (rate_limit_event:
    rateLimitType five_hour or seven_day, utilization, resetsAt). Not every call carries a utilization."""
    if not isinstance(info, dict):
        return None
    window, used = info.get("rateLimitType"), info.get("utilization")
    if not isinstance(window, str) or isinstance(used, bool) or not isinstance(used, (int, float)):
        return None
    return window, {"utilization": float(used), "resets_at": info.get("resetsAt")}


CODEX_EFFORTS = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}


class Codex:
    """`codex exec` in an empty folder with a read-only sandbox; the schema shapes its last message."""

    name = "codex"

    def __init__(self, model: str | None, timeout: float):
        self.model, self.timeout = model, timeout
        self.executable = shutil.which("codex")
        if self.executable is None:
            raise SystemExit("codex 명령을 찾지 못했어요. Codex CLI를 설치하고 로그인한 뒤 다시 실행해 주세요.")

    def answer(self, request: dict, image: tuple[bytes, str] | None) -> dict:
        hint = request.get("hint") or {}
        with tempfile.TemporaryDirectory(prefix="ft-agent-") as cwd:
            folder = Path(cwd)
            (folder / "schema.json").write_text(json.dumps(request["schema"]))
            command = [self.executable, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only",
                       "--output-schema", "schema.json", "-o", "answer.json"]
            if self.model:
                command += ["-m", self.model]
            if hint.get("effort") in CODEX_EFFORTS:
                command += ["-c", f'model_reasoning_effort="{CODEX_EFFORTS[hint["effort"]]}"']
            if image:
                name = "page" + {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}.get(image[1], ".png")
                (folder / name).write_bytes(image[0])
                command += ["-i", name]
            command.append("-")  # the prompt comes on stdin
            prompt = (f"{request['instructions']}\n\n"
                      "Answer with the JSON object only. Do not run commands, read files or ask questions.\n\n"
                      f"# Input\n{request['input']}\n")
            _run(command, prompt, cwd, self.timeout, self.name)
            try:
                output = json.loads((folder / "answer.json").read_text())
            except (OSError, ValueError):
                raise WorkerError("incomplete", "codex가 JSON 답을 쓰지 않았어요") from None
        if not isinstance(output, dict):
            raise WorkerError("incomplete", "codex의 답이 JSON 객체가 아니에요")
        return {"output": output, "model": self.model or "codex"}


class Replay:
    """Recorded answers for the public evaluation problems (no model): what the smoke test and CI answer with.

    A record is one line of experiments/live_eval/fixtures/replay_public.jsonl: a problem's text and, per stage,
    the outputs it was answered with, in order. A request is matched to the record whose text its input holds.
    """

    name = "replay"

    def __init__(self, path: Path):
        self.lock = threading.Lock()
        self.records = []
        for line in path.read_text().splitlines():
            record = json.loads(line) if line.strip() else {}
            if record.get("outputs") and not record.get("superseded"):
                self.records.append({"text": record["text"], "outputs": {k: list(v) for k, v in record["outputs"].items()}})

    @staticmethod
    def _wire(stage: str, output: dict) -> dict:
        """Recorded outputs hold native values where the schema wants JSON text."""
        output = json.loads(json.dumps(output))
        if stage == "extract":
            for fact in output.get("facts", []):
                fact["value"] = json.dumps(fact["value"], ensure_ascii=False)
        elif stage == "explore":
            for path in output.get("paths", []):
                path["final_answer"] = json.dumps(path["final_answer"], ensure_ascii=False)
                for step in path.get("steps", []):
                    for check in step.get("checks", []):
                        check["parameters"] = json.dumps(check["parameters"], ensure_ascii=False)
        return output

    def answer(self, request: dict, image: tuple[bytes, str] | None) -> dict:
        text = json.loads(request["input"]) if request["input"].lstrip().startswith("{") else {}
        haystack = json.dumps(text, ensure_ascii=False)
        with self.lock:
            for record in self.records:
                if record["text"] in haystack and record["outputs"].get(request["stage"]):
                    return {"output": self._wire(request["stage"], record["outputs"][request["stage"]].pop(0)),
                            "model": "replay"}
        raise WorkerError("unsupported", f"이 {request['stage']} 요청에 녹화된 답이 없어요")


def backend(name: str, model: str | None, timeout: float, replay: str | None):
    if name == "auto":
        name = "claude" if shutil.which("claude") else "codex" if shutil.which("codex") else ""
        if not name:
            raise SystemExit("claude 또는 codex 명령이 필요해요. 둘 중 하나를 설치하고 로그인해 주세요.\n"
                             "다른 에이전트를 쓴다면 skills/forteachers/SKILL.md 의 방법으로 연결할 수 있어요.")
    if name == "claude":
        return Claude(model, timeout)
    if name == "codex":
        return Codex(model, timeout)
    return Replay(Path(replay or ROOT / "experiments" / "live_eval" / "fixtures" / "replay_public.jsonl"))


# --- commands -----------------------------------------------------------------------------------------------------

def say(text: str) -> None:
    import term  # the sibling module; only for the terminal's colours
    print(term.paint(time.strftime("%H:%M:%S"), "muted"), text, flush=True)


def stage_line(stage: str, note: str, seconds: float, kept: bool) -> str:
    """One answered request as the log shows it: the stage, what happened and how long it took. On a terminal the
    stage is a coloured tag and the outcome a mark; in a file or pipe the line keeps its plain shape."""
    import term
    plain = f"[{stage}] {note} · {seconds:.0f}초" + ("" if kept else " · 서버가 받지 않음")
    if not term.enabled():
        return plain
    ok = kept and not note.startswith(("실패", "답을 보내지"))
    tail = term.paint(f"{seconds:>4.0f}초", "muted") + ("" if kept else " " + term.paint("서버가 받지 않음", "yellow"))
    return f"{term.mark('ok' if ok else 'fail')} {term.paint(f'{stage:<11}', 'cyan')} {note if ok else term.paint(note, 'red')}  {tail}"


LOG: Path | None = None  # where record() writes; run/answer set it from --log (default below, "off" for none)
_log_lock = threading.Lock()


def log_path(value: str | None) -> Path | None:
    if value == "off":
        return None
    return Path(value).expanduser() if value else ROOT / ".forteachers" / "usage.jsonl"


def usage_line(request: dict, answer: dict, seconds: float, kept: bool, image: bool, backend: str) -> dict:
    """Sizes and times only: never the problem's text or the answer."""
    usage = answer.get("usage") or {}
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "stage": request["stage"], "key": request.get("request_key"),
            "repair": request["repair"] if "repair" in request else '"repair_feedback"' in request["input"],
            "image": image, "seconds": round(seconds, 1),
            "hint": (request.get("hint") or {}).get("model"), "effort": (request.get("hint") or {}).get("effort"),
            "backend": backend, "model": answer.get("model"), "error": answer.get("error"), "kept": kept,
            "input_chars": request.get("input_chars") or len(request["instructions"]) + len(request["input"]),
            "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "cached_tokens": (usage.get("input_tokens_details") or {}).get("cached_tokens"),
            "write_tokens": (usage.get("input_tokens_details") or {}).get("cache_write_tokens"),
            "limits": answer.get("limits")}


def write_line(line: dict) -> None:
    if LOG is None:
        return
    try:
        with _log_lock:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOG.open("a") as handle:
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as error:  # a full disk or a read-only folder must not stop the answers
        say(f"사용량 기록을 남기지 못했어요. {reach.file_problem(error).cause}")


def record(request: dict, answer: dict, seconds: float, kept: bool, image: bool, backend: str = "") -> None:
    write_line(usage_line(request, answer, seconds, kept, image, backend))


_told: set[str] = set()  # the kinds of connection failure whose whole explanation the log already holds


def unreachable(error: BaseException, waiting: float) -> str:
    """The log line for a claim that failed: the cause, and the retry. The first time a kind of failure shows up
    its next steps go to the log too (a sandbox to allow, a server to start)."""
    if isinstance(error, WorkerError):
        return f"요청을 받지 못했어요({error.message}). {waiting:.0f}초 뒤 다시 시도해요."
    if not isinstance(error, OSError):  # the server answered, but not with JSON this worker can read
        return f"서버의 답을 읽지 못했어요({type(error).__name__}). {waiting:.0f}초 뒤 다시 시도해요."
    problem = reach.problem_of(error, server_url())
    if problem.kind not in _told:
        _told.add(problem.kind)
        return f"{reach.render(problem)}\n{waiting:.0f}초 뒤 다시 시도해요."
    return f"{problem.cause} {waiting:.0f}초 뒤 다시 시도해요."


def _loop(index: int, engine, stop: threading.Event) -> None:
    worker = f"{socket.gethostname().split('.')[0]}-{os.getpid()}-{index}"
    waiting = 1.0
    while not stop.is_set():
        try:
            request = claim(worker, engine.name, POLL_SECONDS)
            waiting = 1.0
        except (OSError, WorkerError, ValueError) as error:
            say(unreachable(error, waiting))
            stop.wait(waiting)
            waiting = min(waiting * 2, 30.0)
            continue
        if request is None:
            continue
        started = time.monotonic()
        image = None
        try:
            image = fetch_image(request)
            answer = engine.answer(request, image)
            note = "답함"
        except WorkerError as error:
            answer, note = {"error": error.code, "message": error.message}, f"실패({error.code}: {error.message})"
        except (OSError, ValueError, KeyError) as error:
            why = (reach.problem_of(error, server_url()).cause if isinstance(error, OSError) else
                   f"요청에 {error} 항목이 없어요" if isinstance(error, KeyError) else f"답을 읽지 못했어요: {error}")
            answer, note = {"error": "incomplete", "message": why[:200]}, f"실패({why})"
        try:
            kept = send(request["id"], worker, answer)
        except OSError as error:
            kept, note = False, f"답을 보내지 못함({reach.problem_of(error, server_url()).cause})"
        say(stage_line(request["stage"], note, time.monotonic() - started, kept))
        record(request, answer, time.monotonic() - started, kept, image is not None, engine.name)
        if answer.get("error") == "quota":
            say("구독 사용 한도에 닿은 것 같아요. 5분 쉬었다가 다시 받아요.")
            stop.wait(300)


def stay_awake() -> subprocess.Popen | None:
    """On macOS, keep the machine from idle sleep while the worker runs: a worksheet takes minutes, and a machine
    that slept in the middle held 22 problems for 16 minutes with nothing being asked (measured 2026-12-04).
    A closed lid on battery still sleeps; that is the machine's rule, not ours."""
    tool = shutil.which("caffeinate") if sys.platform == "darwin" else None
    if tool is None:
        return None
    try:
        return subprocess.Popen([tool, "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


def run(args: argparse.Namespace) -> int:
    global LOG
    engine = backend(args.backend, args.model, args.timeout, args.replay)
    LOG = log_path(args.log)
    token()  # fail now, with the reason, when the server has not started yet
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    say(f"{engine.name}로 {server_url()} 의 요청을 받아요. 동시에 {args.parallel}개. 멈추려면 Ctrl-C.")
    awake = stay_awake()
    threads = [threading.Thread(target=_loop, args=(i + 1, engine, stop), daemon=True) for i in range(args.parallel)]
    for thread in threads:
        thread.start()
    while not stop.is_set():
        stop.wait(0.5)
    say("지금 받은 요청까지만 답하고 멈춰요.")
    for thread in threads:
        thread.join(5)
    if awake is not None:
        awake.terminate()
    return 0


def _requests_folder() -> Path:
    return ROOT / ".forteachers" / "requests"


ANSWERED_KEPT = 300  # answered request folders kept for re-reading: a long worksheet's requests and their repairs
DEFAULT_WORKER = "skill"


def _answered_folder() -> Path:
    return _requests_folder() / "answered"


def _same_work(key: object) -> str | None:
    """A request key without its attempt ("…:narrate:initial" and "…:narrate:repair" are one piece of work)."""
    return key.rsplit(":", 1)[0] if isinstance(key, str) and KEY_TAIL.search(key) else None


def keep_answered(request_id: str, answer_file: str | None) -> Path | None:
    """Moves an answered request's files to requests/answered/<id>/ with the answer that was sent, so a repair can
    read both again, and drops the oldest folders past ANSWERED_KEPT. None when there was nothing to keep."""
    source, target = _requests_folder() / request_id, _answered_folder() / request_id
    try:
        if not source.is_dir():
            return None
        if answer_file and Path(answer_file).is_file() and Path(answer_file).resolve() != (source / "answer.json").resolve():
            shutil.copyfile(answer_file, source / "answer.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(target, ignore_errors=True)
        source.rename(target)
        os.utime(target)  # answered now: the order the oldest are dropped in
        kept = sorted((path for path in target.parent.iterdir() if path.is_dir()), key=lambda path: path.stat().st_mtime)
        for old in kept[:-ANSWERED_KEPT]:
            shutil.rmtree(old, ignore_errors=True)
    except OSError:
        shutil.rmtree(source, ignore_errors=True)  # a folder that cannot be kept must not pile up among the open ones
        return None
    return target


def previous_answer(request_key: object) -> Path | None:
    """The answer this computer sent last for the same piece of work, for a repair request to read."""
    work = _same_work(request_key)
    if work is None:
        return None
    found = []
    try:
        folders = [path for path in _answered_folder().iterdir() if path.is_dir()]
    except OSError:
        return None
    for folder in folders:
        try:
            laid_out = json.loads((folder / "request.json").read_text())
            if _same_work(laid_out.get("request_key")) == work and (folder / "answer.json").is_file():
                found.append((folder.stat().st_mtime, folder / "answer.json"))
        except (OSError, ValueError, AttributeError):
            continue
    return max(found)[1] if found else None


def next_request(args: argparse.Namespace) -> int:
    """Takes one request and lays it out as files an agent can read."""
    deadline = time.monotonic() + args.wait
    request = None
    while request is None:
        left = deadline - time.monotonic()
        request = claim(args.worker, "skill", max(0.0, min(POLL_SECONDS, left)))
        if request is None and left <= 0:
            print("기다리는 요청이 없어요. 대시보드에서 해설 만들기(또는 쪽 읽기)를 누른 뒤 다시 실행해 주세요.")
            return 3
    folder = _requests_folder() / request["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "instructions.md").write_text(request["instructions"])
    (folder / "input.json").write_text(request["input"])
    (folder / "schema.json").write_text(json.dumps(request["schema"], ensure_ascii=False, indent=1))
    image = fetch_image(request)
    # What the usage line needs once the answer goes back (`answer` runs in another process).
    (folder / "request.json").write_text(json.dumps({
        "stage": request["stage"], "request_key": request.get("request_key"), "hint": request.get("hint"),
        "repair": '"repair_feedback"' in request["input"], "image": image is not None,
        "input_chars": len(request["instructions"]) + len(request["input"]),
        "claimed": time.time()}, ensure_ascii=False))
    image_path = None
    if image:
        image_path = folder / ("image" + {"image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}.get(image[1], ".png"))
        image_path.write_bytes(image[0])
    repair = '"repair_feedback"' in request["input"]
    laid_out = {
        "id": request["id"], "stage": request["stage"],
        "repair": repair,
        "instructions": str(folder / "instructions.md"), "input": str(folder / "input.json"),
        "schema": str(folder / "schema.json"), "image": str(image_path) if image_path else None,
        "write_answer_to": str(folder / "answer.json"),
        # The answer must go back under the name the request was taken with, or the server does not take it.
        "then_run": (f"./ft answer {request['id']} {folder / 'answer.json'}"
                     + ("" if args.worker == DEFAULT_WORKER else f" --worker {shlex.quote(args.worker)}")),
    }
    earlier = previous_answer(request.get("request_key")) if repair else None
    if earlier is not None:  # only when this computer answered it; another worker's answer is not here
        laid_out["previous_answer"] = str(earlier)
    print(json.dumps(laid_out, ensure_ascii=False, indent=1))
    return 0


def sent_line(verdict: dict) -> str:
    """What `answer` says once the server took the answer, by the server's verdict when it gave one."""
    said = verdict.get("verdict")
    if said == "accepted":
        return "보냈어요. 서버 검사를 통과했어요. ./ft next 로 이어 가세요."
    if said == "rejected":
        reason = " ".join(str(verdict.get("reason") or "").split())
        return (f"보냈어요. 반려됐어요{': ' + reason if reason else ''} — 다시 요청으로 돌아와요. "
                "./ft next 로 받아(repair) 고쳐 주세요.")
    return "보냈어요. 서버가 검사하고, 고칠 것이 있으면 다음 요청(repair)으로 돌아와요. ./ft next 로 이어 가세요."


def answer_request(args: argparse.Namespace) -> int:
    global LOG
    LOG = log_path(args.log)
    if args.error:
        answer = {"error": args.error, "message": args.file or ""}
    else:
        step = f"파일에 JSON 객체 하나만 남기고 다시 보내 주세요: ./ft answer {args.id} {args.file}"
        output = reach.read_json(args.file, "답 파일", step)
        if output is None:
            return 2
        if not isinstance(output, dict):
            reach.report(reach.Problem("json", "답은 JSON 객체 하나여야 해요({ … }로 감싼 것).", [step]))
            return 2
        answer = {"output": output, "model": args.model or "agent"}
    kept, verdict = deliver(args.id, args.worker, answer)
    try:
        laid_out = json.loads((_requests_folder() / args.id / "request.json").read_text())
    except (OSError, ValueError):
        laid_out = None  # laid out by an older version: nothing to measure
    if isinstance(laid_out, dict):
        # The agent's own token counts are not known here: only the call, its size and how long it took.
        record(laid_out, answer, time.time() - float(laid_out.get("claimed") or time.time()), kept,
               bool(laid_out.get("image")), "skill")
    if not kept:
        print("서버가 이 답을 받지 않았어요. 요청이 이미 끝났거나 시간이 지나 다른 곳으로 넘어갔어요. ./ft next 로 다음 요청을 받아 주세요."
              + ("" if args.worker != DEFAULT_WORKER else " 다른 이름(--worker)으로 받은 요청이면 같은 --worker 를 붙여 다시 보내 주세요."))
        return 4
    folder = keep_answered(args.id, None if args.error else args.file)
    print(sent_line(verdict))
    if folder is not None:
        print(f"보낸 요청과 답은 {folder} 에 남아 있어요(최근 {ANSWERED_KEPT}개까지).")
    return 0


def status(_args: argparse.Namespace) -> int:
    print("서버:", server_url())
    state, problem, health = reach.server_state(server_url(), timeout=5)
    if state != "on":
        reach.report(problem)
        return 1
    print("  켜져 있어요." + ("" if not (health or {}).get("degraded") else f" 확인할 것: {health['degraded']}"))
    for name in ("claude", "codex"):
        print(f"{name}:", shutil.which(name) or "없음")
    return 0


# --- report: what the requests so far used ------------------------------------------------------------------------

# The engine's request key is "<problem's key>:<stage>[:open]:<initial|repair|repairN>"; a page reading's problem
# key is the page's.
KEY_TAIL = re.compile(r":(?P<stage>[a-z]+)(?::open)?:(?:initial|repair\d*)$")
PROBLEM_STAGES = ("extract", "crosscheck", "explore", "narrate", "illustrate", "classify")
STAGE_ORDER = ("locate", "transcribe", *PROBLEM_STAGES, "revise")


# API list prices in USD per million tokens, the same as the engine's ledger.PRICES (anthropic-standard-2026-10-21;
# server/tests/test_agent_flow.py keeps the two equal). A subscription does not bill these, and how it counts a model's
# tokens against its limit is not published; the prices are only the nearest public weight of one model against
# another (Haiku 5.5 is a twentieth of Sonnet 5.5).
PRICES = {"haiku": {"input": 0.10, "cached": 0.01, "write": 0.125, "output": 0.50},
          "sonnet": {"input": 2.00, "cached": 0.10, "write": 2.50, "output": 10.00},
          "opus": {"input": 4.00, "cached": 0.20, "write": 5.00, "output": 20.00}}


def price(line: dict) -> float | None:
    """The line's tokens at API list prices in USD, or None when its model or token counts are unknown."""
    model = str(line.get("model") or "")
    rates = next((PRICES[family] for family in PRICES if family in model), None)
    fed, written_out = _count(line.get("input_tokens")), _count(line.get("output_tokens"))
    if rates is None or fed is None or written_out is None:
        return None
    cached = min(_count(line.get("cached_tokens")) or 0, fed)
    writes = min(_count(line.get("write_tokens")) or 0, fed - cached)
    return (cached * rates["cached"] + writes * rates["write"] + (fed - cached - writes) * rates["input"]
            + written_out * rates["output"]) / 1e6


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _problem(line: dict) -> str | None:
    key = line.get("key")
    if not isinstance(key, str) or line.get("stage") not in PROBLEM_STAGES:
        return None
    match = KEY_TAIL.search(key)
    return key[:match.start()] if match else key


def summarize(lines: list[dict]) -> dict:
    """Per stage and per problem totals of usage lines. Token sums cover only the lines that carry counts."""
    stages: dict[str, dict] = {}
    problems: dict[str, dict] = {}
    for line in lines:
        stage = str(line.get("stage") or "?")
        row = stages.setdefault(stage, {"calls": 0, "repairs": 0, "failed": 0, "refused": 0, "measured": 0,
                                        "input": 0, "cached": 0, "output": 0, "seconds": 0.0, "priced": 0,
                                        "usd": 0.0, "models": {}})
        row["calls"] += 1
        row["repairs"] += bool(line.get("repair"))
        row["failed"] += bool(line.get("error"))
        row["refused"] += line.get("kept") is False
        row["seconds"] += float(line.get("seconds") or 0)
        model = str(line.get("model") or line.get("backend") or "?")
        row["models"][model] = row["models"].get(model, 0) + 1
        tokens = _count(line.get("input_tokens")), _count(line.get("output_tokens"))
        if None not in tokens:
            row["measured"] += 1
            row["input"] += tokens[0]
            row["output"] += tokens[1]
            row["cached"] += min(_count(line.get("cached_tokens")) or 0, tokens[0])
        usd = price(line)
        if usd is not None:
            row["priced"] += 1
            row["usd"] += usd
        problem = _problem(line)
        if problem is not None:
            entry = problems.setdefault(problem, {"calls": 0, "narrated": False})
            entry["calls"] += 1
            if stage == "narrate" and line.get("kept") and not line.get("error"):
                entry["narrated"] = True
    total = {key: sum(row[key] for row in stages.values())
             for key in ("calls", "repairs", "failed", "refused", "measured", "input", "cached", "output", "seconds",
                         "priced", "usd")}
    return {"stages": stages, "problems": problems, "total": total, "limits": limit_rise(lines),
            "from": min((str(line.get("at")) for line in lines if line.get("at")), default=None),
            "to": max((str(line.get("at")) for line in lines if line.get("at")), default=None)}


def limit_rise(lines: list[dict]) -> dict:
    """How much of each subscription window the logged calls filled: the sum of the rises between consecutive
    readings of one window, a new resetsAt starting the count again from its first reading. Other use of the same
    account in the meantime (an open Claude Code session) is counted too: measure with nothing else running."""
    windows: dict[str, dict] = {}
    for line in lines:
        for window, reading in (line.get("limits") or {}).items() if isinstance(line.get("limits"), dict) else ():
            used = reading.get("utilization") if isinstance(reading, dict) else None
            if isinstance(used, bool) or not isinstance(used, (int, float)):
                continue
            entry = windows.setdefault(window, {"readings": 0, "rise": 0.0, "first": used, "last": None,
                                                "resets_at": None})
            if entry["last"] is not None and reading.get("resets_at") == entry["resets_at"]:
                entry["rise"] += max(0.0, used - entry["last"])
            entry["readings"] += 1
            entry["last"], entry["resets_at"] = used, reading.get("resets_at")
    return windows


def _share(value: float, scale: float) -> str:
    return f"{value * scale:.1f}%p"


def _limit_lines(limits: dict, problems: int, per_set: int) -> list[str]:
    if not limits:
        return []
    # Claude Code reports utilization as a fraction (0.42); a value over 1 means it already came as a percentage
    scale = 1.0 if any(entry["first"] > 1 or (entry["last"] or 0) > 1 for entry in limits.values()) else 100.0
    names = {"five_hour": "5시간 창", "seven_day": "주간", "seven_day_opus": "주간(Opus)", "seven_day_sonnet": "주간(Sonnet)"}
    out = ["", "구독 한도(Claude Code가 호출마다 알려 준 사용률의 오름폭):"]
    for window, entry in sorted(limits.items()):
        row = f"  {names.get(window, window)}: +{_share(entry['rise'], scale)} (읽은 값 {entry['readings']}개)"
        if problems and entry["readings"] > 1:
            per = entry["rise"] / problems
            row += f" · 문항당 +{_share(per, scale)} · {per_set}문항 1회분 환산 +{_share(per * per_set, scale)}"
        out.append(row)
    out.append("  같은 계정의 다른 사용(열린 Claude Code 세션 등)도 함께 오르니, 다른 것을 돌리지 않을 때 잰 값만 믿으세요. "
               "요금제마다 한도가 달라요.")
    return out


# Claude Code's /usage, answered locally in print mode (no model call, no tokens):
#   Current session: 15% used · resets Dec 6 at 3am (Asia/Seoul)
#   Current week (all models): 54% used · resets Dec 10 at 12am (Asia/Seoul)
PLAN_LINE = re.compile(r"^Current (session|week(?: \(([^)]+)\))?): (\d+(?:\.\d+)?)% used(?: · resets (.+))?$")


def read_plan(text: str) -> dict[str, dict]:
    """The windows /usage reports: session, week (all models), week:<model>, each with its percent and reset."""
    windows = {}
    for line in (text or "").splitlines():
        found = PLAN_LINE.match(line.strip())
        if found:
            kind, model, used, resets = found.groups()
            name = "session" if kind == "session" else "week" if model in (None, "all models") else f"week:{model}"
            windows[name] = {"used": float(used), "resets": resets}
    return windows


def plan_snapshot(executable: str = "claude") -> dict | None:
    """How full the subscription is right now, from `claude -p /usage` (answered by Claude Code itself)."""
    try:
        done = subprocess.run([executable, "-p", "/usage", "--output-format", "json"], capture_output=True, text=True,
                              timeout=60, check=False, cwd=tempfile.gettempdir())
        windows = read_plan(json.loads(done.stdout).get("result", ""))
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        return None
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "windows": windows} if windows else None


def plan_path(log: Path) -> Path:
    return log.parent / "plan-usage.jsonl"


def read_snapshots(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    found = []
    for text in path.read_text().splitlines():
        try:
            line = json.loads(text)
        except ValueError:
            continue
        if isinstance(line, dict) and isinstance(line.get("windows"), dict) and line.get("at"):
            found.append(line)
    return sorted(found, key=lambda line: line["at"])


def plan_rise(snapshots: list[dict], start: str | None, end: str | None) -> dict | None:
    """The last snapshot taken before the logged calls began and the first taken after they ended, window by window.
    A window that went down started over in between, so its rise is unknown (the reset time /usage prints wobbles
    by a minute from call to call, 3am then 2:59am, so it cannot tell a new window)."""
    before = [s for s in snapshots if start and s["at"] <= start]
    after = [s for s in snapshots if end and s["at"] >= end]
    if not before or not after:
        return None
    first, last = before[-1], after[0]
    rise = {}
    for name, window in first["windows"].items():
        later = last["windows"].get(name)
        if later is None:
            continue
        grew = later["used"] >= window["used"]
        rise[name] = {"from": window["used"], "to": later["used"], "rise": later["used"] - window["used"] if grew else None}
    return {"from": first["at"], "to": last["at"], "windows": rise}


def _plan_lines(plan: dict | None, problems: int, per_set: int) -> list[str]:
    if not plan:
        return []
    names = {"session": "5시간 창", "week": "주간(모든 모델)"}
    out = ["", f"구독 사용량(./ft usage, {plan['from']} → {plan['to']}):"]
    for name, window in plan["windows"].items():
        label = names.get(name, f"주간({name.split(':', 1)[-1]})")
        if window["rise"] is None:
            out.append(f"  {label}: {window['from']:.0f}% → {window['to']:.0f}% (그사이 창이 새로 시작돼 오름폭을 모름)")
            continue
        row = f"  {label}: {window['from']:.0f}% → {window['to']:.0f}% (+{window['rise']:.0f}%p)"
        if problems:
            per = window["rise"] / problems
            row += f" · 문항당 +{per:.2f}%p · {per_set}문항 1회분 환산 +{per * per_set:.0f}%p"
        out.append(row)
    out.append("  /usage는 1% 단위라 짧은 실행은 오차가 커요. 같은 계정의 다른 사용도 함께 오르니 다른 것을 돌리지 않을 때 재세요.")
    return out


def read_lines(path: Path) -> list[dict]:
    lines = []
    for text in path.read_text().splitlines():
        try:
            line = json.loads(text)
        except ValueError:
            continue
        if isinstance(line, dict) and line.get("stage"):
            lines.append(line)
    return lines


def _cell(text: str, width: int) -> str:
    """Right-aligned in `width` terminal columns; Hangul takes two."""
    import unicodedata
    used = sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)
    return " " * max(0, width - used) + text


def _stage_row(stage: str, row: dict, all_usd: float) -> str:
    measured = row["measured"]
    mean_in = f"{row['input'] / measured:,.0f}" if measured else "-"
    mean_out = f"{row['output'] / measured:,.0f}" if measured else "-"
    cache = f"{row['cached'] / row['input']:.0%}" if row["input"] else "-"
    usd = f"${row['usd']:.2f}" if row["priced"] else "-"
    share = f"{row['usd'] / all_usd:.0%}" if row["priced"] and all_usd else "-"
    models = ", ".join(f"{name}×{count}" for name, count in sorted(row["models"].items(), key=lambda kv: -kv[1]))
    return (f"{stage:<11}{row['calls']:>5}{row['repairs']:>5}{row['failed']:>5}{mean_in:>11}{cache:>6}"
            f"{mean_out:>11}{row['seconds'] / row['calls']:>9.1f}{usd:>9}{share:>6}  {models}")


def render(summary: dict, per_set: int = 30, plan: dict | None = None) -> str:
    total, stages, problems = summary["total"], summary["stages"], summary["problems"]
    all_usd = total["usd"]
    narrated = sum(problem["narrated"] for problem in problems.values())
    pages, revisions = stages.get("transcribe", {}).get("calls", 0), stages.get("revise", {}).get("calls", 0)
    out = [
        (f"기간 {summary['from']} ~ {summary['to']} · 요청 {total['calls']}개"
         f" (실패 {total['failed']}, 수리 {total['repairs']}, 서버가 받지 않음 {total['refused']})"),
        f"문항 {len(problems)}개 (해설 단계까지 답한 문항 {narrated}개) · 쪽 읽기 {pages}회 · 블록 수정 {revisions}회",
        "",
        "단계" + " " * 7 + "".join(_cell(name, width) for name, width in (
            ("호출", 5), ("수리", 5), ("실패", 5), ("입력 평균", 11), ("캐시", 6), ("출력 평균", 11), ("초 평균", 9),
            ("환산가", 9), ("몫", 6))) + "  모델",
    ]
    order = [stage for stage in STAGE_ORDER if stage in stages] + sorted(set(stages) - set(STAGE_ORDER))
    out += [_stage_row(stage, stages[stage], all_usd) for stage in order]
    if problems:
        rows = [stages[stage] for stage in PROBLEM_STAGES if stage in stages]
        count = len(problems)
        fed, cached, written = (sum(row[key] for row in rows) for key in ("input", "cached", "output"))
        calls = sum(problem["calls"] for problem in problems.values()) / count
        seconds = sum(row["seconds"] for row in rows) / count
        tokens = (f"입력 {fed / count:,.0f}토큰(캐시 {cached / fed:.0%}) · 출력 {written / count:,.0f}토큰"
                  if fed else "토큰 수 모름")
        usd = sum(row["usd"] for row in rows)
        priced = f" · 환산가 ${usd / count:.3f}" if any(row["priced"] for row in rows) else ""
        out += ["", f"문항당 평균: 호출 {calls:.1f}회 · {tokens}{priced} · 응답 시간 합 {seconds:.0f}초"]
    if total["priced"]:
        out += ["", (f"환산가는 같은 토큰을 API 정가로 셈한 값이에요(합계 ${total['usd']:.2f}). 실제로 나간 돈이 아니에요: 구독은 이 돈을 받지 않고, "
                     "한도를 모델별로 어떻게 세는지는 공개돼 있지 않아요. 모델끼리 무게를 비교하는 기준으로만 보세요.")]
    out += _plan_lines(plan, len(problems), per_set)
    out += _limit_lines(summary.get("limits") or {}, len(problems), per_set)
    unmeasured = total["calls"] - total["measured"]
    if unmeasured:
        out.append(f"토큰 수를 모르는 요청 {unmeasured}개(스킬 방식·replay·codex·실패 등)는 토큰 평균과 환산가에서 빠졌어요.")
    return "\n".join(out)


def report(args: argparse.Namespace) -> int:
    path = log_path(args.file)
    if path is None or not path.is_file():
        print(f"사용량 기록이 없어요({path}). ./ft worker 나 ./ft next·answer 로 요청에 답하면 쌓여요.")
        return 3
    lines = read_lines(path)
    if not lines:
        print(f"{path} 에 읽을 기록이 없어요.")
        return 3
    summary = summarize(lines)
    summary["plan"] = plan_rise(read_snapshots(plan_path(path)), summary["from"], summary["to"])
    print(json.dumps(summary, ensure_ascii=False, indent=1) if args.json
          else render(summary, args.per_set, summary["plan"]))
    return 0


def usage(args: argparse.Namespace) -> int:
    """Take and keep one snapshot of how full the subscription is; ./ft report compares the ones around a run."""
    snapshot = plan_snapshot(args.executable)
    if snapshot is None:
        print("구독 사용량을 읽지 못했어요(claude 로그인·구독 확인). API 키로 쓰는 중이면 /usage가 없어요.")
        return 3
    path = log_path(args.log)
    if path is not None:
        target = plan_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a") as handle:
            handle.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
    names = {"session": "5시간 창", "week": "주간(모든 모델)"}
    for name, window in snapshot["windows"].items():
        label = names.get(name, f"주간({name.split(':', 1)[-1]})")
        print(f"{label}: {window['used']:.0f}% · {window.get('resets') or ''} 초기화")
    return 0


def main(argv: list[str] | None = None) -> int:
    import term
    parser = term.Parser(prog="./ft", description="ForTeachers 에이전트 연결")
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run", prog="./ft worker", help="요청을 계속 받아 claude/codex로 답해요")
    runner.add_argument("--backend", choices=("auto", "claude", "codex", "replay"), default="auto",
                        help="답할 CLI(기본 auto: claude, 없으면 codex)")
    runner.add_argument("--model", metavar="이름", help="모든 단계에 쓸 모델(기본: 단계마다 서버가 권하는 급)")
    runner.add_argument("--parallel", type=int, default=2, metavar="N", help="동시에 답할 요청 수(기본 2)")
    runner.add_argument("--timeout", type=float, default=600, metavar="초", help="요청 하나의 제한 시간(초)")
    runner.add_argument("--replay", metavar="파일", help="replay 백엔드의 녹화 파일")
    runner.add_argument("--log", metavar="파일", help="요청마다 단계·시간·토큰 수를 한 줄씩 적을 파일(기본 .forteachers/usage.jsonl, "
                                      "끄려면 off). 문제 내용은 적지 않아요")
    runner.set_defaults(handler=run)
    taker = commands.add_parser("next", help="요청 하나를 받아 파일로 내려놓아요")
    taker.add_argument("--wait", type=float, default=600, metavar="초", help="요청을 기다릴 시간(초)")
    taker.add_argument("--worker", default=os.environ.get("FORTEACHERS_WORKER", DEFAULT_WORKER), metavar="이름",
                       help="작업자 이름(기본 skill)")
    taker.set_defaults(handler=next_request)
    giver = commands.add_parser("answer", help="받은 요청의 답을 보내요")
    giver.add_argument("id", metavar="요청ID")
    giver.add_argument("file", nargs="?", metavar="답파일")
    giver.add_argument("--error", choices=("quota", "incomplete", "unsupported", "timeout"),
                       help="답 대신 실패를 알려요")
    giver.add_argument("--model", metavar="이름", help="답한 모델 이름(기록용)")
    giver.add_argument("--worker", default=os.environ.get("FORTEACHERS_WORKER", DEFAULT_WORKER), metavar="이름",
                       help="작업자 이름(기본 skill). ./ft next 에 --worker 를 썼으면 같은 이름을 써요")
    giver.add_argument("--log", metavar="파일", help="사용량 기록 파일(기본 .forteachers/usage.jsonl, 끄려면 off)")
    giver.set_defaults(handler=answer_request)
    reporter = commands.add_parser("report", help="지금까지 답한 요청의 단계별·문항별 사용량")
    reporter.add_argument("file", nargs="?", metavar="파일", help="사용량 기록 파일(기본 .forteachers/usage.jsonl)")
    reporter.add_argument("--per-set", type=int, default=30, metavar="N",
                          help="구독 한도 환산에 쓸 1회분 문항 수(기본 30, 수능 수학)")
    reporter.add_argument("--json", action="store_true", help="표 대신 JSON으로")
    planner = commands.add_parser("usage", help="지금 구독 사용률을 읽어 남겨요(모델 호출 없음)")
    planner.add_argument("--executable", default="claude", metavar="명령", help="claude 실행 파일(기본 claude)")
    planner.add_argument("--log", metavar="파일", help="사용량 기록 파일(기본 .forteachers/usage.jsonl; 그 옆 plan-usage.jsonl에 남김)")
    planner.set_defaults(handler=usage)
    reporter.set_defaults(handler=report)
    commands.add_parser("status", prog="python3 agent/worker.py status", help="서버와 CLI 상태").set_defaults(handler=status)
    args = parser.parse_args(argv)
    if args.command == "answer" and not args.error and not args.file:
        giver.error("답을 쓴 파일이 필요해요. 예: ./ft answer ID 답파일 (답할 수 없으면 ./ft answer ID --error incomplete)")
    try:
        return args.handler(args)
    except WorkerError as error:
        reach.report(reach.Problem("worker", f"요청을 처리하지 못했어요({error.message}).",
                                   ["./ft doctor 로 서버와 연결을 확인하고, 계속되면 ./ft logs 로 서버 기록을 확인해 주세요."]))
        return 1
    except OSError as error:  # no answer from the server (off, or a sandbox in the way) or a request file not written
        reach.report(reach.problem_of(error, server_url()))
        return 1


if __name__ == "__main__":
    sys.exit(main())
