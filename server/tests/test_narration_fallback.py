"""Tests for server harness narration fallback handling."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from contracts import GenerationResult

from server.config import Config
from server.harness import GenerationInput, LiveHarness
from server.models import APIError, Problem, User


class ServerNarrationFallbackTests(unittest.TestCase):
    def test_narration_fallback_is_not_released(self):
        # Given: a stubbed pipeline result with narration_fallback
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = Config(data_path=Path(tmp_dir))
            harness = LiveHarness(config, provider=MagicMock())
            self.addCleanup(harness.close)

            user = User(id="teacher_test", email="teacher@example.com")
            problem = Problem(id="prob_test", number="1", text="2*x = 8")
            gen_input = GenerationInput(problem=problem, key="test_key", frame="standard")

            stubbed_result = GenerationResult(
                generation_id="run_fallback_1",
                state="draft_ready",
                teacher_id="teacher_test",
                policy_version=1,
                selected_path={
                    "id": "p1",
                    "name": "방정식 풀이",
                    "moves": ["isolate_term"],
                    "steps": [
                        {
                            "id": "s1",
                            "move": "isolate_term",
                            "claim": "상수항을 이항한다",
                            "math": "2*x = 8",
                            "depends_on": [],
                            "checks": [{"kind": "equation", "parameters": {}, "source_fact_ids": []}],
                        }
                    ],
                    "final_answer": "4",
                    "verified": True,
                },
                narration=[{"source_step_id": "s1", "heading": "", "explanation": ""}],
                document={
                    "title": "",
                    "frame": "standard",
                    "concept": "",
                    "mistakes": [],
                    "check": "",
                    "teacher_points": "",
                },
                checks=[{"target": "s1", "kind": "equation", "status": "pass", "evidence": "2*x = 8"}],
                provenance={
                    "narration_fallback": True,
                    "verification_level": "verified",
                    "step_density": {"s1": "full"},
                    "audience": "m1s1",
                },
                human_review_pending=["natural_language_logic", "real_teacher_fit", "narration_fallback"],
            )
            harness.pipeline.generate = MagicMock(return_value=stubbed_result)

            # When
            with self.assertRaises(APIError) as caught:
                harness.generate(user, gen_input)

            # Then: no draft is released and the reason names the missing sentences
            self.assertEqual(caught.exception.status, 422)
            self.assertEqual(caught.exception.code, "narration_failed")
            self.assertIn("해설 문장을 만들지 못해", caught.exception.message)
            self.assertIn("직접 쓰기", caught.exception.message)


if __name__ == "__main__":
    unittest.main()


class FallbackLabelTests(unittest.TestCase):
    def test_internal_english_never_becomes_a_label(self):
        from server.harness import _korean_or
        self.assertEqual(_korean_or("상수항을 이항한다", "1단계"), "상수항을 이항한다")
        self.assertEqual(_korean_or("$2x=8$로 정리한다", "1단계"), "$2x=8$로 정리한다")
        self.assertEqual(_korean_or("Expand log2 720 = 4 + 2 log2 3", "1단계"), "1단계")
        self.assertEqual(_korean_or("periodicity and split into squares", "풀이"), "풀이")
        self.assertEqual(_korean_or("t<=3이면 a*r^2/4=4보다 작다", "2단계"), "2단계")
        self.assertEqual(_korean_or("", "풀이"), "풀이")
