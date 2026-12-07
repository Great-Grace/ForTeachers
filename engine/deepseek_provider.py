"""Development-only DeepSeek provider over its OpenAI-compatible Responses API.

DeepSeek serves the same request and response shapes as OpenAI's Responses API, so this reuses the OpenAI
adapter with another URL, key and model. It runs in request mode "dev" (no budget ledger), so it keeps its own
hard spending cap from reported usage. Development and model comparison only: problems leave for a server in
China, which the hosted product does not accept.

Model choice (2026-10-18): deepseek-flash (V4.1-Flash). DeepSeek's report puts it level with V4-Pro on
MathArena Apex (65.6 vs 65.3) at under a quarter of the price, and only Flash takes images.
"""

from __future__ import annotations

import threading
from decimal import Decimal

from contracts import CallSpec, ProviderResult
from providers import OpenAIResponsesProvider, ProviderError

MODEL = "deepseek-flash"
# USD per 1M tokens at peak hours (off-peak is half), deepseek-flash, checked 2026-10-18. The cap uses the peak.
PRICE = {"input": Decimal("0.30"), "cached": Decimal("0.006"), "output": Decimal("1.20")}
# Our routes say low/medium/high; DeepSeek thinks at low/high/max or not at all (none).
EFFORTS = {"none": "none", "low": "low", "medium": "high", "high": "high", "xhigh": "max", "max": "max"}


class DeepSeekProvider(OpenAIResponsesProvider):
    API_URL = "https://api.deepseek.com/responses"
    KEY_ENV = "DEEPSEEK_API_KEY"
    PROVENANCE = "deepseek_responses"
    LABEL = "DeepSeek"
    is_live = False
    is_dev = True
    # Explore at max effort ran past 180 s on 3 of 95 cases (2026-10-18); dev mode has no request deadline to keep.
    MAX_TIMEOUT = 360

    def __init__(self, model: str = MODEL, *, cap_usd: float = 2.5, **kwargs):
        super().__init__(**kwargs)
        self.model = model
        self.cap = Decimal(str(cap_usd))
        self.spent = Decimal(0)
        self._spend_lock = threading.Lock()

    def _served_model(self, spec: CallSpec) -> str:
        return self.model

    def _effort(self, spec: CallSpec) -> str:
        return EFFORTS.get(spec.route.reasoning_effort, "high")

    def _payload(self, spec: CallSpec, selected_image):
        payload = super()._payload(spec, selected_image)
        # Thinking tokens count against max_output_tokens here; the OpenAI-sized limits cut explore off mid-thought
        # (quad-H, 6000 tokens, 2026-10-18). Output is cheap, so the limit grows fourfold.
        payload["max_output_tokens"] = min(spec.route.max_output_tokens * 4, 32000)
        return payload

    def _validate_route(self, spec: CallSpec):
        if spec.stage not in ("extract", "explore", "crosscheck", "narrate", "revise", "transcribe", "locate", "classify", "illustrate") or spec.route.stage != spec.stage:
            raise ProviderError("unsupported", "Unsupported provider stage")
        if not isinstance(spec.response_schema, dict) or spec.response_schema.get("type") != "object":
            raise ProviderError("unsupported", "Structured output requires an object schema")

    def count_input_tokens(self, spec: CallSpec) -> int:
        """DeepSeek has no token-count endpoint; dev mode reserves nothing, so a rough figure is enough."""
        payload, _ = self._prepare(spec)
        return len(str(payload["input"])) // 3

    def cost(self, usage: dict | None) -> Decimal:
        if not usage:
            return Decimal(0)
        cached = int((usage.get("input_tokens_details") or {}).get("cached_tokens") or 0)
        fresh = max(int(usage.get("input_tokens") or 0) - cached, 0)
        output = int(usage.get("output_tokens") or 0)
        return (fresh * PRICE["input"] + cached * PRICE["cached"] + output * PRICE["output"]) / Decimal(1_000_000)

    def invoke(self, spec: CallSpec) -> ProviderResult:
        with self._spend_lock:
            if self.spent >= self.cap:
                return ProviderResult(None, status="failed", error_code="quota", model=self.model,
                                      error_message=f"DeepSeek dev cap ${self.cap} reached", provenance=self.PROVENANCE)
        result = super().invoke(spec)
        with self._spend_lock:
            self.spent += self.cost(result.usage)
        return result


class DeepSeekLiveProvider(DeepSeekProvider):
    """DeepSeek for a measured stage on a local QA server (FORTEACHERS_CLAUDE_ROUTES), under the budget ledger like the
    other live providers: no dev cap of its own. Public exam problems only; a public server refuses the override."""
    PROVENANCE = "deepseek_responses_live"
    is_live = True
    is_dev = False

    def __init__(self, model: str = MODEL, **kwargs):
        super().__init__(model, cap_usd=1_000_000, **kwargs)

    ROUTE_PROVIDER = "deepseek"

    def _validate_route(self, spec: CallSpec):
        super()._validate_route(spec)
        from ledger import PRICE_VERSIONS
        if spec.route.provider != self.ROUTE_PROVIDER or spec.route.price_version != PRICE_VERSIONS[self.ROUTE_PROVIDER]:
            raise ProviderError("unsupported", "Unsupported provider route")

    def _payload(self, spec: CallSpec, selected_image):
        payload = super()._payload(spec, selected_image)
        payload["max_output_tokens"] = spec.route.max_output_tokens  # the ledger reserved exactly this
        return payload

    def count_input_tokens(self, spec: CallSpec) -> int:
        """No token-count endpoint: the reservation takes the route's whole input cap (routing.DEEPSEEK_LIMITS)."""
        return spec.route.max_input_tokens


