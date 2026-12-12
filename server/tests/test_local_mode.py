"""The server as a single-user local program (ADR-015): no sign-in, only this machine's dashboard may ask, and a
worker's routes take the data folder's token."""

from __future__ import annotations

import json
import unittest
from http.client import HTTPConnection

from server.testing import RunningServer


def ask(running: RunningServer, method: str, path: str, *, body: bytes | None = None,
        headers: dict[str, str] | None = None) -> tuple[int, dict]:
    """One request with exactly the headers given (plus Host, the server's own unless one is given): no Origin
    and no Content-Type of a browser, unlike testing.Browser."""
    connection = HTTPConnection("127.0.0.1", running.server.server_port, timeout=30)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        return response.status, json.loads(data) if data else {}
    finally:
        connection.close()


class LocalModeTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.port = self.running.server.server_port

    def code(self, method: str, path: str, **headers: str) -> tuple[int, str | None]:
        status, data = ask(self.running, method, path, headers=headers)
        return status, data.get("error", {}).get("code")

    def test_session_is_the_local_teacher_without_any_cookie(self):
        status, data = ask(self.running, "GET", "/api/session")
        self.assertEqual((status, data["user"]), (200, {"id": "local", "email": "local"}))
        # and the dashboard's own routes answer the same way
        self.assertEqual(ask(self.running, "GET", "/api/worksheets"), (200, {"worksheets": []}))

    def test_the_routes_of_the_hosted_build_are_gone(self):
        for method, path in (("POST", "/api/auth/login"), ("POST", "/api/auth/register"), ("POST", "/api/auth/logout"),
                             ("GET", "/api/account/usage"), ("PUT", "/api/account/consent"),
                             ("POST", "/api/account/password"), ("POST", "/api/account/delete")):
            reply = self.running.browser.request(method, path, {"email": "teacher@example.com", "password": "teacher-pass-123"})
            self.assertEqual((reply.status, reply.data["error"]["code"]), (404, "not_found"), path)

    def test_a_foreign_host_is_refused(self):
        # a page elsewhere whose name resolves to this machine (DNS rebinding) still names its own host
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1:1", f"192.168.0.10:{self.port}"):
            self.assertEqual(self.code("GET", "/api/session", Host=host), (403, "origin_rejected"), host)
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            self.assertEqual(self.code("GET", "/api/session", Host=host), (200, None), host)

    def test_a_cross_site_request_is_refused(self):
        self.assertEqual(self.code("GET", "/api/session", **{"Sec-Fetch-Site": "cross-site"}), (403, "origin_rejected"))
        self.assertEqual(self.code("GET", "/api/session", **{"Sec-Fetch-Site": "same-origin"}), (200, None))
        # a write from another site's page is refused by its Origin too, and nothing is made
        status, data = ask(self.running, "POST", "/api/worksheets", body=b'{"title":"forged"}',
                           headers={"Content-Type": "application/json", "Origin": "https://evil.example"})
        self.assertEqual((status, data["error"]["code"]), (403, "csrf_rejected"))
        self.assertEqual(ask(self.running, "GET", "/api/worksheets")[1], {"worksheets": []})

    def test_published_port_makes_its_localhost_an_allowed_host(self):
        self.assertEqual(self.code("GET", "/api/session", Host="localhost:18123"), (403, "origin_rejected"))
        published = RunningServer(published_port=18123)
        self.addCleanup(published.close)
        for host in ("localhost:18123", "127.0.0.1:18123", f"127.0.0.1:{published.server.server_port}"):
            status, data = ask(published, "GET", "/api/session", headers={"Host": host})
            self.assertEqual((status, data.get("user")), (200, {"id": "local", "email": "local"}), host)
        # the dashboard opened on the published port writes from that origin
        status, _ = ask(published, "POST", "/api/worksheets", body=b'{"title":"Worksheet"}', headers={
            "Host": "localhost:18123", "Origin": "http://localhost:18123", "Content-Type": "application/json"})
        self.assertEqual(status, 201)
        self.assertEqual(ask(published, "GET", "/api/session", headers={"Host": "evil.example:18123"})[0], 403)


class AgentRouteTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.token = self.running.app.agent_token

    def next(self, **headers: str) -> tuple[int, dict]:
        return ask(self.running, "GET", "/api/agent/next?wait=0&worker=test-worker", headers=headers)

    def test_the_token_is_kept_in_the_data_folder_for_the_worker(self):
        path = self.running.config.data_path / "agent-token"
        self.assertEqual(path.read_text().strip(), self.token)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertGreaterEqual(len(self.token), 32)
        self.running.restart()  # the same token after a restart: a running worker keeps working
        self.assertEqual(self.running.app.agent_token, self.token)

    def test_a_missing_or_wrong_token_is_refused(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": self.token},
                        {"Authorization": f"Basic {self.token}"}, {"Authorization": f"Bearer {self.token}x"}):
            status, data = self.next(**headers)
            self.assertEqual((status, data["error"]["code"]), (401, "agent_token_required"), headers)
        for method, path in (("GET", "/api/agent/requests/none/image"), ("POST", "/api/agent/requests/none/answer")):
            status, data = ask(self.running, method, path, body=b"{}" if method == "POST" else None,
                               headers={"Content-Type": "application/json"})
            self.assertEqual((status, data["error"]["code"]), (401, "agent_token_required"), path)

    def test_a_page_in_a_browser_is_refused_even_with_the_token(self):
        bearer = f"Bearer {self.token}"
        for extra in ({"Origin": f"http://127.0.0.1:{self.running.server.server_port}"},
                      {"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "same-origin"}):
            status, data = self.next(Authorization=bearer, **extra)
            self.assertEqual((status, data["error"]["code"]), (401, "agent_token_required"), extra)

    def test_the_right_token_is_accepted_and_nothing_waits(self):
        self.assertEqual(self.next(Authorization=f"Bearer {self.token}"), (204, {}))
        # a request the broker does not hold: the token passed, so the answers are the routes' own
        bearer = {"Authorization": f"Bearer {self.token}"}
        self.assertEqual(ask(self.running, "GET", "/api/agent/requests/none/image", headers=bearer)[0], 404)
        status, data = ask(self.running, "POST", "/api/agent/requests/none/answer", body=b'{"output":{}}',
                           headers={**bearer, "Content-Type": "application/json"})
        self.assertEqual((status, data["error"]["code"]), (409, "request_gone"))

    def test_status_says_whether_a_worker_is_connected(self):
        browser = self.running.browser
        before = browser.request("GET", "/api/agent/status")
        self.assertEqual(before.status, 200)
        self.assertEqual((before.data["provider"], before.data["connected"], before.data["workers"]), ("agent", False, []))
        self.assertEqual((before.data["waiting"], before.data["answering"]), (0, 0))
        # the status is the dashboard's route: it needs no token, and a foreign host is refused like any other
        self.assertEqual(ask(self.running, "GET", "/api/agent/status", headers={"Host": "evil.example"})[0], 403)
        # When: a worker polls once
        self.assertEqual(self.next(Authorization=f"Bearer {self.token}")[0], 204)
        # Then
        after = browser.request("GET", "/api/agent/status").data
        self.assertTrue(after["connected"])
        self.assertEqual([(w["name"], w["busy"]) for w in after["workers"]], [("test-worker", False)])

    def held(self, running: RunningServer, verdict: tuple[str, str] | None):
        """A stage request a run is waiting on, claimed by test-worker; the run's check gives `verdict` (or none
        in time) once the answer arrives."""
        import threading

        from contracts import CallSpec, RouteSpec
        payload = {"input": [{"role": "developer", "content": [{"type": "input_text", "text": "Write the steps."}]},
                             {"role": "user", "content": [{"type": "input_text", "text": "{}"}]}]}
        broker = running.app.broker
        ticket = broker.ask(CallSpec("narrate", RouteSpec("narrate", "m", "high", 1000, 2000), payload,
                                     {"type": "object"}, "run:narrate:initial"))

        def run():
            broker.wait(ticket)
            if verdict:
                broker.judge(ticket.id, *verdict)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        bearer = {"Authorization": f"Bearer {running.app.agent_token}"}
        status, request = ask(running, "GET", "/api/agent/next?wait=2&worker=test-worker", headers=bearer)
        self.assertEqual((status, request["id"]), (200, ticket.id))
        return request["id"], {**bearer, "Content-Type": "application/json"}

    def test_an_answer_is_told_what_the_check_made_of_it(self):
        for verdict in (("accepted", ""), ("rejected", "rejected: 2단계의 식이 답과 달라요")):
            identifier, headers = self.held(self.running, verdict)
            status, data = ask(self.running, "POST", f"/api/agent/requests/{identifier}/answer?worker=test-worker",
                               body=b'{"output":{"steps":[]}}', headers=headers)
            self.assertEqual((status, data), (200, {"verdict": verdict[0], "reason": verdict[1]}))

    def test_a_check_that_takes_long_answers_pending_within_the_short_wait(self):
        import time
        quick = RunningServer(agent_verdict_wait=0.2)
        self.addCleanup(quick.close)
        identifier, headers = self.held(quick, None)
        started = time.monotonic()
        status, data = ask(quick, "POST", f"/api/agent/requests/{identifier}/answer?worker=test-worker",
                           body=b'{"output":{"steps":[]}}', headers=headers)
        self.assertEqual((status, data), (200, {"verdict": "pending", "reason": ""}))
        self.assertLess(time.monotonic() - started, 2.0)
        # A worker that does not want to wait at all says so; the query never lengthens the wait
        identifier, headers = self.held(self.running, None)
        started = time.monotonic()
        status, data = ask(self.running, "POST",
                           f"/api/agent/requests/{identifier}/answer?worker=test-worker&verdict_wait=0",
                           body=b'{"output":{"steps":[]}}', headers=headers)
        self.assertEqual((status, data["verdict"]), (200, "pending"))
        self.assertLess(time.monotonic() - started, 2.0)

    def test_a_refused_poll_does_not_count_as_a_worker(self):
        self.assertEqual(self.next(Authorization="Bearer wrong")[0], 401)
        self.assertFalse(self.running.browser.request("GET", "/api/agent/status").data["connected"])


if __name__ == "__main__":
    unittest.main()
