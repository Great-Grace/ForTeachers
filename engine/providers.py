"""Strict fixture replay and an environment-only OpenAI Responses adapter."""

from __future__ import annotations

import base64
import copy
import errno
import hashlib
import http.client
import json
import mimetypes
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Protocol

from contracts import CallSpec, ProviderResult, decode_wire
from ledger import PRICE_VERSION, PRICES


class _Busy(Exception):
    """A request refused before it ran: the rate limit or provider overload."""

    def __init__(self, status: int, retry_after: float | None):
        super().__init__(status)
        self.status, self.retry_after = status, retry_after


class _Unreached(Exception):
    """A request that never left this machine: no route, no DNS answer, or the connection was refused."""


# Failures before the request is sent; a timeout or a cut-off answer may already have been charged.
_UNSENT_ERRNOS = frozenset({errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTUNREACH, errno.ECONNREFUSED})


def _unsent(reason: object) -> bool:
    return isinstance(reason, socket.gaierror) or (isinstance(reason, OSError) and reason.errno in _UNSENT_ERRNOS)


def _error_type(raw: bytes) -> str:
    try:
        error = json.loads(raw).get("error", {})
    except (ValueError, AttributeError, TypeError):
        return ""
    return str(error.get("type") or error.get("code") or "") if isinstance(error, dict) else ""


def _retry_after(headers) -> float | None:
    try:
        value = float(headers.get("retry-after")) if headers is not None and headers.get("retry-after") else None
    except (TypeError, ValueError):
        return None
    return value if value is not None and 0 <= value <= 120 else None


class ProviderError(RuntimeError):
    def __init__(self, code: str, message: str, *, refused: bool = False):
        self.code = code
        self.message = message
        # The provider turned the request away before running it (a 4xx answer, or it was never sent), so nothing was
        # charged and the ledger releases its reservation instead of keeping it as unknown spend.
        self.refused = refused
        super().__init__(message)


class Provider(Protocol):
    def count_input_tokens(self, spec: CallSpec) -> int: ...

    def invoke(self, spec: CallSpec) -> ProviderResult: ...


class ReplayProvider:
    """Fixture identity includes all request inputs, route, stage, and schema."""

    def __init__(self, entries: list[dict] | str | Path):
        if isinstance(entries, (str, Path)):
            with Path(entries).open(encoding="utf-8") as stream:
                entries = [json.loads(line) for line in stream if line.strip()]
        if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
            raise ProviderError("replay_mismatch", "Replay entries must be objects")
        self.entries = copy.deepcopy(entries)
        self.calls = 0

    def _match(self, spec: CallSpec) -> dict:
        expected = {"stage": spec.stage, "route": asdict(spec.route),
                    "input_hash": spec.input_hash, "schema": spec.response_schema}
        matches = [entry for entry in self.entries if all(entry.get(k) == v for k, v in expected.items())]
        if len(matches) != 1:
            raise ProviderError("replay_mismatch", "Replay fixture does not uniquely match the complete call specification")
        return matches[0]

    def count_input_tokens(self, spec: CallSpec) -> int:
        entry = self._match(spec)
        count = entry.get("input_tokens")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ProviderError("replay_mismatch", "Replay fixture has no valid input token count")
        if count > spec.route.max_input_tokens:
            raise ProviderError("input_limit", "Replay input token limit exceeded")
        return count

    def invoke(self, spec: CallSpec) -> ProviderResult:
        entry = self._match(spec)
        self.count_input_tokens(spec)
        output = entry.get("output")
        if output is not None and not isinstance(output, dict):
            raise ProviderError("replay_mismatch", "Replay fixture output must be a native object")
        self.calls += 1
        return ProviderResult(
            output=copy.deepcopy(output), status=entry.get("status", "completed"),
            usage=copy.deepcopy(entry.get("usage")), response_id=entry.get("response_id"),
            model=entry.get("model", spec.route.model), latency_ms=entry.get("latency_ms"),
            error_code=entry.get("error_code"), error_message=entry.get("error_message"),
            provenance=entry.get("provenance", "replay"), refused=bool(entry.get("refused", False)),
        )


