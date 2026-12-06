"""One paid call to the Anthropic Messages API. Runs only with ANTHROPIC_API_KEY and FORTEACHERS_LIVE_TESTS=1 in the
environment (project rule: paid live tests need the user's go-ahead for each run)."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import CallSpec, object_schema
from routing import ModelRouter
from stage_contract_adapter import STRING


@unittest.skipUnless(os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("FORTEACHERS_LIVE_TESTS") == "1",
                     "live Anthropic call: set ANTHROPIC_API_KEY and FORTEACHERS_LIVE_TESTS=1")
class LiveAnthropicTests(unittest.TestCase):
    def test_one_narrate_shaped_call_returns_schema_json_and_cache_usage(self):
        from anthropic_provider import AnthropicMessagesProvider
        schema = object_schema({"answer": STRING})
        payload = {"input": [
            {"role": "developer", "content": [{"type": "input_text", "text": "Reply with the JSON object the schema asks for. "
                                                                           "The answer is the final value only, in the open grammar."}]},
            {"role": "user", "content": [{"type": "input_text", "text": "x + 1 = 3. What is x?"}]}]}
        spec = CallSpec("crosscheck", ModelRouter("claude").resolve("crosscheck"), payload, schema, "live-1")
        provider = AnthropicMessagesProvider(timeout=120)
        first = provider.invoke(spec)
        self.assertEqual(first.status, "completed", first.error_message)
        self.assertEqual(first.output, {"answer": "2"})
        self.assertEqual(set(first.usage["input_tokens_details"]), {"cached_tokens", "cache_write_tokens"})
        self.assertTrue(first.model.startswith("claude-sonnet-5-5"))


if __name__ == "__main__":
    unittest.main()
