"""DeepSeek dev provider against mocked HTTP: no network, no spend."""
import json
import unittest
from decimal import Decimal

from deepseek_provider import DeepSeekProvider
from test_providers import MockHTTP, call_spec, completed_response


class DeepSeekProviderTests(unittest.TestCase):
    def test_request_targets_deepseek_with_mapped_model_effort_and_room_to_think(self):
        http = MockHTTP(completed_response({"steps": []}, model="deepseek-flash"))
        provider = DeepSeekProvider(api_key="mock-only-key", opener=http)
        spec = call_spec("narrate")
        result = provider.invoke(spec)
        self.assertEqual((result.status, result.output, result.provenance), ("completed", {"steps": []}, "deepseek_responses"))
        # One request only: there is no token-count endpoint to call first.
        self.assertEqual(len(http.calls), 1)
        request = http.calls[0][0]
        self.assertEqual(request.full_url, "https://api.deepseek.com/responses")
        body = json.loads(request.data)
        self.assertEqual(body["model"], "deepseek-flash")
        self.assertEqual(body["reasoning"]["effort"], "low")
        self.assertEqual(body["max_output_tokens"], spec.route.max_output_tokens * 4)
        self.assertEqual(body["text"]["format"]["type"], "json_schema")

    def test_medium_effort_maps_to_high(self):
        http = MockHTTP(completed_response({"steps": []}, model="deepseek-flash"))
        spec = call_spec("narrate")
        spec = spec.__class__(spec.stage, spec.route.__class__(**{**spec.route.__dict__, "reasoning_effort": "medium"}),
                              spec.payload, spec.response_schema, spec.request_key)
        DeepSeekProvider(api_key="mock-only-key", opener=http).invoke(spec)
        self.assertEqual(json.loads(http.calls[0][0].data)["reasoning"]["effort"], "high")

    def test_spend_is_tracked_at_peak_prices_and_the_cap_stops_calls(self):
        http = MockHTTP(completed_response({"steps": []}, model="deepseek-flash"),
                        completed_response({"steps": []}, model="deepseek-flash"))
        provider = DeepSeekProvider(api_key="mock-only-key", opener=http, cap_usd=0.00001)
        provider.invoke(call_spec("narrate"))
        # usage(): 100 input of which 20 cached, 40 output
        expected = (80 * Decimal("0.30") + 20 * Decimal("0.006") + 40 * Decimal("1.20")) / Decimal(1_000_000)
        self.assertEqual(provider.spent, expected)
        blocked = provider.invoke(call_spec("narrate", request_key="request-2"))
        self.assertEqual((blocked.status, blocked.error_code), ("failed", "quota"))
        self.assertEqual(len(http.calls), 1)

    def test_a_different_served_model_is_rejected(self):
        http = MockHTTP(completed_response({"steps": []}, model="other-model"))
        result = DeepSeekProvider(api_key="mock-only-key", opener=http).invoke(call_spec("narrate"))
        self.assertEqual((result.status, result.error_code), ("failed", "access"))

    def test_errors_name_deepseek_not_openai(self):
        response = completed_response({"steps": []}, model="deepseek-flash") | {"status": "incomplete"}
        result = DeepSeekProvider(api_key="mock-only-key", opener=MockHTTP(response)).invoke(call_spec("narrate"))
        self.assertEqual((result.error_code, result.error_message), ("incomplete", "DeepSeek response did not complete"))

    def test_it_is_a_dev_provider(self):
        provider = DeepSeekProvider(api_key="mock-only-key")
        self.assertEqual((provider.is_dev, provider.is_live), (True, False))

    def test_explore_gets_longer_than_the_openai_timeout_but_not_unbounded(self):
        self.assertEqual(DeepSeekProvider(api_key="mock-only-key", timeout=360).timeout, 360)
        with self.assertRaises(ValueError):
            DeepSeekProvider(api_key="mock-only-key", timeout=361)


if __name__ == "__main__":
    unittest.main()
