"""A stage moved to DeepSeek for a measurement: its route, price, reservation and dispatch."""

import json
import os
import unittest
from unittest import mock

from contracts import CallSpec, ProviderResult
from deepseek_provider import DeepSeekLiveProvider, OpenGatewayDeepSeekProvider
from ledger import DEEPSEEK_PRICE_VERSION, BudgetLedger
from providers import ProviderError
from routed_provider import RoutedProvider
from routing import ModelRouter
from test_providers import NARRATE_SCHEMA

EXPLORE_ON_DEEPSEEK = '{"explore": {"first": ["deepseek-flash", "high"]}}'


def spec(route):
    return CallSpec(stage=route.stage, route=route, payload={"input": [{"role": "developer", "content": "Return the schema."}, {"role": "user", "content": "Solve."}]},
                    response_schema=NARRATE_SCHEMA, request_key="k", timeout=30)


class Stub:
    is_live = True

    def __init__(self, name):
        self.name, self.PROVENANCE, self.model, self.calls = name, name, name, []

    def count_input_tokens(self, call):
        return 7

    def invoke(self, call):
        self.calls.append(call.stage)
        return ProviderResult({"ok": True}, model=self.name)


class DeepSeekRouteTests(unittest.TestCase):
    def router(self):
        with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": EXPLORE_ON_DEEPSEEK}):
            return ModelRouter("claude")

    def test_only_the_first_explore_goes_to_deepseek_and_its_repair_stays_on_sonnet(self):
        router = self.router()
        first, repair = router.resolve("explore"), router.resolve("explore", repair=True)
        self.assertEqual((first.provider, first.model, first.price_version), ("deepseek", "deepseek-flash", DEEPSEEK_PRICE_VERSION))
        self.assertEqual((first.max_input_tokens, first.max_output_tokens), (64000, 32000))
        self.assertEqual((repair.provider, repair.model), ("anthropic", "claude-sonnet-5-5"))
        self.assertEqual(router.resolve("narrate").provider, "anthropic")
        self.assertTrue(router.uses("deepseek"))
        self.assertFalse(ModelRouter("claude").uses("deepseek"))

    def test_the_ledger_reserves_the_whole_cap_at_peak_rates_and_settles_reported_usage(self):
        route = self.router().resolve("explore")
        provider = DeepSeekLiveProvider(api_key="test-only-not-a-key")
        call = spec(route)
        self.assertEqual(provider.count_input_tokens(call), 64000)
        ledger = BudgetLedger(":memory:", 1_000_000, period="month")
        key = ledger.reserve("run", call, provider.count_input_tokens(call))
        # 64000 x $0.30/M + 32000 x $1.20/M
        self.assertEqual(ledger.reservation(key)["reserved_micro_usd"], 57_600)
        settled = ledger.settle(key, {"input_tokens": 15000, "output_tokens": 9000,
                                      "input_tokens_details": {"cached_tokens": 5000}})
        # 10000 x 0.30 + 5000 x 0.006 + 9000 x 1.20
        self.assertEqual(settled["cost_micro_usd"], 13_830)

    def test_the_live_provider_refuses_a_route_that_is_not_its_own(self):
        provider = DeepSeekLiveProvider(api_key="test-only-not-a-key")
        with self.assertRaises(ProviderError):
            provider._validate_route(spec(ModelRouter("claude").resolve("explore")))


