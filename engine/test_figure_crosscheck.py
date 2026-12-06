"""Tests for figure image crosschecking in open curriculum explore."""
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import (
    ExtractedFacts,
    Fact,
    GenerationRequest,
    GenerationResult,
    ProviderResult,
    SourceRef,
)
from pipeline import HarnessPipeline


class RecordingProvider:
    def __init__(self, crosscheck_ans="4"):
        self.specs = []
        self.crosscheck_ans = crosscheck_ans

    def invoke(self, spec):
        self.specs.append(spec)
        if spec.stage == "crosscheck":
            return ProviderResult(output={"final_answer": self.crosscheck_ans})
        if spec.stage == "explore":
            return ProviderResult(output={"paths": []})
        return ProviderResult(output={})


def make_facts():
    source = SourceRef(document_hash="doc1", page=1, crop=[0.0, 0.0, 1.0, 1.0], text_span=[0, 1], image_ref=None)
    fact = Fact(id="f1", key="k1", value="1", origin="explicit_text", evidence="e", source=source)
    return ExtractedFacts(problem_type="open", goal="find x", facts=[fact], unknowns=[], multiple_problems=False, audience="common1")


def run_open_explore(provider, tmp_root, direction=None, problem_text="x=1", escalate=False, keep=None):
    pipeline = HarnessPipeline(tmp_root / "inputs", provider, output_dir=tmp_root / "out")
    run_id = str(uuid.uuid4())
    teacher_id = "t1"
    runtime = {
        "calls": 0,
        "repair_used": False,
        "provider_results": [],
        "result": GenerationResult(run_id, "failed", teacher_id, 1),
    }
    if escalate:
        runtime["escalate"] = True
    if keep is not None:
        keep.append(pipeline)
    request = GenerationRequest(
        teacher_id=teacher_id,
        domain_id="kr-middle-high1-v1",
        text="x=1",
        mode="replay",
        direction=direction if direction is not None else {},
        teacher_policy={"version": 1, "teacher_id": teacher_id, "rules": []},
    )
    pipeline.store.begin_run(run_id, teacher_id, pipeline._profile(request)["version"], "h", f"k:{run_id}")
    facts = make_facts()
    explore_context = {
        "case_id": "c1",
        "problem_text": "x=1",
        "facts": {},
        "pedagogy": "",
        "domain_id": request.domain_id,
        "allowed_methods": [],
        "must_use": [],
        "must_not_use": [],
        "audience_id": "common1",
    }
    try:
        pipeline._open_explore(request, run_id, runtime, explore_context, facts, problem_text, audience="common1")
    except Exception:  # noqa: BLE001, S110 - the empty explore output is rejected; only the recorded specs matter
        pass
    return runtime


class ConcurrentCrosscheckTests(unittest.TestCase):
    def test_the_independent_solve_is_counted_when_explore_stops_before_grading(self):
        # Given: explore answers no paths, so it is rejected before it ever waits for the independent answer
        provider = RecordingProvider()
        # When
        with tempfile.TemporaryDirectory() as tmp:
            runtime = run_open_explore(provider, Path(tmp))
        # Then: the run's call count holds the independent solve too
        self.assertIn("crosscheck", {s.stage for s in provider.specs})
        self.assertEqual(runtime["calls"], len(provider.specs))

    def test_independent_solve_and_explore_are_asked_at_the_same_time(self):
        # Given: a provider that answers only once both calls are in flight together
        import threading

        together = threading.Barrier(2, timeout=5)

        class Paired(RecordingProvider):
            def invoke(self, spec):
                first = spec.stage in ("crosscheck", "explore") and spec.stage not in {s.stage for s in self.specs}
                if first:
                    together.wait()
                return super().invoke(spec)

        provider = Paired()
        # When
        with tempfile.TemporaryDirectory() as tmp:
            run_open_explore(provider, Path(tmp))
        # Then: both reached the provider (a serial order would break the barrier before explore is asked)
        self.assertEqual(sorted(s.stage for s in provider.specs)[:2], ["crosscheck", "explore"])
        self.assertFalse(together.broken)


