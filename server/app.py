"""Same-origin stdlib HTTP transport with bounded connections and bodies."""

from __future__ import annotations

import hmac
import mimetypes
import secrets
import socket
import threading
from http.server import ThreadingHTTPServer
from typing import assert_never
from urllib.parse import parse_qs, quote, unquote, urlsplit

from agent_provider import AgentBroker, AgentProvider

from server.config import Config
from server.database import Database
from server.harness import Generator, LiveHarness, capabilities
from server.jobs import Jobs
from server.models import APIError, User

# Names this module had before the routes moved to server.routes; tests and tools still reach them here.
from server.routes import (  # noqa: F401
    DIAGRAM_SEMAPHORE,
    EXPORTS,
    RENDER_SEMAPHORE,
    RENDER_TIMEOUT,
    ROUTES,
    _asset_png,
    _figure_loader,
    _file_title,
    _render_slot,
)
from server.style import Style
from server.transport import Transport, find_route
from server.worksheets import Worksheets

# The one teacher of a local installation. Every table keeps its `owner` column, so data made by an earlier
# multi-teacher build stays readable by whoever owned it; a new installation only ever has this owner.
LOCAL_USER = User(id="local", email="local")


def _agent_token(config: Config) -> str:
    """The secret a worker on this machine shows on the agent routes, kept in the data folder so the worker can
    read it there (the folder is the teacher's own, mode 700)."""
    path = config.data_path / "agent-token"
    if path.is_file() and (token := path.read_text().strip()):
        return token
    token = secrets.token_urlsafe(32)
    path.write_text(token + "\n")
    path.chmod(0o600)
    return token


class Application:
    def __init__(self, config: Config, generator: Generator | None = None):
        self.config = config
        self.db = Database(config.data_path / "app.sqlite3")
        self.worksheets = Worksheets(self.db)
        with self.db.transaction() as db:
            db.execute("INSERT OR IGNORE INTO users VALUES (?,?,?,?)", (LOCAL_USER.id, LOCAL_USER.email, b"", b""))
        self.upload_slots = threading.BoundedSemaphore(2)
        self.agent_token = _agent_token(config)
        self.capabilities = capabilities(config, generator is not None)
        # Stage requests wait here for the teacher's agent (config.provider "agent"); unused under an API key.
        self.broker = AgentBroker(wait_for_agent=config.agent_wait)
        self.live = None
        if generator is None and self.capabilities.generation:
            self.live = LiveHarness(config, AgentProvider(self.broker) if config.provider == "agent" else None)
        generator = generator or self.live
        # The teacher's style lives in the engine's run store: the generator's own when it has one, else one the
        # app opens so the style screen works without a live generator (ADR-012).
        self.store = getattr(generator, "store", None)
        self.owned_store = self.store is None
        if self.owned_store:
            from store import RunStore
            self.store = RunStore(config.data_path / "runs.sqlite3")
        self.style = Style(self.db, self.store, self.worksheets)
        self.jobs = Jobs(self.db, generator, config, store=self.store)

    def close(self) -> None:
        self.broker.close()  # a run waiting for an agent ends now, so its job can save and stop
        self.jobs.close()
        if self.live is not None:
            self.live.close()
        if self.owned_store:
            self.store.close()
        self.db.close()


class HTTPServer(ThreadingHTTPServer):
    daemon_threads = False
    block_on_close = True
    allow_reuse_address = True

    def __init__(self, app: Application):
        self.app = app
        self.slots = threading.BoundedSemaphore(64)
        super().__init__((app.config.host, app.config.port), Handler)

    def process_request(self, request: socket.socket | tuple[bytes, socket.socket], client_address: tuple[str, int]) -> None:
        if self.slots.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            try:
                match request:
                    case socket.socket():
                        request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                    case tuple():
                        # ThreadingMixIn's signature also covers datagram servers.
                        request[1].sendto(b"Service Unavailable", client_address)
                    case unreachable:
                        assert_never(unreachable)
            finally:
                self.shutdown_request(request)

    def process_request_thread(self, request: socket.socket | tuple[bytes, socket.socket], client_address: tuple[str, int]) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(Transport):
    routes = ROUTES

    def _send_attachment(
        self, body: bytes, filename: str, mime: str = "application/zip", inline: bool = False
    ) -> None:
        self._status = 200
        self.send_response(200)
        self.send_header("Content-Type", mime)
        # ASCII fallback plus RFC 5987 UTF-8 name, so Korean worksheet titles survive the download.
        fallback = filename.encode("ascii", "ignore").decode() or "forteachers"
        disposition = "inline" if inline else "attachment"
        self.send_header(
            "Content-Disposition", f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def _route(self) -> None:
        """Static files, then the API's table. Health answers before any check; a worker's routes take its token
        instead of a browser's origin; every other route is the dashboard's and runs as the local teacher."""
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            self._static(path)
            return
        route, arguments = find_route(self.routes, self.command, path)
        if route is not None and route.access == "open":
            route.handler(self, None, *arguments)
            return
        if route is not None and route.access == "agent":
            self._agent()
            route.handler(self, LOCAL_USER, *arguments)
            return
        self._origin()
        self._log_user = LOCAL_USER
        if route is None:
            raise APIError(404, "not_found", "요청한 주소를 찾을 수 없어요.")
        route.handler(self, LOCAL_USER, *arguments)

    def _agent(self) -> None:
        """A worker's request: it shows the data folder's token, and it is not a page in a browser (a page of
        another site could otherwise ask this server on the teacher's behalf)."""
        given = self.headers.get("Authorization", "")
        if self.headers.get("Sec-Fetch-Site") or self.headers.get("Origin") or not hmac.compare_digest(
                given.encode(), f"Bearer {self.backend.app.agent_token}".encode()):
            raise APIError(401, "agent_token_required", "에이전트 연결 정보가 맞지 않아요. ./ft doctor 로 확인해 주세요.")

    def _edition(self) -> str:
        edition = parse_qs(urlsplit(self.path).query).get("edition", ["teacher"])[0]
        if edition not in ("teacher", "student"):
            raise APIError(422, "invalid_edition", "판본은 teacher 또는 student여야 해요.")
        return edition

    def _static(self, path: str) -> None:
        if self.command != "GET":
            raise APIError(404, "not_found", "요청한 주소를 찾을 수 없어요.")
        root = self.backend.app.config.dist_path.resolve()
        candidate = (root / unquote(path).lstrip("/")).resolve()
        if not candidate.is_relative_to(root):
            raise APIError(404, "not_found", "그림을 찾을 수 없어요.")
        if candidate.is_dir() or not candidate.exists() and "." not in candidate.name:
            candidate = root / "index.html"
        if not candidate.is_file():
            raise APIError(404, "not_found", "화면 파일을 찾을 수 없어요. 프런트엔드를 빌드해 주세요.")
        # Vite fingerprints files under assets/, so they never change; index.html must be revalidated.
        hashed = candidate.parent == root / "assets"
        self._send(200, candidate.read_bytes(), mimetypes.guess_type(candidate.name)[0] or "application/octet-stream",
                   cache="public, max-age=31536000, immutable" if hashed else "no-cache")

