"""The Anthropic Messages adapter against a fake HTTP opener: request shape, usage, pricing and failure classes."""
import json
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from anthropic_provider import AnthropicMessagesProvider
from contracts import FACTS_SCHEMA, NARRATE_SCHEMA, CallSpec, RouteSpec
from ledger import ANTHROPIC_PRICE_VERSION, BudgetLedger, price_usage
from routing import ModelRouter
from test_providers import MockHTTP

COUNT = {"input_tokens": 1200}


# A Sonnet narration call, fixed here so the adapter tests do not follow the route table (narration starts on Haiku
# since 2026-12-05; test_claude_routes_and_repair_escalation checks the table itself).
SONNET_NARRATE = RouteSpec("narrate", "claude-sonnet-5-5", "low", 12000, 8000, price_version=ANTHROPIC_PRICE_VERSION,
                           provider="anthropic")


def call_spec(stage="narrate", *, payload=None, request_key="request-1", repair=False):
    schema = FACTS_SCHEMA if stage == "extract" else NARRATE_SCHEMA
    default = {"input": [{"role": "developer", "content": [{"type": "input_text", "text": "Return the schema."}]},
                         {"role": "user", "content": [{"type": "input_text", "text": "Solve."}]}]}
    route = SONNET_NARRATE if stage == "narrate" and not repair else ModelRouter("claude").resolve(stage, repair=repair)
    return CallSpec(stage, route, payload if payload is not None else default, schema, request_key)


def usage():
    return {"input_tokens": 300, "output_tokens": 40, "cache_read_input_tokens": 800, "cache_creation_input_tokens": 100}


