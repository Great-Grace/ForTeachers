"""Tests for the server's environment configuration (a single-user local program, ADR-015)."""

import os
import unittest
from unittest.mock import patch

from server.config import Config


def from_env(**env: str) -> Config:
    with patch.dict(os.environ, env, clear=True):
        return Config.from_env()


class ConfigTests(unittest.TestCase):
    def test_defaults_are_a_local_agent_installation(self):
        config = from_env()
        self.assertEqual((config.provider, config.model_profile), ("agent", "claude"))
        self.assertEqual((config.host, config.port), ("127.0.0.1", 8000))
        self.assertIsNone(config.published_port)
        self.assertEqual(config.api_monthly_micro_usd, 20_000_000)
        self.assertEqual(config.agent_wait, 600.0)
        self.assertFalse(config.method_check)

    def test_dataclass_defaults_match_the_environment_defaults(self):
        config, env = Config(), from_env()
        for name in ("provider", "model_profile", "api_monthly_micro_usd", "agent_wait", "published_port",
                     "host", "port", "disk_min_mb", "job_retry", "text_problems"):
            self.assertEqual(getattr(config, name), getattr(env, name), name)

    def test_drafts_are_not_prepared_unless_turned_on(self):
        # Drafts made before the teacher asks would spend their subscription unasked
        self.assertFalse(from_env().prepare)
        self.assertFalse(from_env(FORTEACHERS_PREPARE="0").prepare)
        self.assertTrue(from_env(FORTEACHERS_PREPARE="1").prepare)

    def test_provider_chooses_its_default_profile(self):
        self.assertEqual(from_env(FORTEACHERS_PROVIDER="anthropic").model_profile, "claude")
        self.assertEqual(from_env(FORTEACHERS_PROVIDER="openai").model_profile, "standard")
        self.assertEqual(from_env(FORTEACHERS_PROVIDER="").provider, "agent")  # blank is unset

    def test_profiles_that_go_with_a_provider(self):
        for provider, profile in (("agent", "claude"), ("anthropic", "claude"),
                                  ("openai", "standard"), ("openai", "economy")):
            config = from_env(FORTEACHERS_PROVIDER=provider, FORTEACHERS_MODEL_PROFILE=profile)
            self.assertEqual((config.provider, config.model_profile), (provider, profile))

    def test_profiles_that_do_not_go_with_a_provider_are_refused(self):
        for provider, profile in (("openai", "claude"), ("agent", "standard"), ("agent", "economy"),
                                  ("anthropic", "standard"), ("anthropic", "economy")):
            with self.assertRaises(ValueError, msg=(provider, profile)) as cm:
                from_env(FORTEACHERS_PROVIDER=provider, FORTEACHERS_MODEL_PROFILE=profile)
            self.assertIn("FORTEACHERS_MODEL_PROFILE", str(cm.exception))

    def test_unknown_provider_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            from_env(FORTEACHERS_PROVIDER="gemini")
        self.assertEqual(str(cm.exception), "FORTEACHERS_PROVIDER must be agent, anthropic or openai")

    def test_unknown_profile_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            from_env(FORTEACHERS_MODEL_PROFILE="premium")
        self.assertEqual(str(cm.exception), "FORTEACHERS_MODEL_PROFILE must be standard, economy or claude")

    def test_published_port(self):
        self.assertEqual(from_env(FORTEACHERS_PUBLISHED_PORT="18000").published_port, 18000)
        self.assertIsNone(from_env(FORTEACHERS_PUBLISHED_PORT="  ").published_port)
        with self.assertRaises(ValueError):
            from_env(FORTEACHERS_PUBLISHED_PORT="eighty")

    def test_api_cap_and_agent_wait(self):
        config = from_env(FORTEACHERS_API_MONTHLY_MICRO_USD="5000000", FORTEACHERS_AGENT_WAIT="30")
        self.assertEqual((config.api_monthly_micro_usd, config.agent_wait), (5_000_000, 30.0))
        self.assertEqual(from_env(FORTEACHERS_AGENT_WAIT="0").agent_wait, 1.0)  # never less than a second

    def test_the_answer_route_waits_a_few_seconds_for_the_verdict_and_never_long(self):
        self.assertEqual(from_env().agent_verdict_wait, 3.0)
        self.assertEqual(from_env(FORTEACHERS_AGENT_VERDICT_WAIT="0").agent_verdict_wait, 0.0)
        self.assertEqual(from_env(FORTEACHERS_AGENT_VERDICT_WAIT="600").agent_verdict_wait, 10.0)

    def test_disk_minimum_is_1024_mb_unless_the_environment_says_otherwise(self):
        self.assertEqual(from_env().disk_min_mb, 1024)
        self.assertEqual(from_env(FORTEACHERS_DISK_MIN_MB="2048").disk_min_mb, 2048)


if __name__ == "__main__":
    unittest.main()
