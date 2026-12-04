"""HTTP boundary limits, the same-machine origin check and job stream framing."""

from __future__ import annotations

import hashlib
import json
import logging
import queue
import re
import socket
import sys
import time
from collections.abc import Callable, Sequence
from http.server import BaseHTTPRequestHandler
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

from pydantic import ValidationError

from server.models import APIError, User

if TYPE_CHECKING:
    from server.app import HTTPServer


# The app is self-contained (no CDN, no external fonts). blob: serves figure SVGs and downloads made in the page;
# the PDF preview is our own preview.pdf in an iframe; KaTeX needs inline styles. Nothing may frame the app.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self' blob:; frame-src 'self' blob:; object-src 'self'; "
       "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")

_PLACEHOLDER = re.compile(r"\{(\w+)(:int)?\}")


def _shape(path: str, placeholder: Callable[[re.Match[str]], str]) -> re.Pattern[str]:
    """A route path as a pattern, each `{name}` replaced by what `placeholder` says may stand there."""
    parts, at = [], 0
    for found in _PLACEHOLDER.finditer(path):
        parts += [re.escape(path[at:found.start()]), placeholder(found)]
        at = found.end()
    return re.compile("".join(parts) + re.escape(path[at:]))


class Route:
    """One API route: the method and path it answers, who may call it, and how the access log names it.

    A path is literal segments and `{name}` placeholders (`{name:int}` where a number belongs). Dispatch takes
    whatever stands in a placeholder, even nothing, and leaves it to the route's function to refuse it with its
    own message. The log is stricter: a request is named by a route's template only when its placeholders hold
    something (digits for `:int`), whatever its method; identifiers, page numbers and file names become
    placeholders, so one template groups every request of a route and nothing a teacher typed reaches the log.
    `log` is that template when it differs from the path (routes that share a shape), or None for a route
    logged by the request's own path."""

    def __init__(self, method: str, path: str, handler: Callable[..., None], *,
                 access: Literal["open", "agent", "user"] = "user", log: str | None = ""):
        self.method, self.path, self.handler, self.access = method, path, handler, access
        self.log = _PLACEHOLDER.sub(lambda found: "{" + found.group(1) + "}", path) if log == "" else log
        self._taken = _shape(path, lambda found: "([^/]*)")
        self._logged = _shape(path, lambda found: r"\d+" if found.group(2) else "[^/]+")

    def arguments(self, method: str, path: str) -> tuple[str, ...] | None:
        """What stands in the path's placeholders when the request is this route's, else None."""
        found = self._taken.fullmatch(path) if method == self.method else None
        return found.groups() if found else None

    def names(self, path: str) -> bool:
        """Whether the access log names a request for this path by this route."""
        return self._logged.fullmatch(path) is not None


def find_route(routes: Sequence[Route], method: str, path: str) -> tuple[Route | None, tuple[str, ...]]:
    """The route that answers the request and what stands in its placeholders; (None, ()) when none does."""
    for route in routes:
        arguments = route.arguments(method, path)
        if arguments is not None:
            return route, arguments
    return None, ()


def route_template(path: str, routes: Sequence[Route] = ()) -> str:
    """The route a request hit, without its identifiers, query string or file name."""
    if not path.startswith("/api/"):
        return "/static"
    for route in routes:
        if route.names(path):
            return route.log if route.log is not None else path[:120]
    return path[:120]


