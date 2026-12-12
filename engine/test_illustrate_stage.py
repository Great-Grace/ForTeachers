"""The illustrate stage (F8) draws only a scene that holds against its own coordinates; the explanation never waits on it."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import GenerationRequest, ProviderResult
from pipeline import HarnessPipeline

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def scene(length: str) -> dict:
    point = lambda name, x, y: {"name": name, "x": x, "y": y, "aux": False, "show_coordinates": False}
    return {"draw": True, "caption": "직각삼각형", "axes": False,
            "points": [point("C", "0", "0"), point("B", "3", "0"), point("A", "0", "4")],
            "segments": [{"from": "A", "to": "B", "aux": False, "length": length}],
            # shaded, so the drawing adds something to the problem's own figure (scene_told.adds_to_figure)
            "polygons": [{"vertices": ["A", "B", "C"], "shade": True}], "circles": [], "curves": [], "regions": [],
            "marks": [{"kind": "right_angle", "vertex": "C", "from": "A", "to": "B", "value": ""}], "on_curves": []}


NARRATION = {"title": "일차방정식의 풀이", "concept": "이 문제는 일차방정식을 푸는 문제이다.",
             "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                        "explanation": "상수항을 우변으로 이항한다. 양변에 2를 더하여 $x$의 값을 구한다."}],
             "mistakes": [], "check": "$x=2$를 원래 식에 대입하여 확인한다.", "teacher_points": ""}
# Rejected on every attempt: a false formula in a step's explanation
REJECTED_NARRATION = {**NARRATION, "steps": [{"source_step_id": "s1", "heading": "상수항을 이항한다.",
                                              "explanation": "상수항을 우변으로 이항한다. 이때 $2+2=5$이다."}]}


class ScriptedProvider:
    """A linear equation solved in one step, narrated, then the given illustrate outputs in order."""

    def __init__(self, *scenes, narrations=None):
        self.scenes = list(scenes)
        self.illustrate = []
        self.stages = []
        # The narrate outputs in order, the last one repeated; a valid explanation unless a test gives its own
        self.narrations = list(narrations or [NARRATION])

    def invoke(self, spec):
        payload = json.loads(spec.payload["input"][1]["content"][0]["text"])
        self.stages.append(spec.stage)
        if spec.stage == "extract":
            source = payload["source"]
            fact = lambda key, value, span: {"id": key, "key": key, "value": value, "origin": "explicit_text",
                                             "evidence": value, "source": {**source, "text_span": span}}
            return ProviderResult(output={"problem_type": "linear_equation", "goal": "Solve equation", "unknowns": [],
                                          "multiple_problems": False, "audience": "m1s1",
                                          "facts": [fact("expression", "x-2", [0, 3]), fact("relation", "=", [3, 4])]})
        if spec.stage == "explore":
            check = {"kind": "equation", "parameters": {}, "source_fact_ids": ["expression", "relation"]}
            return ProviderResult(output={"paths": [{"id": "p1", "name": "Equation", "moves": ["equation"],
                                                     "final_answer": "[2]", "steps": [{
                                                         "id": "s1", "move": "equation", "claim": "Isolate the variable",
                                                         "math": "x=2", "depends_on": [], "standard": "[9수02-04]",
                                                         "checks": [check]}]}]})
        if spec.stage == "narrate":
            return ProviderResult(output=json.loads(json.dumps(
                self.narrations.pop(0) if len(self.narrations) > 1 else self.narrations[0])))
        if spec.stage == "illustrate":
            self.illustrate.append(payload)
            return ProviderResult(output=self.scenes.pop(0))
        raise ValueError(f"Unknown stage: {spec.stage}")


# The problem states the length the scenes print: a length no text writes is not printed (scene_told)
TEXT = "x-2=0 (AB=5)"


def generate(provider, root: Path, pipeline=None, key="illustrate"):
    figure = root / "figure.png"
    figure.write_bytes(PNG)
    pipeline = pipeline or HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
    return pipeline.generate(GenerationRequest(
        teacher_id="t1", domain_id="kr-middle-high1-v1", text=TEXT, mode="replay", idempotency_key=key,
        direction={"frame": "standard", "figure_image": str(figure)},
        teacher_policy={"version": 1, "teacher_id": "t1", "rules": []}))


class IllustrateStageTests(unittest.TestCase):
    def test_a_scene_sent_back_for_a_wrong_length_is_drawn_once_it_holds(self):
        provider = ScriptedProvider(scene("6"), scene("5"))
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertEqual(result.illustration["segments"][0]["length"], "5")
        self.assertEqual(result.provenance["illustration"], "drawn")
        self.assertIn("printed length 6", json.dumps(provider.illustrate[1]["repair_feedback"]))

    def test_a_scene_that_never_holds_is_left_out_and_the_explanation_stands(self):
        provider = ScriptedProvider(scene("6"), scene("7"))
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertIsNone(result.illustration)
        self.assertEqual(result.provenance["illustration"], "provider_failure")

    def test_an_auxiliary_point_no_step_names_is_repaired_away(self):
        unnamed = scene("")
        unnamed["points"] = [*unnamed["points"],
                             {"name": "P", "x": "1", "y": "1", "aux": True, "show_coordinates": False}]
        provider = ScriptedProvider(unnamed, scene(""))
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertNotIn("P", [p["name"] for p in result.illustration["points"]])
        # The model's own untied decoration is dropped in code: no second figure call (2026-11-22)
        self.assertEqual(len(provider.illustrate), 1)
        self.assertTrue(any("dropped point P" in note for note in result.provenance["illustration_dropped"]))
        self.assertIn("Isolate the variable", provider.illustrate[0]["steps_text"][0])  # the steps reach the drawing

    def test_a_point_still_untied_after_repair_is_dropped_not_the_figure(self):
        unnamed = scene("")
        unnamed["points"] = [*unnamed["points"],
                             {"name": "P", "x": "1", "y": "1", "aux": True, "show_coordinates": False}]
        provider = ScriptedProvider(unnamed, unnamed)  # the repair repeats the untied point
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertIsNotNone(result.illustration)
        self.assertNotIn("P", [p["name"] for p in result.illustration["points"]])
        self.assertTrue(any("dropped point P" in note for note in result.provenance["illustration_dropped"]))

    def test_a_repair_that_declines_to_draw_keeps_the_first_figure_without_the_untied_point(self):
        unnamed = scene("")
        unnamed["points"] = [*unnamed["points"],
                             {"name": "P", "x": "1", "y": "1", "aux": True, "show_coordinates": False}]
        provider = ScriptedProvider(unnamed, {**scene(""), "draw": False})
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertIsNotNone(result.illustration)
        self.assertNotIn("P", [p["name"] for p in result.illustration["points"]])

    def test_a_scene_the_renderer_model_refuses_costs_the_drawing_not_the_explanation(self):
        # Given: the checks raise the renderer's own error (a scene with more curves than its model holds, 2026-11-15)
        provider = ScriptedProvider(scene(""), scene(""))
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("pipeline.check_scene", side_effect=ValueError("List should have at most 3 items")):
            result = generate(provider, Path(tmp))
        # Then: the verified explanation stands without a figure
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertIsNone(result.illustration)
        self.assertEqual(result.provenance["illustration"], "provider_failure")
        self.assertEqual(len(provider.illustrate), 2)  # it was sent back once, like any rejected drawing

    def test_no_drawing_is_paid_for_when_the_explanation_failed(self):
        # Given: every narration attempt is rejected, so the draft falls back to empty sentences (never released)
        provider = ScriptedProvider(scene("5"), narrations=[REJECTED_NARRATION])
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        # Then: the drawing stage was not called, and the run says why there is no drawing
        self.assertIs(result.provenance.get("narration_fallback"), True)
        self.assertNotIn("illustrate", provider.stages)
        self.assertIsNone(result.illustration)
        self.assertEqual(result.provenance["illustration"], "skipped_narration_fallback")

    def test_the_drawing_is_made_when_the_same_request_is_explained_on_a_later_run(self):
        # Given: a first run whose four narration attempts are rejected, then a valid narration for the second run
        provider = ScriptedProvider(scene("5"), narrations=[REJECTED_NARRATION] * 4 + [NARRATION])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            first = generate(provider, root, pipeline, key="job-1")
            self.assertEqual(first.provenance["illustration"], "skipped_narration_fallback")
            del provider.stages[:]
            # When: the same problem is asked for again (a new job, so a new key and a new copy of the figure)
            second = generate(provider, root, pipeline, key="job-2")
        # Then: the verified solution is reused, only the explanation and its drawing are asked for
        self.assertEqual(second.provenance.get("resumed_from"), first.generation_id)
        self.assertEqual(provider.stages, ["narrate", "illustrate"])
        self.assertFalse(second.provenance.get("narration_fallback", False))
        self.assertEqual(second.provenance["illustration"], "drawn")
        self.assertEqual(second.illustration["segments"][0]["length"], "5")

    def test_a_drawing_that_only_repeats_the_problems_figure_is_left_out(self):
        # Given: the problem came with its figure, and the scene adds nothing to it (2022 CSAT review)
        repeated = scene("5")
        repeated["polygons"][0]["shade"] = False
        provider = ScriptedProvider(repeated)
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        # Then: the explanation stands without a drawing, and the run says why
        self.assertEqual(result.state, "draft_ready", result.reason)
        self.assertIsNone(result.illustration)
        self.assertEqual(result.provenance["illustration"], "repeats_problem_figure")

    def test_no_drawing_when_one_would_not_help(self):
        provider = ScriptedProvider({**scene(""), "draw": False})
        with tempfile.TemporaryDirectory() as tmp:
            result = generate(provider, Path(tmp))
        self.assertIsNone(result.illustration)
        self.assertEqual(result.provenance["illustration"], "not_needed")


if __name__ == "__main__":
    unittest.main()