class OpenGatewayDeepSeekProvider(DeepSeekLiveProvider):
    """The same DeepSeek V4.1-Flash through OpenGateway (one key for many models,
    https://opengateway.ai/docs/get-started/quickstart), on its Chat Completions route: its Responses route answered
    in free prose with `text.format` json_schema set, while Chat Completions kept a strict `response_format` schema
    (probe 2026-11-21). The "eco" tier lists 90% off the official rates (catalog GET /v1/models, 2026-11-21); the
    ledger still prices the official list rate (ledger.PRICES), so a measurement compares like with like and the
    gateway's own bill is read from its console."""
    API_URL = "https://apis.opengateway.ai/v1/chat/completions"
    KEY_ENV = "OPENGATEWAY_API_KEY"
    PROVENANCE = "opengateway_chat_live"
    LABEL = "OpenGateway"

    def __init__(self, model: str = "deepseek/deepseek-v4.1-flash-eco", *, route_provider: str = "deepseek", **kwargs):
        super().__init__(model, **kwargs)
        self.ROUTE_PROVIDER = route_provider

    def _payload(self, spec: CallSpec, selected_image):
        responses = super()._payload(spec, selected_image)
        messages = []
        if responses.get("instructions"):
            messages.append({"role": "system", "content": responses["instructions"]})
        inputs = responses["input"]
        for message in ([{"role": "user", "content": inputs}] if isinstance(inputs, str) else inputs):
            role = "system" if message.get("role") == "developer" else message.get("role", "user")
            content = message.get("content")
            if isinstance(content, list):
                content = [{"type": "text", "text": part.get("text", "")} if part.get("type") in ("input_text", "text")
                           else {"type": "image_url", "image_url": {"url": part.get("image_url")}}
                           for part in content]
            messages.append({"role": role, "content": content})
        schema = responses["text"]["format"]
        return {"model": responses["model"], "messages": messages,
                "reasoning_effort": responses["reasoning"]["effort"], "max_tokens": responses["max_output_tokens"],
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": schema["name"], "strict": True, "schema": schema["schema"]}}}

    @staticmethod
    def _usage(usage) -> dict | None:
        """Chat usage in the Responses shape the ledger prices (prompt/completion tokens, cached reads)."""
        if not isinstance(usage, dict):
            return None
        inputs, outputs = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if not isinstance(inputs, int) or not isinstance(outputs, int):
            return None
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        return {"input_tokens": inputs, "output_tokens": outputs,
                "input_tokens_details": {"cached_tokens": min(int(cached), inputs)},
                "output_tokens_details": {"reasoning_tokens": min(int(reasoning), outputs)}}

    def invoke(self, spec: CallSpec) -> ProviderResult:
        import time

        from contracts import decode_wire
        from providers import RAW_TEXT_LIMIT, _loads_lenient
        started = time.monotonic()
        try:
            payload, _ = self._prepare(spec)
            response = self._post(self.API_URL, payload, spec.timeout)
        except ProviderError as exc:
            return ProviderResult(None, status="failed", error_code=exc.code, error_message=exc.message,
                                  model=self.model, latency_ms=(time.monotonic() - started) * 1000,
                                  provenance=self.PROVENANCE, refused=exc.refused)
        result = ProviderResult(None, status="completed", usage=self._usage(response.get("usage")),
                                response_id=response.get("id"), model=self.model,
                                latency_ms=(time.monotonic() - started) * 1000, provenance=self.PROVENANCE)
        choices = response.get("choices") if isinstance(response.get("choices"), list) else []
        choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        if choice.get("finish_reason") == "length":
            result.status, result.error_code, result.error_message = "incomplete", "output_limit", f"{self.LABEL} answer ran out of room"
            return result
        text = message.get("content")
        if message.get("refusal"):
            result.status, result.error_code, result.error_message = "refusal", "refusal", f"{self.LABEL} refused the request"
            return result
        if not isinstance(text, str) or not text.strip():
            result.status, result.error_code, result.error_message = "failed", "incomplete", f"{self.LABEL} returned no single structured output"
            return result
        try:
            wire = _loads_lenient(text)
            if not isinstance(wire, dict):
                raise ValueError("Object required")  # noqa: TRY004 - caught below
            result.output = decode_wire(spec.stage, wire)
        except (ValueError, TypeError, AttributeError) as exc:
            result.status, result.error_code, result.error_message = "failed", "invalid_output", f"{self.LABEL} structured output could not be decoded"
            result.raw_text = f"{type(exc).__name__}: {str(exc)[:500]}\n{text[:RAW_TEXT_LIMIT]}"
        return result
