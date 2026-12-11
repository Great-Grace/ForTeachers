"""How ./ft says why it could not reach the server or Docker (agent/reach.py): one cause per failure and the next
step, the agent sandboxes named from their documented variables or from EPERM, and plain lines off a terminal."""

import contextlib
import errno
import http.client
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "agent"))
import desk
import reach
import term
import worker

ANSI = "\x1b["
PLAIN = {"FORCE_COLOR": "", "NO_COLOR": "", "TERM": "xterm-256color"}
CODEX = {"CODEX_SANDBOX": "seatbelt", "CODEX_SANDBOX_NETWORK_DISABLED": "1"}
CLAUDE = {"SANDBOX_RUNTIME": "1", "CLAUDECODE": "1"}


def free_port() -> int:
    """A port nothing listens on: bound once to learn it, then closed."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def seatbelt() -> bool:
    """Whether sandbox-exec can wrap a command here (macOS, and not already inside a sandbox that forbids it)."""
    if sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        return False
    return subprocess.run(["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
                          capture_output=True, check=False).returncode == 0


@contextlib.contextmanager
def answering(status: int, body: bytes = b"<html><body><h1>502 Bad Gateway</h1></body></html>"):
    """Something at the server's address that answers every request with `status` and an HTML page (a proxy, another
    program, a server that broke): yields its URL."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def clean_env(**extra: str) -> dict:
    """This process's environment without any agent's sandbox variables (the test itself may run in one)."""
    env = {key: value for key, value in os.environ.items()
           if key not in ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "SANDBOX_RUNTIME", "CLAUDECODE",
                          "FORCE_COLOR", "NO_COLOR", "FORTEACHERS_TOKEN")}
    return {**env, **extra}