RAW_TEXT_LIMIT = 20000
# One backslash escape in JSON text: a valid one (\\, \", \/, \uXXXX, or \b \f \n \r \t not followed by a letter),
# else a LaTeX command such as \sqrt, \frac or \theta that the model did not escape.
_ESCAPE = re.compile(r'\\(?:(?P<ok>\\|["/]|u[0-9a-fA-F]{4}|[bfnrt](?![A-Za-z]))|(?P<latex>.))', re.DOTALL)


def _has_latex_control(value) -> bool:
    """A backspace or form feed in decoded text is an unescaped \\b or \\f of \\beta or \\frac, never prose."""
    if isinstance(value, str):
        return "\x08" in value or "\x0c" in value
    if isinstance(value, dict):
        return any(_has_latex_control(v) for v in value.values())
    return isinstance(value, list) and any(_has_latex_control(v) for v in value)


def _loads_lenient(text: str):
    """JSON whose LaTeX backslashes may be unescaped. DeepSeek writes $\\sqrt(2)$ inside a JSON string as \\sqrt, an
    invalid escape (narrate, 2026-10-19); \\frac is worse, a valid form feed followed by 'rac'. Either way the text is
    decoded again with every non-JSON backslash escaped. Valid escapes are kept."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        if "escape" not in error.msg:
            raise
    else:
        if not _has_latex_control(value):
            return value
    return json.loads(_ESCAPE.sub(lambda m: m.group(0) if m.group("ok") is not None else "\\\\" + m.group("latex"), text))


class OpenAIResponsesProvider:
    """No retries, hosted tools, environment-file loading, or model substitution."""

    API_URL = "https://api.openai.com/v1/responses"
    KEY_ENV = "OPENAI_API_KEY"
    PROVENANCE = "openai_responses"
    # Name in error messages, so a failure under another compatible API is not reported as OpenAI's.
    LABEL = "OpenAI"
    MAX_RESPONSE_BYTES = 4 * 1024 * 1024
    is_live: bool = True
    MAX_TIMEOUT = 180

    def __init__(self, api_key: str | None = None, *, timeout: float = 120, opener=None):
        # Explicit keys permit isolated HTTP mocks; production reads the backend
        # environment only. Nothing inspects a project .env file.
        key = api_key if api_key is not None else os.environ.get(self.KEY_ENV)
        if not isinstance(key, str) or not key.strip():
            raise ProviderError("auth", f"{self.KEY_ENV} is required in the backend environment")
        # Block-structured narration of long solutions can exceed 60 s (live run 2026-10-15: 66.9 s).
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= self.MAX_TIMEOUT:
            raise ValueError(f"Provider timeout must be greater than zero and at most {self.MAX_TIMEOUT} seconds")
        self._api_key = key
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen
        self._prepared: dict[str, tuple[dict, int | None]] = {}
        self._available_models: set[str] = set()
        self._lock = threading.RLock()

    def _served_model(self, spec: CallSpec) -> str:
        return spec.route.model

    def _effort(self, spec: CallSpec) -> str:
        return spec.route.reasoning_effort

    def _validate_route(self, spec: CallSpec):
        route = spec.route
        if spec.stage not in ("extract", "explore", "crosscheck", "narrate", "revise", "transcribe", "locate", "classify", "illustrate") or route.stage != spec.stage:
            raise ProviderError("unsupported", "Unsupported provider stage")
        if route.provider != "openai" or route.model not in PRICES or route.price_version != PRICE_VERSION:
            raise ProviderError("unsupported", "Unsupported provider route")
        allowed_efforts = {"low", "medium", "high", "xhigh", "max"}
        if route.model == "gpt-6-luna":
            allowed_efforts.add("none")
        if route.reasoning_effort not in allowed_efforts:
            raise ProviderError("unsupported", "Unsupported model reasoning effort")
        if any(isinstance(n, bool) or not isinstance(n, int) or n <= 0 for n in (route.max_input_tokens, route.max_output_tokens)) or route.max_input_tokens > 272000:
            raise ProviderError("unsupported", "Unsupported provider token limits")
        if not isinstance(spec.response_schema, dict) or spec.response_schema.get("type") != "object":
            raise ProviderError("unsupported", "Structured output requires an object schema")

    @staticmethod
    def _selected_image(source: dict) -> tuple[bytes, str] | None:
        image_path = source.get("image_path")
        if image_path is None:
            if source.get("image_hash") is not None:
                raise ProviderError("unsupported", "Image hash requires a selected image")
            return None
        if not isinstance(image_path, str) or not image_path:
            raise ProviderError("unsupported", "Selected image path is invalid")
        selected = Path(image_path)
        mime, _ = mimetypes.guess_type(selected.name)
        if mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            raise ProviderError("unsupported", "Selected image type is unsupported")
        try:
            image_bytes = selected.read_bytes()
        except OSError:
            raise ProviderError("unsupported", "Selected image is unavailable") from None
        if not image_bytes or len(image_bytes) > 20 * 1024 * 1024:
            raise ProviderError("unsupported", "Selected image size is unsupported")
        if "image_hash" in source and source["image_hash"] != hashlib.sha256(image_bytes).hexdigest():
            raise ProviderError("unsupported", "Selected image does not match its content hash")
        return image_bytes, mime

    def _payload(self, spec: CallSpec, selected_image: tuple[bytes, str] | None) -> dict:
        self._validate_route(spec)
        source = copy.deepcopy(spec.payload)
        if not isinstance(source, dict) or set(source) - {"input", "messages", "instructions", "image_path", "image_hash"}:
            raise ProviderError("unsupported", "Unsupported provider payload fields")
        if ("input" in source) == ("messages" in source):
            raise ProviderError("unsupported", "Provider payload requires exactly one input or messages field")
        inputs = source.get("input", source.get("messages"))
        if not isinstance(inputs, (str, list)) or not inputs:
            raise ProviderError("unsupported", "Provider input must be text or messages")
        if isinstance(inputs, list) and any(not isinstance(m, dict) for m in inputs):
            raise ProviderError("unsupported", "Provider messages must be objects")
        if "instructions" in source and not isinstance(source["instructions"], str):
            raise ProviderError("unsupported", "Provider instructions must be text")
        if selected_image is not None:
            image_bytes, mime = selected_image
            image = {"type": "input_image", "image_url": f"data:{mime};base64,{base64.b64encode(image_bytes).decode('ascii')}"}
            if isinstance(inputs, str):
                inputs = [{"role": "user", "content": [{"type": "input_text", "text": inputs}, image]}]
            else:
                inputs.append({"role": "user", "content": [image]})
        payload = {"model": self._served_model(spec), "input": inputs,
                   "reasoning": {"effort": self._effort(spec)},
                   "max_output_tokens": spec.route.max_output_tokens,
                   "text": {"format": {"type": "json_schema", "name": f"{spec.stage}_response",
                                       "strict": True, "schema": copy.deepcopy(spec.response_schema)}},
                   "store": False, "service_tier": "default", "truncation": "disabled"}
        if "instructions" in source:
            payload["instructions"] = source["instructions"]
        return payload

    def _prepare(self, spec: CallSpec) -> tuple[dict, int | None]:
        # Check the explicitly selected file even when its semantic input hash
        # has a cached count from a different local artifact path.
        selected_image = self._selected_image(spec.payload)
        with self._lock:
            key = spec.input_hash
            if key not in self._prepared:
                self._prepared[key] = (self._payload(spec, selected_image), None)
            return self._prepared[key]

    def _http_error(self, status: int, body: bytes) -> ProviderError:
        # Only fixed classifications leave this function. Upstream messages can
        # echo authorization, student input, or document content.
        upstream_code = ""
        try:
            error = json.loads(body).get("error", {})
            if isinstance(error, dict):
                upstream_code = str(error.get("code") or error.get("type") or "")
        except (ValueError, AttributeError, TypeError):
            pass
        if status == 401:
            code = "auth"
        elif status == 403:
            code = "access"
        elif status == 404 or upstream_code == "model_not_found":
            code = "not_found"
        elif status == 402 or upstream_code in {"insufficient_balance", "insufficient_quota",
                                                "billing_hard_limit_reached"}:
            # An empty balance or a billing limit: no retry helps until the operator pays. OpenGateway answered 402
            # insufficient_balance, recorded as "network" and shown to teachers as try-again (2026-11-22).
            code = "billing"
        elif status == 429:
            code = "quota"
        elif status in {408, 504}:
            code = "timeout"
        elif status in {400, 422}:
            code = "unsupported"
        else:
            code = "network"
        # A fixed label for a schema the provider cannot compile, never the upstream text (every illustrate call was
        # refused this way, 2026-11-09, and the stage record said only "unsupported").
        detail = "; schema_too_large" if status == 400 and b"grammar is too large" in body else ""
        # A 4xx other than a timeout is answered before any generation: nothing ran, nothing was charged.
        refused = 400 <= status < 500 and status != 408
        return ProviderError(code, f"{self.LABEL} request failed ({code}; HTTP {status}{detail})", refused=refused)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    def _post(self, url: str, payload: dict, timeout: float | None = None) -> dict:
        # Keys go out in the order the payload defines them, not sorted: structured output is generated in the
        # schema's property order, and a sorted schema asked for final_answer before steps and checks before the
        # step's math (an empty final_answer in 7 explore rejections, 2026-10-22). Hashes still use canonical_json.
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        busy_waits, unsent_waits = iter(self.BUSY_WAITS), iter(self.UNSENT_WAITS)
        while True:
            try:
                return self._post_once(url, body, timeout)
            except _Busy as busy:
                wait = next(busy_waits, None)
                if wait is None:
                    code = "quota" if busy.status == 429 else "network"
                    raise ProviderError(code, f"{self.LABEL} request failed ({code}; HTTP {busy.status})",
                                        refused=True) from None
                time.sleep(min(busy.retry_after or wait, self.BUSY_WAIT_CAP))
            except _Unreached:
                wait = next(unsent_waits, None)
                if wait is None:
                    raise ProviderError("network", f"{self.LABEL} request failed (network); it was never sent",
                                        refused=True) from None
                time.sleep(wait)

    # A request refused for the account's rate limit or provider overload never ran (no output, no charge), so it is
    # asked again after a pause (the server's retry-after when given) instead of failing the stage. Many problems
    # made at once reach the per-minute limits; a spent quota or billing limit is not retried.
    BUSY_WAITS: tuple[float, ...] = (2.0, 5.0, 10.0, 20.0)
    BUSY_WAIT_CAP = 30.0
    # A request that never left the machine is asked again too, for about two minutes: a network drop of about three
    # minutes failed 14 of 38 problems at once, 9 of them before any call went out (2026-10-25).
    UNSENT_WAITS: tuple[float, ...] = (2.0, 5.0, 15.0, 30.0, 60.0)
    BUSY_TYPES = frozenset({"rate_limit_error", "overloaded_error", "rate_limit_exceeded"})

    def _post_once(self, url: str, body: str, timeout: float | None = None) -> dict:
        request = urllib.request.Request(url, data=body.encode("utf-8"), headers=self._headers(), method="POST")
        try:
            with self._opener(request, timeout=self.timeout if timeout is None else timeout) as response:
                body = response.read(self.MAX_RESPONSE_BYTES + 1)
            if len(body) > self.MAX_RESPONSE_BYTES:
                raise ProviderError("incomplete", f"{self.LABEL} response exceeded the supported size")
            decoded = json.loads(body)
            if not isinstance(decoded, dict):
                raise ProviderError("incomplete", f"{self.LABEL} returned an invalid response object")
            return decoded
        except urllib.error.HTTPError as exc:
            raw = exc.read(65536)
            kind = _error_type(raw)
            if exc.code == 529 or (exc.code == 429 and kind in self.BUSY_TYPES):
                raise _Busy(exc.code, _retry_after(exc.headers)) from None
            raise self._http_error(exc.code, raw) from None
        except TimeoutError:
            raise ProviderError("timeout", f"{self.LABEL} request timed out; completion and usage are unknown") from None
        except urllib.error.URLError as exc:
            if _unsent(exc.reason):
                raise _Unreached() from None
            code = "timeout" if isinstance(exc.reason, (socket.timeout, TimeoutError)) else "network"
            raise ProviderError(code, f"{self.LABEL} request failed ({code}); completion and usage are unknown") from None
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ProviderError("incomplete", f"{self.LABEL} returned an unreadable response; usage is unknown") from None
        except http.client.HTTPException:  # the answer was cut off mid-body (IncompleteRead), so it may be charged
            raise ProviderError("network", f"{self.LABEL} request failed (network); completion and usage are unknown") from None
        except OSError:
            raise ProviderError("network", f"{self.LABEL} request failed (network); completion and usage are unknown") from None

    def count_input_tokens(self, spec: CallSpec) -> int:
        payload, cached_count = self._prepare(spec)
        if cached_count is not None:
            return cached_count
        # The count endpoint accepts the same input/reasoning/schema controls,
        # but not generation-only storage, tier, or output-limit parameters.
        count_payload = {k: v for k, v in payload.items() if k not in {"max_output_tokens", "store", "service_tier"}}
        response = self._post(self.API_URL + "/input_tokens", count_payload)
        count = response.get("input_tokens")
        if response.get("object") != "response.input_tokens" or isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ProviderError("incomplete", f"{self.LABEL} returned an invalid input token count")
        if count > spec.route.max_input_tokens:
            raise ProviderError("input_limit", "Input token limit exceeded")
        with self._lock:
            self._prepared[spec.input_hash] = (payload, count)
            self._available_models.add(spec.route.model)
        return count

    def invoke(self, spec: CallSpec) -> ProviderResult:
        started = time.monotonic()
        try:
            # A successful count is the lazy, account-specific capability probe.
            # A missing or inaccessible model fails before inference dispatch.
            self.count_input_tokens(spec)
            payload, _ = self._prepare(spec)
            response = self._post(self.API_URL, payload, spec.timeout)
        except ProviderError as exc:
            return ProviderResult(None, status="failed", error_code=exc.code, error_message=exc.message,
                                  model=self._served_model(spec), latency_ms=(time.monotonic() - started) * 1000,
                                  provenance=self.PROVENANCE, refused=exc.refused)
        result = ProviderResult(None, status=response.get("status", "incomplete"),
                                usage=copy.deepcopy(response.get("usage")) if isinstance(response.get("usage"), dict) else None,
                                response_id=response.get("id"), model=response.get("model"),
                                latency_ms=(time.monotonic() - started) * 1000, provenance=self.PROVENANCE)
        model = result.model
        served = self._served_model(spec)
        if not isinstance(model, str) or not (model == served or model.startswith(served + "-")):
            result.status, result.error_code, result.error_message = "failed", "access", "Response model did not match the requested route"
            return result
        output = response.get("output", [])
        if not isinstance(output, list):
            output = []
        contents = []
        for item in output:
            if isinstance(item, dict) and item.get("type") == "message" and isinstance(item.get("content"), list):
                contents.extend(c for c in item["content"] if isinstance(c, dict))
        if any(c.get("type") == "refusal" for c in contents):
            result.status, result.error_code, result.error_message = "refusal", "refusal", f"{self.LABEL} refused the request"
            return result
        if result.status != "completed":
            result.error_code, result.error_message = "incomplete", f"{self.LABEL} response did not complete"
            return result
        texts = [c.get("text") for c in contents if c.get("type") == "output_text"]
        if len(texts) != 1 or not isinstance(texts[0], str):
            result.status, result.error_code, result.error_message = "failed", "incomplete", f"{self.LABEL} returned no single structured output"
            return result
        try:
            wire = _loads_lenient(texts[0])
            if not isinstance(wire, dict):
                raise ValueError("Object required")  # noqa: TRY004 - caught below in except (ValueError, TypeError, AttributeError)
            result.output = decode_wire(spec.stage, wire)
        except (ValueError, TypeError, AttributeError) as exc:
            result.status, result.error_code, result.error_message = "failed", "invalid_output", f"{self.LABEL} structured output could not be decoded"
            result.raw_text = f"{type(exc).__name__}: {str(exc)[:500]}\n{texts[0][:RAW_TEXT_LIMIT]}"
        return result