def message(output=None, *, model="claude-sonnet-5-5", stop="end_turn"):
    return {"id": "msg_mock", "type": "message", "model": model, "stop_reason": stop, "usage": usage(),
            "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                        {"type": "text", "text": json.dumps(output or {"steps": []})}]}


class AnthropicProviderTests(unittest.TestCase):
    def provider(self, *responses):
        http = MockHTTP(*responses)
        return AnthropicMessagesProvider("test-only-not-a-key", opener=http), http

    def test_request_shape_system_prefix_is_cached_and_schema_is_enforced(self):
        provider, http = self.provider(COUNT, message())
        result = provider.invoke(call_spec())
        self.assertEqual((result.status, result.output), ("completed", {"steps": []}))
        self.assertTrue(result.thought)
        count_request, request = (c[0] for c in http.calls)
        self.assertEqual(count_request.full_url, AnthropicMessagesProvider.COUNT_URL)
        self.assertEqual(request.full_url, AnthropicMessagesProvider.API_URL)
        self.assertEqual(request.get_header("X-api-key"), "test-only-not-a-key")
        self.assertEqual(request.get_header("Anthropic-version"), "2023-06-01")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertIsNone(request.get_header("Anthropic-workspace-id"))
        body = json.loads(request.data)
        self.assertEqual(body["model"], "claude-sonnet-5-5")
        self.assertEqual(body["max_tokens"], 8000)
        self.assertEqual(body["system"], [{"type": "text", "text": "Return the schema.", "cache_control": {"type": "ephemeral"}}])
        self.assertEqual(body["messages"], [{"role": "user", "content": [{"type": "text", "text": "Solve."}]}])
        self.assertEqual(body["output_config"], {"effort": "low", "format": {"type": "json_schema", "schema": NARRATE_SCHEMA}})
        self.assertNotIn("thinking", body)
        # The schema goes out in its defined order (steps before final_answer), not key-sorted
        self.assertLess(request.data.index(b'"source_step_id"'), request.data.index(b'"explanation"'))
        count_body = json.loads(count_request.data)
        self.assertEqual(set(count_body), {"model", "system", "messages", "output_config"})
        self.assertEqual(count_body["output_config"], body["output_config"])

    def test_shared_context_goes_first_in_cached_blocks_most_stable_first(self):
        from dataclasses import replace
        context = {"problem_text": "x+1=3", "open_contract": {"grammar": "g"}, "method_catalog": {"m": "방법"},
                   "standards": [{"code": "c"}]}
        payload = {"input": [{"role": "developer", "content": [{"type": "input_text", "text": "Return the schema."}]},
                             {"role": "user", "content": [{"type": "input_text", "text": json.dumps(context)}]}]}
        spec = replace(call_spec(payload=payload), shared=(("open_contract", "method_catalog"), ("standards", "audience_rules")))
        provider, http = self.provider(COUNT, message())
        provider.invoke(spec)
        content = json.loads(http.calls[1][0].data)["messages"][0]["content"]
        self.assertEqual([block.get("cache_control") for block in content], [{"type": "ephemeral"}] * 2 + [None])
        self.assertEqual(json.loads(content[0]["text"]), {"open_contract": {"grammar": "g"}, "method_catalog": {"m": "방법"}})
        self.assertEqual(json.loads(content[1]["text"]), {"standards": [{"code": "c"}]})
        self.assertEqual(content[2], {"type": "text", "text": '{"problem_text":"x+1=3"}'})
        # The hint is not part of the input: the same call without it has the same hash (replay data stays valid)
        self.assertEqual(spec.input_hash, call_spec(payload=payload).input_hash)

    def test_a_user_text_without_shared_keys_or_not_json_is_sent_as_it_is(self):
        from dataclasses import replace
        provider, http = self.provider(COUNT, message())
        provider.invoke(replace(call_spec(), shared=(("open_contract",),)))
        self.assertEqual(json.loads(http.calls[1][0].data)["messages"],
                         [{"role": "user", "content": [{"type": "text", "text": "Solve."}]}])

    def test_usage_folds_cache_reads_and_writes_into_the_ledger_shape_and_prices_exactly(self):
        provider, _ = self.provider(COUNT, message())
        result = provider.invoke(call_spec())
        self.assertEqual(result.usage, {"input_tokens": 1200, "output_tokens": 40,
                                        "input_tokens_details": {"cached_tokens": 800, "cache_write_tokens": 100}})
        priced = price_usage("claude-sonnet-5-5", result.usage)
        # 800 cached * $0.10 + 100 written * $2.50 + 300 fresh * $2.00 + 40 out * $10.00, in micro-USD
        self.assertEqual((priced["cost_micro_usd"], priced["pricing_exact"]), (80 + 250 + 600 + 400, True))
        ledger = BudgetLedger(":memory:", 10_000_000)
        key = ledger.reserve("run", call_spec(), 1200)
        self.assertEqual(ledger.settle(key, result.usage)["cost_micro_usd"], 1330)

    def test_refusal_max_tokens_and_model_substitution(self):
        provider, _ = self.provider(COUNT, message(stop="refusal"))
        result = provider.invoke(call_spec())
        self.assertEqual((result.status, result.error_code), ("refusal", "refusal"))
        self.assertIsNotNone(result.usage)  # billed anyway
        provider, _ = self.provider(COUNT, {**message(stop="refusal"), "stop_details": {"category": "reasoning_extraction"}})
        self.assertTrue(provider.invoke(call_spec()).error_message.endswith("(reasoning_extraction)"))
        provider, _ = self.provider(COUNT, message(stop="max_tokens"))
        result = provider.invoke(call_spec())
        self.assertEqual((result.status, result.error_code), ("incomplete", "output_limit"))
        provider, _ = self.provider(COUNT, message(model="claude-haiku-5-5"))
        self.assertEqual(provider.invoke(call_spec()).error_code, "access")
        provider, _ = self.provider(COUNT, message(model="claude-sonnet-5-5-20261001"))
        self.assertEqual(provider.invoke(call_spec()).status, "completed")

    def test_http_errors_are_classified_without_retries(self):
        import io
        import urllib.error
        for status, code in ((401, "auth"), (403, "access"), (404, "not_found"), (429, "quota"), (400, "unsupported")):
            error = urllib.error.HTTPError("u", status, "m", {}, io.BytesIO(json.dumps({"error": {"type": "x"}}).encode()))
            provider, http = self.provider(error)
            result = provider.invoke(call_spec())
            self.assertEqual((result.status, result.error_code), ("failed", code), status)
            self.assertTrue(result.refused, status)
            self.assertEqual(len(http.calls), 1)

    def test_a_schema_too_large_to_compile_is_named_without_the_upstream_text(self):
        import io
        import urllib.error
        body = {"type": "error", "error": {"type": "invalid_request_error",
                "message": "The compiled grammar is too large, which would cause performance issues."}}
        provider, _ = self.provider(urllib.error.HTTPError("u", 400, "m", {}, io.BytesIO(json.dumps(body).encode())))
        result = provider.invoke(call_spec())
        self.assertIn("schema_too_large", result.error_message)
        self.assertNotIn("performance", result.error_message)
        self.assertTrue(result.refused)

    def test_rate_limited_or_overloaded_requests_are_asked_again(self):
        import io
        import urllib.error

        def refused(status, kind):
            body = json.dumps({"type": "error", "error": {"type": kind, "message": "slow down"}}).encode()
            return urllib.error.HTTPError("u", status, "m", {"retry-after": "0"}, io.BytesIO(body))

        with mock.patch.object(AnthropicMessagesProvider, "BUSY_WAITS", (0.0, 0.0)):
            # Given: the rate limit and an overload refuse the request before it runs, then it goes through
            provider, http = self.provider(refused(429, "rate_limit_error"), refused(529, "overloaded_error"), COUNT, message())
            # When / Then
            self.assertEqual(provider.invoke(call_spec()).status, "completed")
            self.assertEqual(len(http.calls), 4)
            # Given: still refused after every pause
            provider, http = self.provider(*(refused(529, "overloaded_error") for _ in range(3)))
            self.assertEqual(provider.invoke(call_spec()).error_code, "network")
            self.assertEqual(len(http.calls), 3)

    def test_a_request_that_never_left_the_machine_is_asked_again_but_a_cut_off_answer_is_not(self):
        import errno
        import socket
        import urllib.error
        from http.client import IncompleteRead

        def unreachable():
            return urllib.error.URLError(OSError(errno.ENETUNREACH, "Network is unreachable"))

        with mock.patch.object(AnthropicMessagesProvider, "UNSENT_WAITS", (0.0, 0.0)):
            # Given: no route and no DNS answer before the network comes back
            provider, http = self.provider(unreachable(), urllib.error.URLError(socket.gaierror(8, "nodename")), COUNT, message())
            # When / Then
            self.assertEqual(provider.invoke(call_spec()).status, "completed")
            self.assertEqual(len(http.calls), 4)
            # Given: still down after every pause
            provider, http = self.provider(*(unreachable() for _ in range(3)))
            self.assertEqual(provider.invoke(call_spec()).error_code, "network")
            self.assertEqual(len(http.calls), 3)
            # Given: the answer is cut off mid-body (may already be charged)
            provider, http = self.provider(COUNT, IncompleteRead(b"", 10))
            self.assertEqual(provider.invoke(call_spec()).error_code, "network")
            self.assertEqual(len(http.calls), 2)

    def test_an_openai_route_or_a_bad_payload_is_refused_before_any_call(self):
        provider, http = self.provider()
        spec = replace(call_spec(), route=ModelRouter("standard").resolve("narrate"))
        self.assertEqual(provider.invoke(spec).error_code, "unsupported")
        spec = call_spec(payload={"input": [{"role": "assistant", "content": "no"}]})
        self.assertEqual(provider.invoke(spec).error_code, "unsupported")
        self.assertEqual(http.calls, [])

    def test_input_limit_stops_before_inference(self):
        provider, http = self.provider({"input_tokens": 13000})
        self.assertEqual(provider.invoke(call_spec()).error_code, "input_limit")
        self.assertEqual(len(http.calls), 1)

    def test_image_goes_in_as_a_base64_block(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "p.png")
            path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            spec = call_spec("extract", payload={"input": [{"role": "user", "content": [{"type": "input_text", "text": "Read."}]}],
                                                 "image_path": str(path)})
            provider, http = self.provider(COUNT, message({"problem_type": "open", "goal": "g", "facts": [], "unknowns": [],
                                                           "multiple_problems": False, "audience": "m1s1"}))
            provider.invoke(spec)
        body = json.loads(http.calls[1][0].data)
        blocks = body["messages"][0]["content"]
        self.assertEqual(blocks[1]["type"], "image")
        self.assertEqual(blocks[1]["source"]["media_type"], "image/png")
        self.assertEqual(body["model"], "claude-haiku-5-5")

    def test_claude_routes_and_repair_escalation(self):
        router = ModelRouter("claude")
        self.assertEqual((router.resolve("explore").model, router.resolve("explore", True).model),
                         ("claude-sonnet-5-5", "claude-sonnet-5-5"))
        self.assertEqual((router.resolve("extract").model, router.resolve("extract", True).model),
                         ("claude-haiku-5-5", "claude-sonnet-5-5"))
        self.assertEqual(router.resolve("narrate").reasoning_effort, "low")
        self.assertEqual((router.resolve("narrate").model, router.resolve("narrate", True).model),
                         ("claude-haiku-5-5", "claude-sonnet-5-5"))
        route = router.resolve("classify")
        self.assertEqual((route.provider, route.price_version), ("anthropic", ANTHROPIC_PRICE_VERSION))
        with self.assertRaises(ValueError):
            ModelRouter("gemini")

    def test_experiment_overrides_replace_a_claude_route_and_can_fix_its_effort(self):
        raw = '{"explore": {"first": ["claude-haiku-5-5", "high"], "fixed": true}}'
        with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": raw}):
            router = ModelRouter("claude")
            self.assertFalse(ModelRouter("standard").overrides)
        self.assertEqual((router.resolve("explore").model, router.resolve("explore", True).model),
                         ("claude-haiku-5-5", "claude-sonnet-5-5"))
        self.assertEqual((router.honors_effort("explore"), router.honors_effort("narrate")), (False, True))
        for bad in ('{"explore": {"first": ["gpt-6-luna", "high"]}}', '{"draw": {}}', '{"explore": {"first": ["claude-haiku-5-5", "huge"]}}'):
            with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": bad}), self.assertRaises(ValueError):
                ModelRouter("claude")

    def test_an_answer_without_a_thinking_block_is_marked_as_not_thought(self):
        plain = message()
        plain["content"] = [b for b in plain["content"] if b["type"] != "thinking"]
        provider, _ = self.provider(COUNT, plain)
        self.assertIs(provider.invoke(call_spec()).thought, False)

    def test_a_key_without_a_workspace_names_one_on_every_request(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_WORKSPACE_ID": "wrkspc_01TestOnly"}):
            http = MockHTTP(COUNT, message())
            AnthropicMessagesProvider("test-only-not-a-key", opener=http).invoke(call_spec())
        for request, *_ in http.calls:
            self.assertEqual(request.get_header("Anthropic-workspace-id"), "wrkspc_01TestOnly")
        from providers import ProviderError
        with self.assertRaises(ProviderError):  # a typo fails before any paid call
            AnthropicMessagesProvider("test-only-not-a-key", workspace_id="default", opener=MockHTTP())

    def test_missing_backend_key_never_reads_env_files(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            from providers import ProviderError
            with self.assertRaises(ProviderError):
                AnthropicMessagesProvider()


if __name__ == "__main__":
    unittest.main()