class OpenGatewayTests(unittest.TestCase):
    def test_the_gateway_asks_chat_completions_for_the_strict_schema_and_reads_its_usage(self):
        from test_providers import MockHTTP
        answer = {"id": "c1", "model": "deepseek-v4.1-flash",
                  "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps({"steps": []})}}],
                  "usage": {"prompt_tokens": 900, "completion_tokens": 300, "total_tokens": 1200,
                            "prompt_tokens_details": {"cached_tokens": 100},
                            "completion_tokens_details": {"reasoning_tokens": 200}}}
        http = MockHTTP(answer)
        provider = OpenGatewayDeepSeekProvider(api_key="test-only-not-a-key", opener=http)
        with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": EXPLORE_ON_DEEPSEEK}):
            route = ModelRouter("claude").resolve("explore")
        result = provider.invoke(spec(route))
        request = http.calls[0][0]
        self.assertEqual(request.full_url, "https://apis.opengateway.ai/v1/chat/completions")
        body = json.loads(request.data)
        self.assertEqual((body["model"], body["max_tokens"], body["reasoning_effort"]),
                         ("deepseek/deepseek-v4.1-flash-eco", 32000, "high"))
        self.assertEqual(body["response_format"]["json_schema"]["strict"], True)
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        self.assertEqual(result.usage, {"input_tokens": 900, "output_tokens": 300,
                                        "input_tokens_details": {"cached_tokens": 100},
                                        "output_tokens_details": {"reasoning_tokens": 200}})

    def test_an_answer_cut_off_by_its_limit_is_an_output_limit(self):
        from test_providers import MockHTTP
        http = MockHTTP({"choices": [{"finish_reason": "length", "message": {"content": "{"}}],
                         "usage": {"prompt_tokens": 10, "completion_tokens": 32000}})
        provider = OpenGatewayDeepSeekProvider(api_key="test-only-not-a-key", opener=http)
        with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": EXPLORE_ON_DEEPSEEK}):
            result = provider.invoke(spec(ModelRouter("claude").resolve("explore")))
        self.assertEqual((result.status, result.error_code), ("incomplete", "output_limit"))


class GlmRouteTests(unittest.TestCase):
    def test_glm_flash_routes_to_its_own_provider_and_list_price(self):
        from ledger import GLM_PRICE_VERSION
        with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": '{"explore": {"first": ["glm-flash", "high"]}}'}):
            router = ModelRouter("claude")
        route = router.resolve("explore")
        self.assertEqual((route.provider, route.price_version), ("zai", GLM_PRICE_VERSION))
        self.assertTrue(router.uses("zai") and not router.uses("deepseek"))
        provider = OpenGatewayDeepSeekProvider("z-ai/glm-5.3-flash-ultrafast", route_provider="zai",
                                               api_key="test-only-not-a-key")
        provider._validate_route(spec(route))  # accepted
        with self.assertRaises(ProviderError):
            OpenGatewayDeepSeekProvider(api_key="test-only-not-a-key")._validate_route(spec(route))
        ledger = BudgetLedger(":memory:", 1_000_000, period="month")
        key = ledger.reserve("run", spec(route), 64000)
        # 64000 x $0.15/M + 32000 x $0.50/M
        self.assertEqual(ledger.reservation(key)["reserved_micro_usd"], 25_600)


class RoutedProviderTests(unittest.TestCase):
    def test_each_call_goes_to_the_provider_its_route_names(self):
        with mock.patch.dict(os.environ, {"FORTEACHERS_CLAUDE_ROUTES": EXPLORE_ON_DEEPSEEK}):
            router = ModelRouter("claude")
        anthropic, deepseek = Stub("anthropic"), Stub("deepseek")
        routed = RoutedProvider({"anthropic": anthropic, "deepseek": deepseek})
        for stage, repair in (("extract", False), ("explore", False), ("explore", True), ("narrate", False)):
            routed.invoke(spec(router.resolve(stage, repair=repair)))
        self.assertEqual((anthropic.calls, deepseek.calls), (["extract", "explore", "narrate"], ["explore"]))
        self.assertEqual(routed.PROVENANCE, "anthropic+deepseek")

    def test_a_dev_provider_cannot_be_routed(self):
        dev = Stub("dev")
        dev.is_live = False
        with self.assertRaises(ValueError):
            RoutedProvider({"anthropic": Stub("anthropic"), "deepseek": dev})


if __name__ == "__main__":
    unittest.main()