def record_access(**fields) -> None:
    """One JSON line per request on stderr: no bodies, query strings, cookies or tokens."""
    sys.stderr.write(json.dumps(fields, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stderr.flush()


class Transport(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    routes: tuple[Route, ...] = ()  # the API's table; the handler that dispatches from it sets it

    def __init__(self, request: socket.socket, client_address: tuple[str, int], server: HTTPServer):
        self.backend = server
        # Access-log fields; the route fills in the user once it has one.
        self._started = time.monotonic()
        self._status: int | None = None
        self._log_user: User | None = None
        super().__init__(request, client_address, server)

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, format: str, *args) -> None:
        return

    def _origin(self) -> None:
        """The dashboard is only ever opened on this machine: a request must name this server as its host and must
        not come from another site's page."""
        config = self.backend.app.config
        host = self.headers.get("Host", "")
        ports = {self.backend.server_port, config.published_port or self.backend.server_port}
        allowed_hosts = {f"{name}:{port}" for name in ("127.0.0.1", "localhost") for port in ports}
        allowed_hosts |= {"127.0.0.1:1420", "localhost:1420", "127.0.0.1:5173", "localhost:5173"}  # vite dev
        if host not in allowed_hosts or self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise APIError(403, "origin_rejected", "허용되지 않은 곳에서 온 요청이에요.")
        if self.command in ("POST", "PATCH", "DELETE", "PUT"):
            origin = self.headers.get("Origin")
            if origin and origin not in {f"http://{h}" for h in allowed_hosts}:
                raise APIError(403, "csrf_rejected", "허용되지 않은 곳에서 온 요청이에요.")

    def _body(self, limit: int) -> bytes:
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or self.headers.get("Transfer-Encoding") or self.headers.get("Content-Encoding"):
            raise APIError(411, "length_required", "요청 형식이 올바르지 않아요.")
        try:
            length = int(lengths[0])
        except ValueError:
            raise APIError(400, "invalid_length", "요청 형식이 올바르지 않아요.") from None
        if not 0 <= length <= limit:
            raise APIError(413, "body_limit", "보낸 내용이 너무 커요.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise APIError(400, "incomplete_body", "요청 내용이 끝까지 오지 않았어요. 다시 시도해 주세요.")
        return body

    def _json(self) -> bytes:
        if self.headers.get_content_type() != "application/json":
            raise APIError(415, "json_required", "요청 형식이 올바르지 않아요.")
        return self._body(self.backend.app.config.max_json)

    def _send(self, status: int, body: bytes, mime: str = "application/json",
              cache: str = "no-store", headers: dict[str, str] | None = None) -> None:
        self._status = status
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if mime.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        self.send_header("Connection", "close")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def _events(self, user: User, identifier: str) -> None:
        app = self.backend.app
        with app.jobs.subscribe(user, identifier) as (events, snapshot):
            self._status = 200
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"retry: 3000\n")
            deadline = time.monotonic() + app.config.event_timeout
            while True:
                self.wfile.write(f"event: job\ndata: {snapshot.model_dump_json()}\n\n".encode())
                self.wfile.flush()
                if snapshot.state in ("completed", "failed"):
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    snapshot = events.get(timeout=remaining)
                except queue.Empty:
                    break
        self.close_connection = True

    def _route(self) -> None:
        raise NotImplementedError

    def _handle(self) -> None:
        self._started = time.monotonic()
        try:
            self._route()
        except APIError as error:
            self._send(error.status, json.dumps({"error": {"code": error.code, "message": error.message}}).encode(),
                       headers=error.headers)
        except (ValidationError, UnicodeError, ValueError):
            self._send(422, '{"error":{"code":"invalid_input","message":"요청 형식이 올바르지 않아요."}}'.encode())
        except TimeoutError:
            self._send(408, '{"error":{"code":"read_timeout","message":"요청 본문을 읽는 시간이 초과되었어요."}}'.encode())
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            logging.getLogger(__name__).exception("http.request_failed")
            self._send(500, '{"error":{"code":"internal_error","message":"요청을 처리하지 못했어요."}}'.encode())
        finally:
            self._access_log()

    def _access_log(self) -> None:
        user = self._log_user
        record_access(ts=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), method=self.command,
                      route=route_template(urlsplit(self.path).path, self.routes), status=self._status or 500,
                      ms=round((time.monotonic() - self._started) * 1000, 1),
                      user=hashlib.sha256(user.id.encode()).hexdigest()[:12] if user else None)

    do_GET = _handle
    do_POST = _handle
    do_PATCH = _handle
    do_DELETE = _handle
    do_PUT = _handle
