#!/usr/bin/env python3
"""Why `./ft` could not reach the server or Docker, said as one cause and the next step, standard library only.

An agent often runs `./ft` inside its own sandbox: Codex (Seatbelt on macOS, bubblewrap and seccomp on Linux) keeps
commands off the network unless `sandbox_workspace_write.network_access` is on, and the Claude Code sandbox keeps
them off this computer's addresses (Seatbelt on macOS, its own network namespace on Linux) and sends other hosts
through a proxy that allows only listed ones. There a connection to the server on this computer fails with EPERM, or
as refused inside the namespace, instead of reaching it, and the Docker socket is refused the same way. Each failure
here gets its own sentence (해요체) ending in what to do next, so neither a teacher nor an agent is told "the server is
off" when a sandbox blocked it.

The sandbox is named from the variables the agents set in the commands they run:
  CODEX_SANDBOX (e.g. "seatbelt") and CODEX_SANDBOX_NETWORK_DISABLED=1   Codex (codex-rs/core/src/spawn.rs)
  SANDBOX_RUNTIME=1                                                       Claude Code's sandbox (@anthropic-ai/sandbox-runtime)
  CLAUDECODE=1                                                            any command Claude Code runs (code.claude.com/docs/en/env-vars)
and, without them, from the error itself (EPERM/EACCES on a connection to this computer).

    python3 agent/reach.py doctor           the ./ft doctor lines
    python3 agent/reach.py check            exit 0 when the server answers; otherwise its cause and next step
    python3 agent/reach.py healthy          exit 0 when the server answers, silent (what ./ft polls while it starts)
    python3 agent/reach.py started          after `docker compose up`: exit 0 when it answers now, else why not
    python3 agent/reach.py docker TEXT      the cause and next step for what `docker info` printed
"""

from __future__ import annotations

import errno
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import term  # the sibling module, found through the path set above

DEFAULT_URL = "http://127.0.0.1:8030"
SETUP = "docs/SETUP.md 의 '에이전트 샌드박스 안에서'"
BLOCKED = (errno.EPERM, errno.EACCES)

# The allow step per agent, from their current documentation (docs/SETUP.md cites the pages).
ALLOW = {
    "codex": ("Codex: ~/.codex/config.toml 에 [sandbox_workspace_write] network_access = true 를 넣고 Codex를 다시 "
              "시작해 주세요(이번만이면 codex -c 'sandbox_workspace_write.network_access=true'). 승인을 묻는 "
              "모드라면 이 명령을 샌드박스 밖에서 실행하도록 승인해도 돼요."),
    "claude": ("Claude Code: ~/.claude/settings.json 의 \"sandbox\" 에 \"excludedCommands\": [\"./ft *\"] 를 넣어 "
               "./ft 를 샌드박스 밖에서 실행하게 해 주세요(macOS에서 서버 주소만 열려면 "
               "\"network\": {\"allowLocalBinding\": true})."),
}
NAMES = {"codex": "Codex 샌드박스", "claude": "Claude Code 샌드박스"}


@dataclass
class Problem:
    """One failure: what happened, and the steps to take, the first one being the next thing to do."""

    kind: str
    cause: str
    steps: list[str] = field(default_factory=list)
    detail: list[str] = field(default_factory=list)


class Unreachable(OSError):
    """A failure already explained: callers that catch OSError print `problem` instead of the raw error."""

    def __init__(self, problem: Problem):
        super().__init__(problem.cause)
        self.problem = problem


# --- where we are -------------------------------------------------------------------------------------------------

