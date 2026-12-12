"""Real ephemeral HTTP test support and controllable external-generation seam."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from dataclasses import dataclass
from http.client import HTTPConnection
from pathlib import Path

from server.app import Application, HTTPServer
from server.config import Config
from server.harness import GenerationInput, Generator
from server.models import APIError, Check, Solution, Step, User


class ControlledGenerator:
    """Events gate external work, allowing exact subscription-before-release tests."""

    def __init__(self, initial_policy_version: int = 1):
        self.started = threading.Event()
        self.release = threading.Event()
        self.frames: list[str] = []
        self.requests: list[GenerationInput] = []
        self.policy_version = initial_policy_version

    def get_policy(self, user: User) -> dict[str, object]:
        return {"teacher_id": user.id, "version": self.policy_version}

    def generate(self, user: User, request: GenerationInput) -> Solution:
        self.started.set()
        self.requests.append(request)
        if not self.release.wait(10):
            raise APIError(504, "test_timeout", "Test provider was not released.")
        self.frames.append(request.frame)
        if request.problem.text == "fail":
            raise APIError(502, "test_failure", "Deterministic provider failure.")
        if request.problem.text == "crash":
            raise TypeError("Deterministic unexpected failure.")
        if request.problem.text == "fail-check":
            return draft().model_copy(update={"checks": [Check(status="fail", message="Math check failed.")]})
        return draft()


def draft() -> Solution:
    return Solution(title="Test provider draft", summary="Review",
                    steps=[Step(heading="Solve", body="Teacher explanation", latex="x=2")],
                    finalAnswer="2", checks=[Check(status="warning", message="Test output is not verified.")],
                    status="draft", model=None)


@dataclass(frozen=True, slots=True)
class Reply:
    status: int
    data: dict
    headers: dict
    body: bytes


class Browser:
    def __init__(self, server: HTTPServer):
        self.port = server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def request(self, method: str, path: str, payload=None, *, raw: bytes | None = None,
                headers=None) -> Reply:
        body = raw if raw is not None else json.dumps(payload or {}).encode() if method != "GET" else None
        merged = {"Origin": self.origin, "Content-Type": "application/json"}
        merged.update(headers or {})
        # Generous read timeout like the event stream's: at load 25-140 a request (register, upload) took more than 5 s
        # and failed whole server suites (integration verify 2026-10-29); no test measures request latency
        connection = HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            connection.request(method, path, body=body, headers=merged)
            response = connection.getresponse()
            data = response.read()
            response_headers = dict(response.getheaders())
            decoded = json.loads(data) if data and response_headers.get("Content-Type") == "application/json" else {}
            return Reply(response.status, decoded, response_headers, data)
        finally:
            connection.close()

    def worksheet(self) -> dict:
        return self.request("POST", "/api/worksheets", {"title": "Worksheet"}).data

    def source(self, worksheet: dict, body: bytes, mime: str = "text/plain") -> dict:
        response = self.request("POST", f"/api/worksheets/{worksheet['id']}/source", raw=body,
                                headers={"Content-Type": mime, "X-File-Name": "input.txt"})
        assert response.status == 200, response.data
        return response.data

    def patch(self, worksheet: dict) -> Reply:
        """Saves the worksheet; one still on "auto" gets an audience, since generation requires one."""
        body = {key: worksheet[key] for key in ("revision", "title", "frame", "problems")}
        body["audience"] = worksheet.get("audience") if worksheet.get("audience", "auto") != "auto" else "m1s1"
        return self.request("PATCH", f"/api/worksheets/{worksheet['id']}", body)

    def events(self, identifier: str) -> JobStream:
        return JobStream(self, identifier)


class JobStream:
    """A job event stream that reconnects at a clean end, like the browser's EventSource.

    transport._events closes a stream at Config.event_timeout while the job is still running; the
    browser reconnects after `retry`, so tests read the job through the same kind of client.
    """

    # A job may take this long before its stream reaches a terminal state. The test server closes the stream every
    # Config.event_timeout (2 s), so counting reconnects (10, about 22 s) failed jobs that only ran slowly: three
    # rejected-narration jobs take about 15 s alone and went past 22 s under load (2026-12-08).
    DEADLINE_SECONDS = 120

    def __init__(self, browser: Browser, identifier: str):
        self.browser = browser
        self.identifier = identifier
        self.reconnects = 0
        self.started = time.monotonic()
        self.connection: HTTPConnection | None = None
        self.response = None
        self._connect()

    def _connect(self) -> None:
        # Generous read timeout: a loaded machine can take several seconds before the first job event.
        connection = HTTPConnection("127.0.0.1", self.browser.port, timeout=30)
        connection.request("GET", f"/api/jobs/{self.identifier}/events")
        response = connection.getresponse()
        assert response.status == 200, response.read()
        self.connection, self.response = connection, response

    def close(self) -> None:
        if self.connection is not None:
            self.connection.close()
        self.connection = self.response = None

    def read(self) -> bytes:
        return self.response.read()

    def event(self) -> dict:
        while True:
            first = self.response.readline()
            if first == b"":
                self._reconnect()
                continue
            if first == b"retry: 3000\n":
                first = self.response.readline()
            assert first == b"event: job\n", first
            line = self.response.readline()
            assert line.startswith(b"data: "), line
            assert self.response.readline() == b"\n"
            return json.loads(line[6:])

    def _reconnect(self) -> None:
        waited = time.monotonic() - self.started
        assert waited < self.DEADLINE_SECONDS, (
            f"Job {self.identifier} had no terminal state after {waited:.0f} s ({self.reconnects + 1} streams)."
        )
        self.reconnects += 1
        self.close()
        self._connect()

    def terminal(self) -> list[dict]:
        events = []
        while True:
            notification = self.event()
            events.append(notification)
            if notification["state"] in ("completed", "failed"):
                return events


def event(stream: JobStream) -> dict:
    return stream.event()


def terminal(stream: JobStream) -> list[dict]:
    return stream.terminal()


class RunningServer:
    def __init__(self, generator: Generator | None = None, *, prepare: bool = True, job_retry: bool = True,
                 text_problems: bool = False, read_workers: int = 10,
                 provider: str = "agent", model_profile: str = "claude", published_port: int | None = None,
                 agent_verdict_wait: float = 3.0):
        self.temporary = tempfile.TemporaryDirectory(prefix="forteachers-http-")
        self.config = Config(data_path=Path(self.temporary.name), port=0, event_timeout=2, prepare=prepare,
                             job_retry=job_retry, text_problems=text_problems, read_workers=read_workers,
                             provider=provider, model_profile=model_profile,
                             published_port=published_port, agent_verdict_wait=agent_verdict_wait)
        self.app = Application(self.config, generator)
        self.server = HTTPServer(self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.browser = Browser(self.server)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.app.close()
        self.temporary.cleanup()

    def restart(self, generator: Generator | None = None) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.app.close()
        self.app = Application(self.config, generator)
        self.server = HTTPServer(self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.browser = Browser(self.server)
