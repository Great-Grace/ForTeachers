import copy
import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from contracts import FACTS_SCHEMA, NARRATE_SCHEMA, CallSpec, SourceRef
from providers import OpenAIResponsesProvider, ProviderError, ReplayProvider
from routing import ModelRouter


def call_spec(stage="narrate", *, payload=None, request_key="request-1"):
    schema = FACTS_SCHEMA if stage == "extract" else NARRATE_SCHEMA
    return CallSpec(stage, ModelRouter().resolve(stage),
                    payload if payload is not None else {"input": [{"role": "developer", "content": "Return the schema."}, {"role": "user", "content": "Solve."}]},
                    schema, request_key)


def usage():
    return {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 20, "cache_write_tokens": 30},
            "output_tokens": 40, "output_tokens_details": {"reasoning_tokens": 15}, "total_tokens": 140}


def completed_response(output=None, *, model="gpt-6-luna"):
    return {"id": "resp_mock", "status": "completed", "model": model, "usage": usage(),
            "output": [{"type": "reasoning", "summary": []}, {"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": json.dumps(output or {"steps": []})}]}]}


class FakeResponse:
    def __init__(self, data):
        self.body = data if isinstance(data, bytes) else json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]


class MockHTTP:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, request, timeout):
        self.calls.append((request, timeout))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return FakeResponse(response)


COUNT = {"object": "response.input_tokens", "input_tokens": 100}