def sandbox(env=None) -> dict | None:
    """The agent sandbox this process runs in, from the variables the agents document, or None."""
    env = os.environ if env is None else env
    if env.get("CODEX_SANDBOX") or env.get("CODEX_SANDBOX_NETWORK_DISABLED"):
        shown = [f"{name}={env[name]}" for name in ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED") if env.get(name)]
        return {"agent": "codex", "name": NAMES["codex"], "evidence": ", ".join(shown),
                "network_off": env.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1"}
    if env.get("SANDBOX_RUNTIME"):
        return {"agent": "claude", "name": NAMES["claude"], "evidence": f"SANDBOX_RUNTIME={env['SANDBOX_RUNTIME']}",
                "network_off": False}
    return None


def agent(env=None) -> str | None:
    """Which agent runs this command, sandboxed or not: "codex", "claude" or None."""
    env = os.environ if env is None else env
    found = sandbox(env)
    if found:
        return found["agent"]
    return "claude" if env.get("CLAUDECODE") == "1" else None


def allow_steps(env=None) -> list[str]:
    """The allow step for the agent we are in, or both when we cannot tell, and where the details are."""
    who = agent(env)
    return [ALLOW[who]] if who else [ALLOW["codex"], ALLOW["claude"], f"자세한 방법: {SETUP}"]


def server_url(env=None) -> str:
    env = os.environ if env is None else env
    return (env.get("FORTEACHERS_URL") or DEFAULT_URL).rstrip("/")


# --- why a connection failed --------------------------------------------------------------------------------------

def cause(error: BaseException) -> str:
    """refused, blocked (EPERM/EACCES), timeout, dns, reset or other, for an error from urllib or a socket."""
    reason = error.reason if isinstance(error, urllib.error.URLError) and not isinstance(error, urllib.error.HTTPError) else error
    if isinstance(reason, str):
        reason_text = reason.lower()
        return "timeout" if "timed out" in reason_text else "other"
    if isinstance(reason, socket.gaierror):
        return "dns"
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(reason, ConnectionRefusedError):
        return "refused"
    if isinstance(reason, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, http.client.RemoteDisconnected)):
        return "reset"
    number = getattr(reason, "errno", None)
    if number in BLOCKED:
        return "blocked"
    if number == errno.ECONNREFUSED:
        return "refused"
    if number == errno.ETIMEDOUT:
        return "timeout"
    return "other"


# The errors ./ft meets most, in Korean; the system's own words follow, as the evidence to search for.
KOREAN = {errno.EPERM: "허용되지 않은 작업", errno.EACCES: "권한 없음", errno.ENOENT: "없는 파일",
          errno.EROFS: "읽기 전용", errno.ENOSPC: "공간 없음", errno.EISDIR: "폴더예요", errno.ENOTDIR: "폴더가 아니에요",
          errno.ECONNREFUSED: "연결 거부"}


def _why(error: BaseException) -> str:
    reason = getattr(error, "reason", error)
    text = getattr(reason, "strerror", None) or str(reason)
    korean = KOREAN.get(getattr(reason, "errno", None))
    return f"{korean}: {text}" if korean else text


def connection_problem(error: BaseException, url: str | None = None, env=None) -> Problem:
    """The sentence and next step for a request to the server that did not get an answer."""
    url = url or server_url(env)
    kind = cause(error)
    inside = sandbox(env)
    if kind == "blocked":
        who = f"{inside['name']}가" if inside else "에이전트 샌드박스(또는 방화벽)가"
        return Problem("blocked", f"{who} 이 컴퓨터의 서버({url})로 가는 연결을 막았어요({_why(error)}).",
                       ["./ft 가 이 컴퓨터의 서버에 닿게 허용한 뒤 다시 실행해 주세요.", *allow_steps(env)])
    if kind == "refused" and _through_proxy(url):
        proxy = urllib.request.getproxies().get(urllib.parse.urlsplit(url).scheme or "http", "")
        return Problem("proxy-down", f"프록시({proxy})가 연결을 받지 않아 서버({url})에 닿지 못했어요.",
                       [("프록시가 켜져 있는지 확인하거나, 이 컴퓨터의 서버라면 NO_PROXY=127.0.0.1,localhost 를 정한 뒤 "
                         "다시 실행해 주세요.")])
    if kind == "refused" and inside:
        return Problem("refused", f"서버({url})에 닿지 못했어요. 서버가 꺼져 있거나, {inside['name']}가 막고 있어요.",
                       ["선생님 터미널에서 ./ft doctor 로 서버가 켜져 있는지 확인해 주세요. 꺼져 있으면 ./ft server 로 켜요.",
                        "켜져 있다면 ./ft 가 서버에 닿게 허용해 주세요.", *allow_steps(env)])
    if kind == "refused":
        return Problem("refused", f"서버가 꺼져 있어요({url} 에서 연결을 받지 않아요).",
                       ["./ft server 로 켠 뒤 다시 실행해 주세요(Docker가 필요해요. claude·codex가 자동으로 답하게 하려면 ./ft up)."])
    if kind == "timeout":
        return Problem("timeout", f"서버가 제시간에 답하지 않았어요({url}).",
                       ["./ft doctor 로 상태를 보고, 계속되면 ./ft logs 로 서버 기록을 확인해 주세요."])
    if kind == "dns":
        host = urllib.parse.urlsplit(url).hostname or url
        steps = [f"FORTEACHERS_URL 이 맞는지 확인해 주세요(기본 {DEFAULT_URL})."]
        if inside:
            steps += ["주소가 맞다면 샌드박스가 이름 찾기를 막은 거예요. ./ft 가 네트워크에 닿게 허용해 주세요.", *allow_steps(env)]
        return Problem("dns", f"서버 주소의 이름({host})을 찾지 못했어요.", steps)
    if kind == "reset":
        return Problem("reset", f"서버가 응답 도중 연결을 끊었어요({url}).",
                       ["막 켜지는 중이면 잠시 뒤 다시 실행하고, 계속되면 ./ft logs 로 서버 기록을 확인해 주세요."])
    return Problem("other", f"서버({url})에 닿지 못했어요({_why(error)}).",
                   ["./ft doctor 로 Docker와 서버 상태를 확인해 주세요."])


def file_problem(error: OSError, env=None) -> Problem:
    """A file this command reads or writes (the request folder, worksheet.json, an export)."""
    path = error.filename
    if error.errno == errno.ENOENT:
        return Problem("file", f"파일이 없어요({path}).", ["경로가 맞는지 확인해 주세요(ls 로 볼 수 있어요)."])
    if error.errno == errno.ENOSPC:
        return Problem("file", f"디스크 공간이 모자라 파일을 쓰지 못했어요({path}).",
                       ["디스크 공간을 비운 뒤 다시 실행해 주세요(df -h 로 볼 수 있어요)."])
    if error.errno in (errno.EISDIR, errno.ENOTDIR):
        return Problem("file", f"파일 경로가 맞지 않아요({path}: {_why(error)}).", ["파일 이름까지 적었는지 확인해 주세요."])
    if error.errno in (*BLOCKED, errno.EROFS):
        inside = sandbox(env)
        who = inside["name"] if inside else "에이전트 샌드박스"
        return Problem("file", f"파일을 쓰거나 읽지 못했어요({path}: {_why(error)}).",
                       [(f"{who}가 읽기 전용이라면 이 저장소 폴더에 쓰기를 허용해 주세요"
                         "(Codex: --sandbox workspace-write, Claude Code: 작업 폴더는 기본으로 쓸 수 있어요). "
                         "샌드박스가 아니라면 파일 권한을 확인해 주세요(ls -l).")])
    return Problem("file", f"파일을 쓰거나 읽지 못했어요({path}: {_why(error)}).",
                   ["경로와 파일 권한을 확인해 주세요(ls -l)."])


def problem_of(error: OSError, url: str | None = None, env=None) -> Problem:
    """Any OSError a ./ft command raised, explained."""
    if isinstance(error, Unreachable):
        return error.problem
    if getattr(error, "filename", None) and not isinstance(error, urllib.error.URLError):
        return file_problem(error, env)
    return connection_problem(error, url, env)


def read_json(path: Path | str, what: str, step: str, stream=None):
    """A JSON file the agent wrote (an answer, an edited worksheet), or None after saying why it could not be read:
    a missing or blocked file as a file problem, a JSON mistake by its line and column. `what` names the file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        report(file_problem(error), stream)
        return None
    except UnicodeDecodeError:
        report(Problem("json", f"{what}({path})이 UTF-8 글이 아니에요.", [step]), stream)
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        report(Problem("json", f"{what}({path})이 JSON이 아니에요({error.lineno}번째 줄 {error.colno}번째 글자).", [step]),
               stream)
        return None


def _through_proxy(url: str) -> bool:
    host = urllib.parse.urlsplit(url).hostname or ""
    scheme = urllib.parse.urlsplit(url).scheme or "http"
    return bool(urllib.request.getproxies().get(scheme)) and not urllib.request.proxy_bypass(host)


def http_problem(status: int, body: bytes, url: str | None = None, env=None) -> Problem | None:
    """An HTTP answer that is not the server's own: a sandbox proxy that refused the address, or a rejected token.
    None for an answer the caller should read as the server's."""
    url = url or server_url(env)
    try:
        ours = isinstance(json.loads(body or b"null"), dict)
    except ValueError:
        ours = False
    if status == 401 and ours:
        return Problem("token", "서버가 연결 정보(agent-token)를 받지 않았어요(401).",
                       [("FORTEACHERS_TOKEN 을 정해 두었다면 지우고 다시 실행해 주세요. 서버를 다른 데이터 폴더로 켰다면 "
                         "FORTEACHERS_DATA_PATH 를 그 폴더로 맞춰 주세요. ./ft doctor 로도 확인할 수 있어요.")])
    if not ours and status in (403, 407, 502, 503) and _through_proxy(url):
        inside = sandbox(env)
        who = f"{inside['name']}의 프록시가" if inside else "네트워크 프록시(에이전트 샌드박스)가"
        return Problem("proxy", f"{who} 이 컴퓨터의 서버({url})를 막았어요(HTTP {status}).",
                       ["./ft 가 이 컴퓨터의 서버에 닿게 허용한 뒤 다시 실행해 주세요.", *allow_steps(env)])
    return None


def server_answer(status: int, body: bytes, url: str | None = None, env=None) -> Problem:
    """The server (or whatever listens at its address) answered, but not with what the command asked for: say so,
    never "could not reach it", and point at the server's log. The server's own sentence, when it sent one, follows."""
    url = url or server_url(env)
    try:
        said = json.loads(body or b"null")["error"]["message"]
    except (ValueError, KeyError, TypeError):
        said = None
    steps = ["./ft logs 로 서버 기록을 확인해 주세요. 서버를 막 고쳤거나 바꿨다면 ./ft server 로 다시 켜요."]
    if 400 <= status < 500 and said:
        steps = ["서버가 말한 대로 고친 뒤 다시 실행해 주세요. 이유를 모르겠으면 ./ft logs 로 서버 기록을 확인해요."]
    return Problem("server-error", f"서버가 요청에 오류(HTTP {status})로 답했어요({url}).", steps,
                   [f"서버의 말: {term.fit(said, 300)}"] if isinstance(said, str) and said else [])


def find_token(env=None) -> tuple[Path | None, str | None, OSError | None]:
    """Where the agent token is and its value, or the error that kept it from being read: (path, value, error).
    The file is read, not stat-ed first: a sandbox that denies reads under data/ (EPERM) or a folder without search
    permission (EACCES) makes `Path.is_file()` raise on Python 3.13 and older. A missing file or folder moves on to the
    next folder; any other error is that file's."""
    env = os.environ if env is None else env
    folders = [Path(p) for p in (env.get("FORTEACHERS_DATA_PATH"),) if p] + [ROOT / "data", ROOT / "server" / "data"]
    for folder in folders:
        path = folder / "agent-token"
        try:
            return path, path.read_text().strip(), None
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            return path, None, error
    return None, None, None


def token_problem(path: Path, error: OSError | None = None, env=None) -> Problem:
    """The agent token file is missing or cannot be read. Its value is never shown."""
    if error is not None:
        inside = sandbox(env)
        return Problem("token", f"연결 정보 파일({_shown(path)})을 읽지 못했어요({_why(error)}).",
                       [(f"{inside['name'] if inside else '에이전트 샌드박스'}가 data/ 읽기를 막았다면 허용해 주세요. "
                         f"아니면 파일 권한을 확인해 주세요(ls -l {_shown(path)}).")])
    return Problem("token", "서버의 연결 정보(data/agent-token)를 찾지 못했어요.",
                   ["서버를 한 번 켜면 생겨요: ./ft server 를 실행해 주세요. 다른 데이터 폴더를 쓴다면 FORTEACHERS_DATA_PATH 를 맞춰 주세요."])


# --- Docker -------------------------------------------------------------------------------------------------------

def _socket_errno(path: str | None) -> int | None:
    """The errno a connection to a Unix socket fails with, 0 when it connects, None when there is no path to try."""
    if not path:
        return None
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(2)
    try:
        probe.connect(path)
    except OSError as error:
        return error.errno
    finally:
        probe.close()
    return 0


def docker_problem(text: str, env=None) -> Problem:
    """What `docker info` printed on failure, as a cause and next step."""
    lower = (text or "").lower()
    socket_path = re.search(r"unix://(/[^\s;:\"']+)", text or "")
    where = f"({socket_path.group(1)})" if socket_path else ""
    inside = sandbox(env)
    # The Docker CLI says "permission denied" for a sandbox refusal and for a socket's file mode alike. A connection of
    # our own to the same socket tells them apart: EPERM is a sandbox, EACCES the file. On macOS the socket of Docker
    # Desktop or OrbStack is the user's own, so a refusal there is a sandbox unless the file itself says otherwise.
    denied = False
    if "permission denied" in lower:
        probe = _socket_errno(socket_path.group(1) if socket_path else None)
        denied = inside is not None or probe == errno.EPERM or (sys.platform == "darwin" and probe != errno.EACCES)
    blocked = "operation not permitted" in lower or denied
    if blocked:
        who = inside["name"] if inside else "에이전트 샌드박스"
        return Problem("docker-blocked", f"{who}가 Docker 소켓{where} 연결을 막았어요.",
                       ["서버 켜기·끄기(./ft up, server, down, logs, update)는 선생님 터미널에서 실행해 주세요.",
                        "샌드박스 안에서 하려면 ./ft 를 샌드박스 밖에서 실행하게 허용해 주세요.", *allow_steps(env)])
    if "permission denied" in lower:
        return Problem("docker-permission", f"Docker 소켓{where}을 쓸 권한이 없어요.",
                       [("Linux라면 sudo usermod -aG docker $USER 뒤 다시 로그인하고, macOS라면 Docker Desktop(또는 OrbStack)을 "
                         "다시 켠 뒤 실행해 주세요.")])
    if any(word in lower for word in ("no such file", "cannot connect", "is the docker daemon running", "failed to connect",
                                      "connection refused", "error during connect")):
        return Problem("docker-off", "Docker가 꺼져 있어요.", ["Docker Desktop(또는 OrbStack)을 켠 뒤 다시 실행해 주세요."])
    first = next((line.strip() for line in (text or "").splitlines() if line.strip()), "응답 없음")
    return Problem("docker-other", f"Docker가 응답하지 않았어요({term.fit(first, 160)}).",
                   ["Docker Desktop(또는 OrbStack)이 켜져 있는지 확인해 주세요."])


def docker_state(env=None) -> tuple[str, Problem | None]:
    """("on", None), ("missing", problem) or (kind, problem) from `docker info`."""
    if shutil.which("docker") is None:
        return "missing", Problem("docker-missing", "Docker가 없어요.",
                                  ["Docker Desktop이나 OrbStack을 설치한 뒤 다시 실행해 주세요."])
    try:
        done = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=15, check=False)
    except subprocess.TimeoutExpired:
        return "docker-other", Problem("docker-other", "Docker가 15초 안에 답하지 않았어요.",
                                       ["Docker Desktop(또는 OrbStack)을 다시 켠 뒤 실행해 주세요."])
    except OSError as error:
        return "docker-other", docker_problem(str(error), env)
    if done.returncode == 0:
        return "on", None
    found = docker_problem(done.stderr or done.stdout, env)
    return found.kind, found


