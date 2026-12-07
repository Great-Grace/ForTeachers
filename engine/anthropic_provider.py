"""Live provider over Anthropic's Messages API (ADR-009).

The same stage contracts as the OpenAI adapter: a developer text and a user text (plus an optional image) go in,
one JSON object matching the stage schema comes out. Differences the Messages API brings:

- the developer text is the `system` prefix, cached with one `cache_control` breakpoint (the stage instructions
  and schema are the same for every problem, so the second call on reads them at the cache rate);
- the schema is enforced server-side through `output_config.format` (structured outputs, no beta header);
- thinking is adaptive and on by default on Claude Sonnet 5.5, Haiku 5.5 and Opus 5.5; `output_config.effort`
  is the only depth control, and thinking tokens count against `max_tokens`, so the claude routes carry larger
  output limits than the OpenAI ones;
- usage reports cached and freshly written prefix tokens separately; they are folded into the ledger's shape
  (input_tokens = all input, details.cached_tokens / cache_write_tokens) so pricing is exact.

Raw HTTP like the OpenAI adapter: no SDK dependency, an injectable opener for tests, keys read from the backend
environment only. No retries, no hosted tools, no server-side fallback: a route's model is the model that is
billed, and a refusal is reported as one.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import time

from contracts import CallSpec, ProviderResult, canonical_json, decode_wire
from ledger import PRICE_VERSIONS, PRICES
from providers import (
    RAW_TEXT_LIMIT,
    OpenAIResponsesProvider,
    ProviderError,
    _loads_lenient,
)

MODELS = ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5")
# Our routes say none/low/medium/high/xhigh/max; the Messages API effort ladder has no "none" (thinking stays
# adaptive), so the lowest setting stands in for it.
EFFORTS = {"none": "low", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "max"}
STAGES = ("extract", "explore", "crosscheck", "narrate", "revise", "transcribe", "locate", "classify", "illustrate")


class AnthropicMessagesProvider(OpenAIResponsesProvider):
    API_URL = "https://api.anthropic.com/v1/messages"
    COUNT_URL = "https://api.anthropic.com/v1/messages/count_tokens"
    KEY_ENV = "ANTHROPIC_API_KEY"
    # A personal or service-account key not scoped to one workspace must name it on every request.
    WORKSPACE_ENV = "ANTHROPIC_WORKSPACE_ID"
    PROVENANCE = "anthropic_messages"
    LABEL = "Anthropic"
    API_VERSION = "2023-06-01"
    # Explore thinks; the OpenAI deadline of 180 s is too short for a hard problem at high effort.
    MAX_TIMEOUT = 300

    def __init__(self, api_key: str | None = None, *, workspace_id: str | None = None, **kwargs):
        super().__init__(api_key, **kwargs)
        workspace = (workspace_id if workspace_id is not None else os.environ.get(self.WORKSPACE_ENV, "")).strip()
        if workspace and not workspace.startswith("wrkspc_"):
            raise ProviderError("auth", f"{self.WORKSPACE_ENV} must be a workspace ID (wrkspc_...)")
        self._workspace_id = workspace or None

    def _headers(self) -> dict[str, str]:
        headers = {"x-api-key": self._api_key, "anthropic-version": self.API_VERSION, "Content-Type": "application/json"}
        if self._workspace_id:
            headers["anthropic-workspace-id"] = self._workspace_id
        return headers

    def _validate_route(self, spec: CallSpec):
        route = spec.route
        if spec.stage not in STAGES or route.stage != spec.stage:
            raise ProviderError("unsupported", "Unsupported provider stage")
        if (route.provider != "anthropic" or route.model not in MODELS or route.model not in PRICES
                or route.price_version != PRICE_VERSIONS["anthropic"]):
            raise ProviderError("unsupported", "Unsupported provider route")
        if route.reasoning_effort not in EFFORTS:
            raise ProviderError("unsupported", "Unsupported model reasoning effort")
        if any(isinstance(n, bool) or not isinstance(n, int) or n <= 0
               for n in (route.max_input_tokens, route.max_output_tokens)) or route.max_input_tokens > 272000:
            raise ProviderError("unsupported", "Unsupported provider token limits")
        if not isinstance(spec.response_schema, dict) or spec.response_schema.get("type") != "object":
            raise ProviderError("unsupported", "Structured output requires an object schema")

    @staticmethod
    def _texts(message: dict) -> list[str]:
        content = message.get("content")
        if isinstance(content, str):
            return [content]
        if not isinstance(content, list):
            raise ProviderError("unsupported", "Provider message content must be text or parts")
        texts = []
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "input_text" or not isinstance(part.get("text"), str):
                raise ProviderError("unsupported", "Provider message parts must be input_text")
            texts.append(part["text"])
        return texts

    @staticmethod
    def _shared_first(user: list[dict], shared: tuple[tuple[str, ...], ...]) -> list[dict]:
        """The user JSON as several blocks when the call names shared key groups: each group that many calls send
        unchanged (cached, one breakpoint each after the system prefix, most stable first) and then what this
        problem adds. The model reads the same keys and values; a text that is not one JSON object, or holds none
        of the keys, goes as it is. At most two groups are cached: the API allows four breakpoints."""
        if not shared or len(user) != 1:
            return user
        try:
            context = json.loads(user[0]["text"])
        except ValueError:
            return user
        if not isinstance(context, dict):
            return user
        blocks, taken = [], set()
        for group in shared[:2]:
            common = {key: context[key] for key in group if key in context and key not in taken}
            if common:
                taken.update(common)
                blocks.append({"type": "text", "text": canonical_json(common), "cache_control": {"type": "ephemeral"}})
        rest = {key: value for key, value in context.items() if key not in taken}
        if not blocks or not rest:
            return user
        return [*blocks, {"type": "text", "text": canonical_json(rest)}]

    def _payload(self, spec: CallSpec, selected_image: tuple[bytes, str] | None) -> dict:
        self._validate_route(spec)
        source = copy.deepcopy(spec.payload)
        if not isinstance(source, dict) or set(source) - {"input", "messages", "instructions", "image_path", "image_hash"}:
            raise ProviderError("unsupported", "Unsupported provider payload fields")
        if ("input" in source) == ("messages" in source):
            raise ProviderError("unsupported", "Provider payload requires exactly one input or messages field")
        inputs = source.get("input", source.get("messages"))
        if isinstance(inputs, str):
            inputs = [{"role": "user", "content": inputs}]
        if not isinstance(inputs, list) or not inputs or any(not isinstance(m, dict) for m in inputs):
            raise ProviderError("unsupported", "Provider input must be text or messages")
        if "instructions" in source and not isinstance(source["instructions"], str):
            raise ProviderError("unsupported", "Provider instructions must be text")
        system: list[str] = [source["instructions"]] if "instructions" in source else []
        user: list[dict] = []
        for message in inputs:
            role = message.get("role")
            if role in ("developer", "system"):
                system.extend(self._texts(message))
            elif role == "user":
                user.extend({"type": "text", "text": text} for text in self._texts(message))
            else:
                raise ProviderError("unsupported", "Provider messages must be developer, system or user")
        if not user:
            raise ProviderError("unsupported", "Provider input needs a user message")
        user = self._shared_first(user, getattr(spec, "shared", ()))
        if selected_image is not None:
            image_bytes, mime = selected_image
            user.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                     "data": base64.b64encode(image_bytes).decode("ascii")}})
        payload = {"model": self._served_model(spec),
                   # Thinking tokens count against max_tokens; the claude routes size max_output_tokens for it.
                   "max_tokens": spec.route.max_output_tokens,
                   "messages": [{"role": "user", "content": user}],
                   "output_config": {"effort": EFFORTS[spec.route.reasoning_effort],
                                     "format": {"type": "json_schema", "schema": copy.deepcopy(spec.response_schema)}}}
        if system:
            blocks = [{"type": "text", "text": text} for text in system if text]
            # One breakpoint on the last block of the stable prefix (the stage instructions and schema)
            blocks[-1]["cache_control"] = {"type": "ephemeral"}
            payload["system"] = blocks
        return payload

    def count_input_tokens(self, spec: CallSpec) -> int:
        payload, cached_count = self._prepare(spec)
        if cached_count is not None:
            return cached_count
        # The structured-output schema is billed as input too (about 1.1k tokens on extract); leaving it out
        # undercounts the reservation and the ledger then rejects the real usage.
        count_payload = {k: v for k, v in payload.items() if k in ("model", "system", "messages", "output_config")}
        response = self._post(self.COUNT_URL, count_payload)
        count = response.get("input_tokens")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ProviderError("incomplete", f"{self.LABEL} returned an invalid input token count")
        if count > spec.route.max_input_tokens:
            raise ProviderError("input_limit", "Input token limit exceeded")
        with self._lock:
            self._prepared[spec.input_hash] = (payload, count)
            self._available_models.add(spec.route.model)
        return count

    @staticmethod
    def _usage(raw) -> dict | None:
        """Ledger shape: input_tokens is every input token, with the cached and newly written prefix as details."""
        if not isinstance(raw, dict):
            return None
        counts = {}
        for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            value = raw.get(key, 0)
            if value is None:
                value = 0
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                return None
            counts[key] = value
        cached, written = counts["cache_read_input_tokens"], counts["cache_creation_input_tokens"]
        return {"input_tokens": counts["input_tokens"] + cached + written, "output_tokens": counts["output_tokens"],
                "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written}}

    def invoke(self, spec: CallSpec) -> ProviderResult:
        started = time.monotonic()
        try:
            self.count_input_tokens(spec)  # the lazy, account-specific capability probe, as with OpenAI
            payload, _ = self._prepare(spec)
            response = self._post(self.API_URL, payload, spec.timeout)
        except ProviderError as exc:
            return ProviderResult(None, status="failed", error_code=exc.code, error_message=exc.message,
                                  model=self._served_model(spec), latency_ms=(time.monotonic() - started) * 1000,
                                  provenance=self.PROVENANCE, refused=exc.refused)
        result = ProviderResult(None, status="completed", usage=self._usage(response.get("usage")),
                                response_id=response.get("id"), model=response.get("model"),
                                latency_ms=(time.monotonic() - started) * 1000, provenance=self.PROVENANCE)
        model, served = result.model, self._served_model(spec)
        if not isinstance(model, str) or not (model == served or model.startswith(served + "-")):
            result.status, result.error_code, result.error_message = "failed", "access", "Response model did not match the requested route"
            return result
        stop = response.get("stop_reason")
        if stop == "refusal":
            # The category tells a policy refusal from a prompt problem: asking for reasoning in the output text was
            # refused as reasoning_extraction on every crosscheck (2026-10-22)
            details = response.get("stop_details")
            category = details.get("category") if isinstance(details, dict) else None
            result.status, result.error_code = "refusal", "refusal"
            result.error_message = f"{self.LABEL} refused the request" + (f" ({category})" if isinstance(category, str) else "")
            return result
        if stop != "end_turn":
            result.status = "incomplete"
            result.error_code = "output_limit" if stop == "max_tokens" else "incomplete"
            result.error_message = (f"{self.LABEL} output hit max_tokens" if stop == "max_tokens"
                                    else f"{self.LABEL} response did not complete")
            return result
        content = response.get("content")
        result.thought = any(isinstance(block, dict) and block.get("type") == "thinking"
                             for block in (content if isinstance(content, list) else []))
        texts = [block.get("text") for block in (content if isinstance(content, list) else [])
                 if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)]
        if not texts:
            result.status, result.error_code, result.error_message = "failed", "incomplete", f"{self.LABEL} returned no structured output"
            return result
        text = "".join(texts)
        try:
            wire = _loads_lenient(text)
            if not isinstance(wire, dict):
                raise ValueError("Object required")  # noqa: TRY004 - caught below
            result.output = decode_wire(spec.stage, wire)
        except (ValueError, TypeError, AttributeError) as exc:
            result.status, result.error_code, result.error_message = "failed", "invalid_output", f"{self.LABEL} structured output could not be decoded"
            result.raw_text = f"{type(exc).__name__}: {str(exc)[:500]}\n{text[:RAW_TEXT_LIMIT]}"
        return result