class CauseTests(unittest.TestCase):
    def test_each_connection_error_has_its_own_cause(self):
        cases = {
            urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")): "refused",
            urllib.error.URLError(PermissionError(errno.EPERM, "Operation not permitted")): "blocked",
            urllib.error.URLError(OSError(errno.EACCES, "Permission denied")): "blocked",
            urllib.error.URLError(TimeoutError("timed out")): "timeout",
            TimeoutError("timed out"): "timeout",
            urllib.error.URLError(socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")): "dns",
            http.client.RemoteDisconnected("Remote end closed connection"): "reset",
            urllib.error.URLError(ConnectionResetError(errno.ECONNRESET, "reset")): "reset",
        }
        for error, kind in cases.items():
            with self.subTest(error=repr(error)):
                self.assertEqual(reach.cause(error), kind)

    def test_the_sandbox_is_named_from_the_variables_the_agents_set(self):
        self.assertEqual(reach.sandbox(CODEX)["agent"], "codex")
        self.assertTrue(reach.sandbox(CODEX)["network_off"])
        self.assertEqual(reach.sandbox({"SANDBOX_RUNTIME": "1"})["agent"], "claude")
        self.assertIsNone(reach.sandbox({"CLAUDECODE": "1"}))  # Claude Code without its sandbox
        self.assertEqual(reach.agent({"CLAUDECODE": "1"}), "claude")
        self.assertIsNone(reach.sandbox({}))


class MessageTests(unittest.TestCase):
    URL = "http://127.0.0.1:59999"
    BLOCKED = urllib.error.URLError(PermissionError(errno.EPERM, "Operation not permitted"))
    REFUSED = urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused"))

    def assert_sentence(self, problem: reach.Problem):
        """해요체, a cause and at least one step, no raw urllib text, and the token never in it."""
        text = reach.render(problem, io.StringIO())
        self.assertTrue(problem.steps, problem)
        self.assertRegex(problem.cause, r"요(\(.*\))?\.$")
        self.assertNotIn("urlopen error", text)
        self.assertNotIn("Errno", text)
        self.assertNotIn(ANSI, text)
        return text

    def test_a_server_that_is_off_says_so_and_how_to_start_it(self):
        problem = reach.connection_problem(self.REFUSED, self.URL, {})
        text = self.assert_sentence(problem)
        self.assertEqual(problem.kind, "refused")
        self.assertIn("서버가 꺼져 있어요", text)
        self.assertIn(self.URL, text)
        self.assertIn("다음: ./ft server", text)
        self.assertNotIn("샌드박스", text)

    def test_a_sandbox_block_names_the_sandbox_and_the_allow_step_for_that_agent(self):
        codex = self.assert_sentence(reach.connection_problem(self.BLOCKED, self.URL, CODEX))
        self.assertIn("Codex 샌드박스가", codex)
        self.assertIn("network_access = true", codex)
        self.assertNotIn("excludedCommands", codex)
        claude = self.assert_sentence(reach.connection_problem(self.BLOCKED, self.URL, CLAUDE))
        self.assertIn("Claude Code 샌드박스가", claude)
        self.assertIn('"excludedCommands": ["./ft *"]', claude)
        self.assertNotIn("network_access", claude)
        unknown = self.assert_sentence(reach.connection_problem(self.BLOCKED, self.URL, {}))
        for step in ("network_access = true", "excludedCommands", "docs/SETUP.md"):
            self.assertIn(step, unknown)

    def test_refused_inside_a_sandbox_does_not_claim_the_server_is_off(self):
        # Codex on Linux runs commands in their own network namespace: a closed port there is "refused" too.
        text = self.assert_sentence(reach.connection_problem(self.REFUSED, self.URL, CODEX))
        self.assertNotIn("서버가 꺼져 있어요", text)
        self.assertIn("꺼져 있거나, Codex 샌드박스가 막고 있어요", text)

    def test_timeouts_names_and_dropped_connections_each_say_what_to_do(self):
        for error, kind, step in ((TimeoutError("timed out"), "timeout", "./ft logs"),
                                  (urllib.error.URLError(socket.gaierror(8, "nodename")), "dns", "FORTEACHERS_URL"),
                                  (http.client.RemoteDisconnected("closed"), "reset", "./ft logs")):
            with self.subTest(kind=kind):
                problem = reach.connection_problem(error, self.URL, {})
                self.assertEqual(problem.kind, kind)
                self.assertIn(step, self.assert_sentence(problem))

    def test_a_sandbox_proxy_and_a_rejected_token_are_told_apart_from_the_servers_answers(self):
        with mock.patch.dict(os.environ, {"http_proxy": "http://localhost:3128", "no_proxy": ""}, clear=False):
            proxy = reach.http_problem(403, b"<html>blocked by sandbox</html>", self.URL, CLAUDE)
        self.assertEqual(proxy.kind, "proxy")
        self.assertIn("excludedCommands", self.assert_sentence(proxy))
        token = reach.http_problem(401, b'{"error": {"message": "x"}}', self.URL, {})
        self.assertEqual(token.kind, "token")
        self.assert_sentence(token)
        self.assertIsNone(reach.http_problem(404, b'{"error": {"message": "not found"}}', self.URL, {}))

    def test_a_file_the_sandbox_will_not_let_us_write_is_not_called_a_server_problem(self):
        error = PermissionError(errno.EPERM, "Operation not permitted", "/repo/.forteachers/requests/x/input.json")
        problem = reach.problem_of(error, self.URL, CODEX)
        self.assertEqual(problem.kind, "file")
        text = self.assert_sentence(problem)
        self.assertIn("input.json", text)
        self.assertIn("workspace-write", text)

    def test_on_a_terminal_the_cause_gets_a_mark_and_the_steps_are_quiet(self):
        with mock.patch.dict(os.environ, {"FORCE_COLOR": "1"}):
            text = reach.render(reach.connection_problem(self.REFUSED, self.URL, {}), io.StringIO())
        self.assertIn(ANSI, text)
        self.assertIn("✗", text)
        with mock.patch.dict(os.environ, PLAIN):
            plain = reach.render(reach.connection_problem(self.REFUSED, self.URL, {}), io.StringIO())
        self.assertEqual(plain.splitlines()[0], f"서버가 꺼져 있어요({self.URL} 에서 연결을 받지 않아요).")
        self.assertTrue(plain.splitlines()[1].startswith("다음: "))


class DockerTests(unittest.TestCase):
    def test_docker_off_denied_and_without_permission_are_three_messages(self):
        orbstack = ("failed to connect to the docker API at unix:///Users/t/.orbstack/run/docker.sock; check if the path "
                    "is correct and if the daemon is running: dial unix /Users/t/.orbstack/run/docker.sock: connect: no "
                    "such file or directory")
        desktop = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"
        self.assertEqual(reach.docker_problem(orbstack, {}).kind, "docker-off")
        self.assertEqual(reach.docker_problem(desktop, {}).kind, "docker-off")
        blocked = reach.docker_problem("dial unix /var/run/docker.sock: connect: operation not permitted", CODEX)
        self.assertEqual(blocked.kind, "docker-blocked")
        self.assertIn("선생님 터미널에서", blocked.steps[0])
        linux = "permission denied while trying to connect to the Docker daemon socket at unix:///var/run/docker.sock"
        with mock.patch.object(reach.sys, "platform", "linux"), mock.patch.object(reach, "_socket_errno", return_value=errno.EACCES):
            self.assertEqual(reach.docker_problem(linux, {}).kind, "docker-permission")
        with mock.patch.object(reach, "_socket_errno", return_value=errno.EPERM):
            self.assertEqual(reach.docker_problem(linux, {}).kind, "docker-blocked")
        self.assertEqual(reach.docker_problem(linux, CLAUDE).kind, "docker-blocked")


class CommandTests(unittest.TestCase):
    """The commands an agent runs, against an address nothing listens on: plain lines, the real cause, exit 1."""

    def setUp(self):
        self.url = f"http://127.0.0.1:{free_port()}"
        patch = mock.patch.dict(os.environ, {**PLAIN, "FORTEACHERS_URL": self.url, "FORTEACHERS_TOKEN": "t0ken-never-shown"})
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "SANDBOX_RUNTIME"):
            if name in os.environ:
                saved = os.environ.pop(name)
                self.addCleanup(os.environ.__setitem__, name, saved)

    def run_main(self, main, *argv: str) -> tuple[int, str]:
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = main(list(argv))
        return code, printed.getvalue()

    def test_list_and_next_name_a_stopped_server_in_plain_lines(self):
        for main, argv in ((desk.main, ("list",)), (worker.main, ("next", "--wait", "0"))):
            with self.subTest(argv=argv):
                code, out = self.run_main(main, *argv)
                self.assertEqual(code, 1)
                self.assertNotIn(ANSI, out)
                self.assertNotIn("t0ken-never-shown", out)
                self.assertEqual(out.splitlines()[0], f"서버가 꺼져 있어요({self.url} 에서 연결을 받지 않아요).")
                self.assertIn("다음: ./ft server", out)

    def test_an_unreadable_token_file_is_named_without_its_value(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root reads any file")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "agent-token"
            path.write_text("secret-value-xyz")
            path.chmod(0)  # the folder stays writable, so the temporary folder still removes it
            with mock.patch.dict(os.environ, {"FORTEACHERS_TOKEN": "", "FORTEACHERS_DATA_PATH": folder}), \
                    self.assertRaises(SystemExit) as stopped:
                worker.token()
        text = str(stopped.exception.code)
        self.assertIn("연결 정보 파일", text)
        self.assertIn("다음:", text)
        self.assertNotIn("secret-value-xyz", text)

    def test_a_token_folder_that_cannot_be_read_is_a_read_problem_not_a_crash(self):
        # A sandbox that denies reads under data/, or a folder without search permission: Path.is_file() raises there.
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root reads any folder")
        with tempfile.TemporaryDirectory() as parent:
            folder = Path(parent) / "data"
            folder.mkdir()
            (folder / "agent-token").write_text("secret-value-xyz")
            folder.chmod(0)
            try:
                with mock.patch.dict(os.environ, {"FORTEACHERS_TOKEN": "", "FORTEACHERS_DATA_PATH": str(folder)}):
                    with self.assertRaises(SystemExit) as stopped:
                        worker.token()
                    out = io.StringIO()
                    with mock.patch.object(reach, "docker_state", return_value=("on", None)):
                        code = reach.doctor(None, out)
            finally:
                folder.chmod(0o700)
        text = str(stopped.exception.code)
        self.assertIn("연결 정보 파일", text)
        self.assertIn("data/ 읽기", text)
        self.assertNotIn("쓰기를 허용", text)
        self.assertNotIn("secret-value-xyz", text)
        self.assertEqual(code, 1)
        self.assertIn("연결정보   읽을 수 없어요", out.getvalue())
        self.assertNotIn("secret-value-xyz", out.getvalue())

    def test_a_server_that_answers_with_an_error_is_not_called_unreached(self):
        with answering(500) as url, mock.patch.dict(os.environ, {"FORTEACHERS_URL": url}):
            results = [self.run_main(worker.main, "next", "--wait", "0"), self.run_main(desk.main, "list"),
                       self.run_main(desk.main, "new", "제목", "--text", "x=1")]
            worker._told.clear()
            self.addCleanup(worker._told.clear)
            with self.assertRaises(OSError) as failed:
                worker.claim("w", "claude", 0)
            logged = worker.unreachable(failed.exception, 1)
        for code, out in results:
            self.assertEqual(code, 1, out)
            self.assertEqual(out.splitlines()[0], f"서버가 요청에 오류(HTTP 500)로 답했어요({url}).")
            self.assertIn("다음: ./ft logs", out)
            for raw in ("<html>", "server answered", "실패:", "닿지 못했어요"):
                self.assertNotIn(raw, out)
        self.assertIn("오류(HTTP 500)로 답했어요", logged)
        self.assertNotIn("닿지 못했어요", logged)
        self.assertNotIn("<html>", logged)

    def test_an_answer_file_that_is_missing_or_not_json_says_which_and_what_to_do(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Path(folder) / "answer.json"
            broken.write_text('{\n "a": 1\n "b": 2\n}')
            missing = self.run_main(worker.main, "answer", "abc", str(Path(folder) / "none.json"))
            wrong = self.run_main(worker.main, "answer", "abc", str(broken))
        self.assertEqual(missing[0], 2)
        self.assertIn("파일이 없어요(", missing[1])
        self.assertIn("다음: 경로가 맞는지", missing[1])
        self.assertEqual(wrong[0], 2)
        self.assertIn("JSON이 아니에요(3번째 줄", wrong[1])
        self.assertIn("다음: 파일에 JSON 객체 하나만", wrong[1])
        for out in (missing[1], wrong[1]):
            self.assertNotIn("Errno", out)
            self.assertNotIn("Expecting", out)

    def test_the_worker_usage_names_the_command_people_type(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
            worker.main(["run", "--parallel", "x"])
        self.assertIn("쓰는 법: ./ft worker", errors.getvalue())
        self.assertNotIn("./ft run", errors.getvalue())

    def test_doctor_shows_paths_under_home_with_a_tilde(self):
        self.assertEqual(reach._shown(Path.home() / ".local" / "bin" / "claude"), str(Path("~/.local/bin/claude")))
        self.assertEqual(reach._shown(reach.ROOT / "data" / "agent-token"), str(Path("data/agent-token")))

    def test_a_mistyped_command_line_is_explained_in_korean_with_how_to_write_it(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as stopped:
            desk.main(["open"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("빠진 값이 있어요: ID.", errors.getvalue())
        self.assertIn("쓰는 법: ./ft open", errors.getvalue())
        self.assertIn("./ft help", errors.getvalue())
        self.assertEqual(term.argument_error("argument number: invalid int value: 'x'"),
                         "number 에는 숫자를 써요('x'는 숫자가 아니에요).")

    def test_next_lays_its_request_out_inside_the_repository(self):
        # Workspace-write sandboxes let an agent write only inside the folder it works in.
        self.assertTrue(worker._requests_folder().is_relative_to(worker.ROOT))
        self.assertTrue(worker.log_path(None).is_relative_to(worker.ROOT))

    def test_the_worker_log_explains_a_failure_once_and_then_keeps_to_one_line(self):
        worker._told.clear()
        self.addCleanup(worker._told.clear)
        with mock.patch.dict(os.environ, CODEX):
            first = worker.unreachable(MessageTests.BLOCKED, 2)
            again = worker.unreachable(MessageTests.BLOCKED, 4)
        self.assertIn("network_access = true", first)
        self.assertTrue(first.endswith("2초 뒤 다시 시도해요."))
        self.assertEqual(len(again.splitlines()), 1)
        self.assertIn("Codex 샌드박스가", again)

    def test_doctor_names_the_sandbox_and_what_it_blocks(self):
        blocked = reach.docker_problem("connect: operation not permitted", CODEX)
        out = io.StringIO()
        with mock.patch.object(reach, "docker_state", return_value=("docker-blocked", blocked)), \
                mock.patch.object(reach, "server_state", return_value=(
                    "blocked", reach.connection_problem(MessageTests.BLOCKED, self.url, CODEX), None)):
            code = reach.doctor({**CODEX, "FORTEACHERS_URL": self.url}, out)
        text = out.getvalue()
        self.assertEqual(code, 1)
        self.assertNotIn(ANSI, text)
        self.assertIn("! 샌드박스   Codex 샌드박스 안이에요 · 막힌 것: 서버 연결, Docker 소켓", text)
        self.assertIn("CODEX_SANDBOX=seatbelt", text)
        self.assertIn("network_access = true", text)


class ShellTests(unittest.TestCase):
    """./ft itself, as an agent's shell runs it: output to a pipe."""

    def ft(self, *argv: str, env: dict | None = None, prefix: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
        return subprocess.run([*prefix, str(ROOT / "ft"), *argv], capture_output=True, text=True, timeout=60,
                              env=clean_env(**(env or {})), check=False)

    def test_help_is_plain_in_a_pipe_and_lists_every_command(self):
        done = self.ft("help")
        self.assertEqual(done.returncode, 0)
        self.assertNotIn(ANSI, done.stdout)
        for command in ("up", "server", "down", "doctor", "logs", "update", "list", "new", "read", "make", "job", "open",
                        "save", "page", "export", "versions", "restore", "delete", "worker", "next", "answer", "report",
                        "usage"):
            self.assertRegex(done.stdout, rf"(?m)^  \./ft {command}\b")
        rows = [re.match(r"^(  \./ft .*?)( {2,})(\S.*)$", line) for line in done.stdout.splitlines()
                if line.startswith("  ./ft ")]
        self.assertTrue(rows and all(rows))
        starts = {term.width(row.group(1) + row.group(2)) for row in rows}
        self.assertEqual(len(starts), 1, starts)  # every description starts in the same terminal column
        coloured = self.ft("help", env={"FORCE_COLOR": "1"})
        self.assertIn(ANSI, coloured.stdout)

    def test_a_mistyped_command_suggests_the_nearest_one(self):
        done = self.ft("lsit")
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stderr.splitlines(), ["모르는 명령이에요: lsit",
                                                    "다음: 혹시 ./ft list 인가요? 전체 명령은 ./ft help 로 볼 수 있어요."])
        option = self.ft("--version")
        self.assertEqual(option.returncode, 2)
        self.assertEqual(option.stderr.splitlines()[0], "모르는 옵션이에요: --version")

    def test_force_color_0_keeps_the_output_plain(self):
        for value in ("0", "false"):
            with self.subTest(value=value):
                self.assertNotIn(ANSI, self.ft("lsit", env={"FORCE_COLOR": value}).stderr)
                with mock.patch.dict(os.environ, {"FORCE_COLOR": value}):
                    self.assertFalse(term.enabled(io.StringIO()))

    def stand_ins(self, folder: str, **scripts: str) -> dict:
        """PATH with stand-ins for the named commands put first, each running its shell lines."""
        for name, body in scripts.items():
            tool = Path(folder) / name
            tool.write_text(f"#!/bin/sh\n{body}\n")
            tool.chmod(0o755)
        return {"PATH": f"{folder}:{os.environ.get('PATH', '')}"}

    def test_a_failed_compose_up_or_pull_names_the_cause_and_the_next_step(self):
        # Docker is on (`docker info` works); what fails is the step after it, with the tool's own English text.
        taken = "Error response from daemon: Bind for 127.0.0.1:8030 failed: port is already allocated"
        with tempfile.TemporaryDirectory() as folder:
            path = self.stand_ins(folder, docker=f'[ "$1" = info ] && exit 0\necho "{taken}" >&2\nexit 1',
                                  git='echo "error: Your local changes would be overwritten by merge." >&2\nexit 1')
            server = self.ft("server", env={**path, "FT_NO_OPEN": "1"})
            update = self.ft("update", env=path)
        self.assertEqual(server.returncode, 1)
        self.assertIn("서버를 켜지 못했어요(이유는 위 Docker 메시지예요).", server.stderr)
        self.assertIn("다음: 'port is already allocated'이면", server.stderr)
        self.assertIn("FORTEACHERS_PORT=8031 ./ft server", server.stderr)
        self.assertEqual(update.returncode, 1)
        self.assertIn("새 버전을 받지 못했어요", update.stderr)
        self.assertIn("다음: git status", update.stderr)

    @unittest.skipUnless(seatbelt(), "macOS Seatbelt, outside another sandbox")
    def test_a_sandbox_that_denies_reading_data_is_named_by_doctor_and_next(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "agent-token").write_text("secret-value-xyz")
            real = os.path.realpath(folder)
            policy = f'(version 1)(allow default)(deny file-read* (subpath "{real}"))'
            env = {"FORTEACHERS_DATA_PATH": real, "FORTEACHERS_URL": f"http://127.0.0.1:{free_port()}",
                   "PATH": "/usr/bin:/bin"}  # no docker here: doctor's Docker line is quick and beside the point
            doctor = self.ft("doctor", env=env, prefix=("sandbox-exec", "-p", policy))
            taken = self.ft("next", "--wait", "0", env=env, prefix=("sandbox-exec", "-p", policy))
        self.assertEqual(doctor.returncode, 1)
        self.assertNotIn("Traceback", doctor.stdout + doctor.stderr)
        self.assertIn("읽을 수 없어요", doctor.stdout)
        self.assertEqual(taken.returncode, 1)
        self.assertNotIn("Traceback", taken.stdout + taken.stderr)
        self.assertIn("연결 정보 파일", taken.stderr)
        self.assertIn("data/ 읽기", taken.stderr)
        self.assertNotIn("쓰기를 허용", taken.stdout + taken.stderr)
        self.assertNotIn("secret-value-xyz", doctor.stdout + taken.stdout + taken.stderr)

    def test_list_against_a_stopped_server_prints_the_cause_not_the_raw_error(self):
        done = self.ft("list", env={"FORTEACHERS_URL": f"http://127.0.0.1:{free_port()}"})
        self.assertEqual(done.returncode, 1)
        self.assertNotIn(ANSI, done.stdout)
        self.assertNotIn("urlopen error", done.stdout)
        self.assertIn("서버가 꺼져 있어요", done.stdout)

    @unittest.skipUnless(seatbelt(), "macOS Seatbelt, outside another sandbox")
    def test_inside_a_seatbelt_sandbox_list_says_the_sandbox_blocked_it(self):
        # What Codex does on macOS with network access off: every outbound connection is refused with EPERM.
        policy = "(version 1)(allow default)(deny network-outbound)"
        done = self.ft("list", env={**CODEX, "FORTEACHERS_URL": f"http://127.0.0.1:{free_port()}"},
                       prefix=("sandbox-exec", "-p", policy))
        self.assertEqual(done.returncode, 1)
        self.assertIn("Codex 샌드박스가 이 컴퓨터의 서버", done.stdout)
        self.assertIn("Operation not permitted", done.stdout)
        self.assertIn("network_access = true", done.stdout)
        self.assertNotIn("서버가 꺼져 있어요", done.stdout)


if __name__ == "__main__":
    unittest.main()