# --- the server ---------------------------------------------------------------------------------------------------

def server_state(url: str | None = None, env=None, timeout: float = 3) -> tuple[str, Problem | None, dict | None]:
    """("on", None, health) when /api/health answers, else (kind, problem, None)."""
    url = url or server_url(env)
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        found = http_problem(error.code, error.read(), url, env)
        if found:
            return found.kind, found, None
        return "other", Problem("other", f"서버가 상태 확인에 오류(HTTP {error.code})로 답했어요({url}).",
                                ["./ft logs 로 서버 기록을 확인해 주세요."]), None
    except (OSError, ValueError) as error:
        found = connection_problem(error, url, env) if isinstance(error, OSError) else Problem(
            "other", f"서버 주소가 올바르지 않아요({url}).", [f"FORTEACHERS_URL 을 확인해 주세요(기본 {DEFAULT_URL})."])
        return found.kind, found, None
    try:
        health = json.loads(body)
    except ValueError:
        health = {}
    return "on", None, health if isinstance(health, dict) else {}


# --- how it is printed --------------------------------------------------------------------------------------------

def render(problem: Problem, stream=None) -> str:
    """The cause on the first line, the next step on the second, more steps under it. On a terminal the cause gets a
    mark and the steps are quiet; off a terminal (an agent reading the output) the same lines without colour."""
    stream = stream or sys.stdout
    lines = []
    tty = term.enabled(stream)
    lines.append(f"{term.mark('fail', stream)} {problem.cause}" if tty else problem.cause)
    for index, step in enumerate(problem.steps):
        if index == 0:
            lines.append(f"  {term.paint('다음:', 'muted', stream=stream)} {step}" if tty else f"다음: {step}")
        else:
            lines.append(f"    {term.paint('-', 'muted', stream=stream)} {step}" if tty else f"  - {step}")
    lines += [f"  {term.paint(line, 'muted', stream=stream)}" if tty else f"  {line}" for line in problem.detail]
    return "\n".join(lines)