class TruncatedCrosscheckTests(unittest.TestCase):
    def test_an_independent_solve_cut_off_at_the_output_limit_is_asked_again_on_the_repair_route(self):
        # Given: the first independent solve stops at max_tokens (Haiku high, 13th problem of the 2026-10-25 run)
        import time

        class Truncating(RecordingProvider):
            def invoke(self, spec):
                if spec.stage == "crosscheck" and not any(s.stage == "crosscheck" for s in self.specs):
                    self.specs.append(spec)
                    return ProviderResult(None, status="incomplete", error_code="output_limit")
                return super().invoke(spec)

        provider = Truncating()
        # When
        with tempfile.TemporaryDirectory() as tmp:
            run_open_explore(provider, Path(tmp))
            for _ in range(100):  # the independent solve runs beside explore
                if sum(s.stage == "crosscheck" for s in provider.specs) == 2:
                    break
                time.sleep(0.05)
        # Then: a second call, the stage's repair, is told why and how to answer. This fixture runs the standard
        # profile, whose repair route is the same model at a higher effort: a cut-off retry does not take the
        # higher effort (thinking harder is what filled the room; stage_execution._spec). The claude profile's
        # retry moves to another model, Sonnet xhigh (test_output_limit_retry).
        cross = [s for s in provider.specs if s.stage == "crosscheck"]
        self.assertEqual(len(cross), 2)
        self.assertEqual([s.request_key.rsplit(":", 1)[1] for s in cross], ["initial", "repair"])
        self.assertIn("previous output was rejected", cross[1].payload["input"][0]["content"][0]["text"])
        self.assertNotIn("previous output was rejected", cross[0].payload["input"][0]["content"][0]["text"])
        self.assertEqual((cross[1].route.model, cross[1].route.reasoning_effort),
                         (cross[0].route.model, cross[0].route.reasoning_effort))
        retry_context = json.loads(cross[1].payload["input"][1]["content"][0]["text"])
        self.assertIn("output_limit", retry_context["repair_feedback"]["error"])


class FigureCrosscheckTests(unittest.TestCase):
    def test_crosscheck_receives_image_when_figure_image_present_and_exists(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            img_file = tmp_root / "figure.png"
            img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)

            provider = RecordingProvider()
            run_open_explore(provider, tmp_root, direction={"figure_image": str(img_file)})

            cross_specs = [s for s in provider.specs if s.stage == "crosscheck"]
            self.assertEqual(len(cross_specs), 1)
            self.assertEqual(cross_specs[0].payload.get("image_path"), str(img_file))

            payload_context = json.loads(cross_specs[0].payload["input"][1]["content"][0]["text"])
            self.assertEqual(
                payload_context.get("figure"),
                "The attached image shows the figure of this problem; read conditions from it directly.",
            )

            explore_specs = [s for s in provider.specs if s.stage == "explore"]
            self.assertGreaterEqual(len(explore_specs), 1)
            for spec in explore_specs:
                self.assertIsNone(spec.payload.get("image_path"))

    def test_explore_sees_the_figure_only_when_the_choices_are_figures(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            img_file = tmp_root / "figure.png"
            img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
            provider = RecordingProvider()
            run_open_explore(provider, tmp_root, direction={"figure_image": str(img_file)},
                             problem_text="다음 중 알맞은 그릇의 모양은?\n\n[그림 선지]\n선지 ①, ②는 그림이다.")
            explore_specs = [s for s in provider.specs if s.stage == "explore"]
            self.assertGreaterEqual(len(explore_specs), 1)
            for spec in explore_specs:
                self.assertEqual(spec.payload.get("image_path"), str(img_file))

    def test_an_escalated_run_answers_independently_on_the_repair_route(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            provider, kept = RecordingProvider(), []
            run_open_explore(provider, Path(tmp_dir), escalate=True, keep=kept)
            stronger = kept[0].router.resolve("crosscheck", repair=True)
            cross = next(s for s in provider.specs if s.stage == "crosscheck")
            self.assertEqual(cross.route.model, stronger.model)
            self.assertTrue(cross.request_key.endswith(":initial"))  # still the stage's first try, not its repair

    def test_crosscheck_does_not_receive_image_when_key_absent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            provider = RecordingProvider()
            run_open_explore(provider, tmp_root, direction={})

            cross_specs = [s for s in provider.specs if s.stage == "crosscheck"]
            self.assertEqual(len(cross_specs), 1)
            self.assertIsNone(cross_specs[0].payload.get("image_path"))

            payload_context = json.loads(cross_specs[0].payload["input"][1]["content"][0]["text"])
            self.assertNotIn("figure", payload_context)

            explore_specs = [s for s in provider.specs if s.stage == "explore"]
            self.assertGreaterEqual(len(explore_specs), 1)
            for spec in explore_specs:
                self.assertIsNone(spec.payload.get("image_path"))

    def test_crosscheck_does_not_receive_image_when_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            missing_file = tmp_root / "missing.png"
            provider = RecordingProvider()
            run_open_explore(provider, tmp_root, direction={"figure_image": str(missing_file)})

            cross_specs = [s for s in provider.specs if s.stage == "crosscheck"]
            self.assertEqual(len(cross_specs), 1)
            self.assertIsNone(cross_specs[0].payload.get("image_path"))

            payload_context = json.loads(cross_specs[0].payload["input"][1]["content"][0]["text"])
            self.assertNotIn("figure", payload_context)

            explore_specs = [s for s in provider.specs if s.stage == "explore"]
            self.assertGreaterEqual(len(explore_specs), 1)
            for spec in explore_specs:
                self.assertIsNone(spec.payload.get("image_path"))


if __name__ == "__main__":
    unittest.main()
