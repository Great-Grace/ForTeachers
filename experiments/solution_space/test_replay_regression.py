"""Deterministic regression suite replaying recorded live runs through the pipeline."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "experiments/live_eval") not in sys.path:
    sys.path.insert(0, str(ROOT / "experiments/live_eval"))

from contracts import GenerationRequest
from grade import verdict, want_text
from pipeline import HarnessPipeline
from stage_replay import StageReplayProvider

PUBLIC_FIXTURE = ROOT / "experiments/live_eval/fixtures/replay_public.jsonl"


def load_fixtures() -> tuple[list[dict], list[str]]:
    fixtures: list[dict] = []
    sources: list[str] = []

    if PUBLIC_FIXTURE.is_file():
        for line in PUBLIC_FIXTURE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                fixtures.append(json.loads(line))
        sources.append(str(PUBLIC_FIXTURE))

    private_env = os.environ.get("FORTEACHERS_PRIVATE_REPLAY")
    if private_env:
        p = Path(private_env)
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    fixtures.append(json.loads(line))
            sources.append(str(p))

    return fixtures, sources


class ReplayRegressionTests(unittest.TestCase):
    def test_replay_regression(self):
        fixtures, _sources = load_fixtures()
        if not fixtures:
            self.skipTest(
                f"Replay fixtures not found at {PUBLIC_FIXTURE} (and no valid FORTEACHERS_PRIVATE_REPLAY); "
                "skipping replay regression suite."
            )

        for fixture in fixtures:
            case_id = fixture["id"]
            frame = fixture.get("frame", "standard")
            audience = fixture.get("audience", "auto")
            sub_id = f"{case_id}:{frame}:{audience}"

            with self.subTest(case_id=case_id, frame=frame, audience=audience):
                if fixture.get("superseded"):  # recorded under a flow the harness no longer takes; re-record it
                    self.skipTest(f"[{sub_id}] {fixture['superseded']}")
                direction: dict[str, str] = {"frame": frame}
                if audience != "auto":
                    direction["audience"] = audience

                request = GenerationRequest(
                    teacher_id="test_teacher",
                    domain_id="kr-middle-high1-v1",
                    text=fixture["text"],
                    direction=direction,
                    teacher_policy={"version": 1, "teacher_id": "test_teacher", "rules": []},
                    mode="replay",
                    idempotency_key=f"replay-{case_id}-{frame}-{audience}",
                )

                provider = StageReplayProvider(fixture["outputs"])
                with tempfile.TemporaryDirectory() as tmp_dir:
                    tmp_root = Path(tmp_dir)
                    pipeline = HarnessPipeline(tmp_root / "inputs", provider, output_dir=tmp_root / "out")
                    try:
                        result = pipeline.generate(request)
                    finally:
                        if hasattr(pipeline.store, "close"):
                            pipeline.store.close()

                expect = fixture.get("expect")
                if expect:  # an intended refusal, such as a problem above the requested audience
                    self.assertEqual((result.state, result.failure_code), (expect["state"], expect["failure_code"]),
                                     f"[{sub_id}] expected {expect}, got {result.state}/{result.failure_code}")
                    continue
                self.assertEqual(
                    result.state,
                    "draft_ready",
                    f"[{sub_id}] Expected state 'draft_ready', got '{result.state}' "
                    f"(failure_code={result.failure_code}, reason={result.reason})",
                )
                self.assertIsNotNone(
                    result.selected_path,
                    f"[{sub_id}] Expected selected_path in generation result, got None",
                )

                raw_answer = result.selected_path.get("final_answer")
                v = verdict(fixture, raw_answer)
                self.assertIn(
                    v,
                    ("correct", "proof_done"),
                    f"[{sub_id}] Final answer graded as '{v}', raw_answer: {raw_answer!r}, "
                    f"expected oracle: {want_text(fixture)!r}",
                )


if __name__ == "__main__":
    unittest.main()