def report(problem: Problem, stream=None) -> None:
    stream = stream or sys.stdout
    print(render(problem, stream), file=stream, flush=True)


def check_line(kind: str, name: str, text: str, hint: str = "", stream=None) -> str:
    """One doctor line: a mark, the name padded to ten terminal columns, what was found, a quiet hint."""
    stream = stream or sys.stdout
    pad = " " * max(0, 10 - term.width(name))
    found = " ".join(part for part in (text, term.paint(hint, "muted", stream=stream) if hint else "") if part)
    return f"{term.mark(kind, stream)} {name}{pad} {found}"


def _shown(path: Path | str) -> str:
    """A path as doctor shows it: inside the repository relative to it, under the home folder with ~, so that output
    pasted into a public issue does not carry the user's name."""
    path = Path(path)
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        pass
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except (ValueError, RuntimeError):
        return str(path)


def doctor(env=None, stream=None) -> int:
    """Docker, the server, the token, the agents' CLIs and the sandbox, one line each, then the next step."""
    env = os.environ if env is None else env
    stream = stream or sys.stdout
    url = server_url(env)
    lines, todo, failed = [], [], False

    docker, docker_issue = docker_state(env)
    if docker == "on":
        lines.append(check_line("ok", "Docker", "켜져 있어요", stream=stream))
    else:
        failed = True
        short = {"docker-off": "꺼져 있어요", "docker-missing": "없어요", "docker-blocked": "샌드박스가 소켓을 막았어요",
                 "docker-permission": "소켓을 쓸 권한이 없어요"}.get(docker, "답하지 않아요")
        lines.append(check_line("fail", "Docker", short, stream=stream))
        todo.append(docker_issue)

    server, server_issue, health = server_state(url, env)
    if server == "on":
        degraded = (health or {}).get("degraded")
        if degraded:
            lines.append(check_line("warn", "서버", f"켜져 있지만 확인할 것이 있어요: {degraded}", url, stream=stream))
        else:
            lines.append(check_line("ok", "서버", "켜져 있어요", url, stream=stream))
    else:
        failed = True
        short = {"refused": "꺼져 있어요", "blocked": "샌드박스가 연결을 막았어요", "proxy": "샌드박스 프록시가 막았어요",
                 "timeout": "답하지 않아요", "dns": "주소를 찾지 못했어요", "reset": "연결을 끊었어요",
                 "proxy-down": "프록시에 닿지 못했어요"}.get(server, "닿지 못했어요")
        if server == "refused" and sandbox(env):
            short = "닿지 못했어요(꺼져 있거나 샌드박스가 막았어요)"
        lines.append(check_line("fail", "서버", short, url, stream=stream))
        if not (server_issue.kind in ("blocked", "proxy") and any(p.kind == "docker-blocked" for p in todo)):
            todo.append(server_issue)

    token_file, _, token_error = find_token(env)
    if env.get("FORTEACHERS_TOKEN", "").strip():
        lines.append(check_line("ok", "연결정보", "FORTEACHERS_TOKEN 으로 받았어요", stream=stream))
    elif token_file is not None and token_error is None:
        lines.append(check_line("ok", "연결정보", "있어요", _shown(token_file), stream=stream))
    elif token_file is not None:
        failed = True
        lines.append(check_line("fail", "연결정보", "읽을 수 없어요", _shown(token_file), stream=stream))
        todo.append(token_problem(token_file, token_error, env))
    else:
        failed = True
        lines.append(check_line("fail", "연결정보", "아직 없어요", "(서버를 한 번 켜면 생겨요)", stream=stream))
        if server == "on":  # otherwise starting the server, already a step above, writes it
            todo.append(token_problem(ROOT / "data" / "agent-token", env=env))

    for name in ("claude", "codex"):  # one of them, or another agent following the skill: neither is required
        where = shutil.which(name)
        lines.append(check_line("ok", name, "", _shown(where), stream=stream) if where else
                     check_line("warn", name, "없어요", "(자동 응답에만 필요해요)", stream=stream))
    lines.append(check_line("ok", "python3", f"Python {sys.version.split()[0]}", stream=stream))

    inside = sandbox(env)
    blocked = [what for what, hit in (("서버 연결", server in ("blocked", "proxy")),
                                      ("Docker 소켓", docker == "docker-blocked")) if hit]
    if inside or blocked:
        name = inside["name"] if inside else "에이전트 샌드박스(또는 방화벽)"
        evidence = f"({inside['evidence']})" if inside else "(연결이 EPERM으로 막혔어요)"
        text = f"{name} 안이에요 · 막힌 것: {', '.join(blocked) if blocked else '없어요'}"
        lines.append(check_line("warn" if blocked else "ok", "샌드박스", text, evidence, stream=stream))
    else:
        where = "(Claude Code 안, 샌드박스 꺼짐)" if env.get("CLAUDECODE") == "1" else "(일반 터미널)"
        lines.append(check_line("ok", "샌드박스", "밖에서 돌고 있어요", where, stream=stream))

    print("\n".join(lines), file=stream)
    # What to do, the sandbox first: while it blocks, nothing behind it can be checked.
    for problem in sorted(todo, key=lambda found: found.kind not in ("blocked", "proxy", "docker-blocked")):
        print(file=stream)
        report(problem, stream)
    if not todo and not failed:
        print(term.hint("모두 괜찮아요. 대시보드: " + url.replace("127.0.0.1", "localhost"), stream), file=stream)
    return 1 if failed else 0


def check(env=None, stream=None) -> int:
    server, issue, _ = server_state(env=env)
    if server == "on":
        return 0
    report(issue, stream)
    return 1


def started(env=None, stream=None) -> int:
    """After `docker compose up`: the server did not answer in time. A sandbox in the way says so; anything else is
    a server that did not start, whose reason is in its log."""
    server, issue, _ = server_state(env=env)
    if server == "on":
        return 0
    if issue.kind not in ("blocked", "proxy"):
        issue = Problem("not-started", f"서버가 90초 안에 켜지지 않았어요({server_url(env)}).",
                        ["./ft logs 로 이유를 확인해 주세요."])
    report(issue, stream or sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    command = argv[0] if argv else "doctor"
    if command == "doctor":
        return doctor()
    if command == "check":
        return check(stream=sys.stderr)
    if command == "healthy":
        return 0 if server_state(timeout=3)[0] == "on" else 1
    if command == "started":
        return started()
    if command == "docker":
        report(docker_problem(" ".join(argv[1:])), sys.stderr)
        return 1
    print(f"모르는 명령이에요: {command}. doctor, check, healthy, started, docker 가운데 하나를 써 주세요.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
