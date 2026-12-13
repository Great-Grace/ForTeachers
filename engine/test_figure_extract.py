"""The reading (extract) sees the problem's figure, and no stage's input names the server's temporary file.

2022 수능 dogfood (2026-12-13): the extract request's input carried `direction.figure_image: "/data/tmp/....png"`,
a path only the server can open, and no image was attached; the independent answer already had the figure."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import GenerationRequest
from pipeline import EXTRACT_FIGURE, HarnessPipeline
from stage_replay import StageReplayProvider
from test_graph_choice_pipeline import TEXT, outputs


def calls(direction: dict) -> list:
    seen = []
    with tempfile.TemporaryDirectory() as tmp:
        provider = StageReplayProvider(outputs())
        invoke = provider.invoke
        provider.invoke = lambda call: (seen.append(call), invoke(call))[1]
        pipeline = HarnessPipeline(Path(tmp) / "inputs", provider, output_dir=Path(tmp) / "out")
        try:
            pipeline.generate(GenerationRequest(
                teacher_id="t", domain_id="kr-middle-high1-v1", text=TEXT, direction=direction, mode="replay",
                teacher_policy={"version": 1, "teacher_id": "t", "rules": []}, idempotency_key="figure"))
        finally:
            pipeline.store.close()
    return seen


def context(call) -> dict:
    return json.loads(call.payload["input"][1]["content"][0]["text"])


class FigureExtractTests(unittest.TestCase):
    def test_extract_gets_the_figure_as_its_image_and_no_input_names_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            figure = Path(folder) / "tmpabc123.png"
            figure.write_bytes(b"\x89PNG-figure")
            seen = calls({"figure_image": str(figure), "frame": "standard"})
            extract = next(call for call in seen if call.stage == "extract")
            # Then: the image rides with the call and the input says what it is
            self.assertEqual(extract.payload["image_path"], str(figure))
            self.assertEqual(context(extract)["figure"], EXTRACT_FIGURE)
            self.assertEqual(context(extract)["direction"], {"frame": "standard"})
            # And: no stage's instructions or input carries the path (the image itself is sent, never where it is)
            self.assertGreaterEqual({call.stage for call in seen}, {"extract", "crosscheck", "explore", "narrate"})
            for call in seen:
                for message in call.payload["input"]:
                    self.assertNotIn("tmpabc123", message["content"][0]["text"], call.stage)

    def test_the_same_figure_at_another_path_is_the_same_call(self):
        # The server writes the figure to a new temporary file for every run; the reading's input hash must not move.
        hashes = []
        for name in ("one.png", "two.png"):
            with tempfile.TemporaryDirectory() as folder:
                figure = Path(folder) / name
                figure.write_bytes(b"\x89PNG-figure")
                seen = calls({"figure_image": str(figure)})
                hashes.append(next(call for call in seen if call.stage == "extract").input_hash)
        self.assertEqual(hashes[0], hashes[1])

    def test_a_figure_file_that_is_gone_is_neither_attached_nor_named(self):
        seen = calls({"figure_image": "/nowhere/tmpgone.png"})
        extract = next(call for call in seen if call.stage == "extract")
        self.assertNotIn("image_path", extract.payload)
        self.assertNotIn("figure", context(extract))
        self.assertNotIn("tmpgone", extract.payload["input"][1]["content"][0]["text"])

    def test_a_problem_without_a_figure_is_read_as_before(self):
        extract = next(call for call in calls({}) if call.stage == "extract")
        self.assertNotIn("image_path", extract.payload)
        self.assertNotIn("figure", context(extract))


if __name__ == "__main__":
    unittest.main()