class ProviderTests(unittest.TestCase):
    def test_fixed_routes_and_repair(self):
        router = ModelRouter()
        self.assertEqual(asdict(router.resolve("extract"))["model"], "gpt-6.1-sol")
        self.assertEqual(router.resolve("extract").reasoning_effort, "low")
        self.assertEqual(router.resolve("extract", True).reasoning_effort, "medium")
        self.assertEqual(router.resolve("explore", True).reasoning_effort, "high")
        self.assertEqual(router.resolve("narrate").model, "gpt-6-luna")
        self.assertEqual(router.resolve("narrate", True).model, "gpt-6.1-sol")
        self.assertEqual(router.resolve("narrate", True).max_output_tokens, 3000)
        economy_router = ModelRouter(profile="economy")
        self.assertEqual(economy_router.resolve("extract").model, "gpt-6-luna")
        self.assertEqual(economy_router.resolve("extract", True).model, "gpt-6.1-sol")
        with self.assertRaises(ValueError):
            router.resolve("select")

    def test_a_call_scoped_deadline_overrides_the_provider_default(self):
        # The revise stage carries its own 80 s deadline; every other stage keeps the provider's 120 s.
        http = MockHTTP(COUNT, completed_response({"steps": []}))
        provider = OpenAIResponsesProvider("mock-only-key", opener=http)
        result = provider.invoke(replace(call_spec(), timeout=80))
        self.assertEqual(result.status, "completed")
        self.assertEqual([timeout for _request, timeout in http.calls], [120, 80])

    def test_response_serialization_count_shared_input_and_usage(self):
        http = MockHTTP(COUNT, completed_response())
        provider = OpenAIResponsesProvider("mock-only-key", opener=http)
        spec = call_spec()
        self.assertEqual(provider.count_input_tokens(spec), 100)
        result = provider.invoke(spec)
        self.assertEqual(len(http.calls), 2)
        count_request, timeout = http.calls[0]
        create_request, _ = http.calls[1]
        self.assertEqual(timeout, 120)
        self.assertTrue(count_request.full_url.endswith("/responses/input_tokens"))
        self.assertTrue(create_request.full_url.endswith("/responses"))
        count_payload = json.loads(count_request.data)
        payload = json.loads(create_request.data)
        self.assertEqual(count_payload, {k: v for k, v in payload.items() if k not in {"max_output_tokens", "store", "service_tier"}})
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["text"]["format"], {"type": "json_schema", "name": "narrate_response", "strict": True, "schema": NARRATE_SCHEMA})
        self.assertFalse(payload["store"])
        self.assertEqual(payload["service_tier"], "default")
        self.assertEqual(payload["truncation"], "disabled")
        self.assertEqual(payload["max_output_tokens"], 3000)
        self.assertTrue({"temperature", "top_p", "tools", "messages", "response_format"}.isdisjoint(payload))
        self.assertEqual(result.usage, usage())
        self.assertEqual(result.response_id, "resp_mock")
        self.assertEqual(result.model, spec.route.model)
        self.assertEqual(result.provenance, "openai_responses")
        self.assertIsNotNone(result.latency_ms)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.output, {"steps": []})

    def test_wire_flexible_value_is_decoded_once(self):
        spec = call_spec("extract")
        wire = {"problem_type": "generic", "goal": "value", "facts": [
            {"id": "f1", "key": "label", "value": json.dumps("literal text"), "origin": "explicit_text", "evidence": "literal text", "source": asdict(SourceRef("document"))}],
            "unknowns": [], "multiple_problems": False}
        http = MockHTTP(COUNT, completed_response(wire, model=spec.route.model))
        result = OpenAIResponsesProvider("mock-only-key", opener=http).invoke(spec)
        self.assertEqual(result.output["facts"][0]["value"], "literal text")

    def test_selected_image_is_only_file_sent_and_hash_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            selected = Path(temp) / "selected.png"
            selected.write_bytes(b"selected image bytes")
            (Path(temp) / "private.png").write_bytes(b"do not include these bytes")
            payload = {"input": "Read selected image", "image_path": str(selected), "image_hash": hashlib.sha256(selected.read_bytes()).hexdigest()}
            spec = call_spec(payload=payload)
            http = MockHTTP(COUNT, completed_response())
            provider = OpenAIResponsesProvider("mock-only-key", opener=http)
            provider.count_input_tokens(spec)
            result = provider.invoke(spec)
            self.assertEqual(result.status, "completed")
            wire = json.loads(http.calls[1][0].data)
            self.assertEqual(len(wire["input"]), 1)
            self.assertEqual(wire["input"][0]["content"][1]["image_url"], "data:image/png;base64,c2VsZWN0ZWQgaW1hZ2UgYnl0ZXM=")
            self.assertNotIn("image_path", wire)
            self.assertNotIn("image_hash", wire)
            selected.write_bytes(b"changed after counting")
            refused = provider.invoke(spec)
            self.assertEqual(refused.error_code, "unsupported")
            self.assertEqual(len(http.calls), 2)

    def test_auth_access_quota_notfound_unsupported_errors_are_redacted_without_retries(self):
        for status, expected in [(401, "auth"), (403, "access"), (429, "quota"), (402, "billing"), (404, "not_found"), (400, "unsupported"), (504, "timeout"), (500, "network")]:
            with self.subTest(status=status):
                body = json.dumps({"error": {"message": "SECRET_KEY user document content", "code": "unrecognized"}}).encode()
                error = urllib.error.HTTPError("https://api.openai.com/v1/responses", status, "SECRET_KEY", {}, io.BytesIO(body))
                http = MockHTTP(error)
                result = OpenAIResponsesProvider("mock-only-key", opener=http).invoke(call_spec())
                self.assertEqual(result.error_code, expected)
                self.assertEqual(result.status, "failed")
                self.assertNotIn("SECRET", result.error_message)
                self.assertEqual(len(http.calls), 1)
                self.assertIsNone(result.usage)

    def test_failed_inference_and_network_error_have_unknown_usage(self):
        for exc, expected in [(TimeoutError("SECRET"), "timeout"), (urllib.error.URLError("SECRET"), "network")]:
            with self.subTest(expected=expected):
                http = MockHTTP(COUNT, exc)
                result = OpenAIResponsesProvider("mock-only-key", opener=http).invoke(call_spec())
                self.assertEqual(result.error_code, expected)
                self.assertIsNone(result.usage)
                self.assertNotIn("SECRET", result.error_message)
                self.assertEqual(len(http.calls), 2)

    def test_input_limit_stops_before_inference(self):
        http = MockHTTP({"object": "response.input_tokens", "input_tokens": 6001})
        result = OpenAIResponsesProvider("mock-only-key", opener=http).invoke(call_spec())
        self.assertEqual(result.error_code, "input_limit")
        self.assertEqual(len(http.calls), 1)

    def test_refusal_incomplete_and_invalid_json_preserve_billed_usage(self):
        refusal = completed_response()
        refusal["output"][1]["content"] = [{"type": "refusal", "refusal": "private refusal body"}]
        incomplete = completed_response()
        incomplete.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
        malformed = completed_response()
        malformed["output"][1]["content"][0]["text"] = "SECRET INVALID JSON"
        for response, code in [(refusal, "refusal"), (incomplete, "incomplete"), (malformed, "invalid_output")]:
            with self.subTest(code=code):
                http = MockHTTP(COUNT, response)
                result = OpenAIResponsesProvider("mock-only-key", opener=http).invoke(call_spec())
                self.assertEqual(result.error_code, code)
                self.assertEqual(result.usage, usage())
                self.assertIsNone(result.output)
                self.assertNotIn("private", result.error_message)
                self.assertNotIn("SECRET", result.error_message)
                # Only undecodable text is kept, for the local rejected-output file
                self.assertEqual("SECRET INVALID JSON" in (result.raw_text or ""), code == "invalid_output")

    def test_unescaped_latex_backslashes_are_read_as_latex(self):
        from providers import _loads_lenient
        # \sqrt is an invalid JSON escape; \frac is a valid form feed; \n before Korean stays a newline
        self.assertEqual(_loads_lenient(r'{"a": "$\sqrt(2)$, $\frac{1}{2}$\n줄"}'), {"a": "$\\sqrt(2)$, $\\frac{1}{2}$\n줄"})
        self.assertEqual(_loads_lenient(r'{"a": "$\frac{1}{2}$"}'), {"a": "$\\frac{1}{2}$"})
        # Correctly escaped text is untouched, including \\theta, \u00e9 and a tab
        self.assertEqual(_loads_lenient(r'{"a": "\\theta \u00e9\t"}'), {"a": "\\theta \u00e9\t"})
        with self.assertRaises(ValueError):
            _loads_lenient('{"a": ')

    def test_model_substitution_fails_closed(self):
        http = MockHTTP(COUNT, completed_response(model="gpt-6-astra"))
        result = OpenAIResponsesProvider("mock-only-key", opener=http).invoke(call_spec())
        self.assertEqual(result.error_code, "access")
        self.assertIsNone(result.output)
        self.assertEqual(result.model, "gpt-6-astra")

    def test_missing_backend_key_never_reads_env_files(self):
        with patch("providers.os.environ", {}), patch("pathlib.Path.open", side_effect=AssertionError("No secret files")):
            with self.assertRaises(ProviderError) as error:
                OpenAIResponsesProvider()
            self.assertEqual(error.exception.code, "auth")

    def test_replay_strict_identity_and_native_string_no_second_decode(self):
        spec = call_spec("extract")
        output = {"facts": [{"value": "not JSON; keep native string"}]}
        entry = {"stage": spec.stage, "route": asdict(spec.route), "input_hash": spec.input_hash,
                 "schema": spec.response_schema, "input_tokens": 100, "output": output,
                 "status": "completed", "usage": None, "provenance": "synthetic_fixture_seed"}
        replay = ReplayProvider([entry])
        result = replay.invoke(spec)
        self.assertEqual(result.output, output)
        self.assertEqual(result.provenance, "synthetic_fixture_seed")
        result.output["facts"][0]["value"] = "mutated"
        self.assertEqual(replay.invoke(spec).output, output)
        for field in ["stage", "route", "input_hash", "schema"]:
            broken = copy.deepcopy(entry)
            broken[field] = "wrong"
            with self.subTest(field=field), self.assertRaises(ProviderError) as error:
                ReplayProvider([broken]).invoke(spec)
            self.assertEqual(error.exception.code, "replay_mismatch")
        with self.assertRaises(ProviderError):
            replay.invoke(replace(spec, payload={"input": "different problem"}))
        with self.assertRaises(ProviderError):
            ReplayProvider([entry, entry]).invoke(spec)

    def test_replay_jsonl_file(self):
        spec = call_spec()
        entry = {"stage": spec.stage, "route": asdict(spec.route), "input_hash": spec.input_hash,
                 "schema": spec.response_schema, "input_tokens": 0, "output": {"steps": []}}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixtures.jsonl"
            path.write_text(json.dumps(entry) + "\n", encoding="utf-8")
            self.assertEqual(ReplayProvider(path).invoke(spec).output, {"steps": []})


if __name__ == "__main__":
    unittest.main()
