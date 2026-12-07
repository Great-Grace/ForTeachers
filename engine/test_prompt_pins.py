"""The exact words and schemas sent to the model are pinned, so moving code cannot change them by accident.

A call's input hash (stage, route, payload, schema) is the ledger's idempotency check and the replay key, and
PROMPT_VERSION is part of the generation cache's identity. A refactoring must leave every pin as it is. When a
prompt or schema is changed on purpose: bump PROMPT_VERSION, then rewrite the pins with
`python test_prompt_pins.py --write`.
"""
import hashlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import block_revision
import contracts
import doc_narration
import method_levels
import open_stages
import page_figures
import page_transcription
import scene
from contracts import PROMPT_VERSION, stable_hash
from pipeline import HarnessPipeline
from routing import ModelRouter

PINS = Path(__file__).with_name("prompt_pins.json")
STAGES = ("extract", "explore", "crosscheck", "narrate", "revise", "transcribe", "locate", "classify", "illustrate")
SCHEMA_MODULES = (contracts, doc_narration, open_stages, scene, page_transcription, page_figures, block_revision, method_levels)


def instructions(stage: str, context: dict, repair: bool = False) -> str:
    pipeline = HarnessPipeline.__new__(HarnessPipeline)
    pipeline.router = ModelRouter("standard")
    spec = pipeline._spec(SimpleNamespace(idempotency_key="k"), stage, context, {}, repair)
    return spec.payload["input"][0]["content"][0]["text"]


def _step(step_id: str, role: str, key: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=step_id, role=role, key=key, math="x = 1", standard="PRIOR", checks=[])


# A path shaped like a real one (setup, key, routine, check) with the traps that change the plan's wording
SAMPLE_PATH = SimpleNamespace(id="p1", steps=[_step("s1", "setup"), _step("s2", "key", key=True),
                                              _step("s3", "compute"), _step("s4", "compute"), _step("s5", "check")],
                              traps=[])
SAMPLE_TRAPS = [{"step_id": "s3", "kind": "extraneous_root", "text": "t"},
                {"step_id": "s4", "kind": "index_boundary", "text": "t"},
                {"step_id": "s5", "kind": "rounding", "text": "t"}]
SAMPLE_DENSITIES = {"s1": "brief", "s2": "full", "s3": "fold", "s4": "full", "s5": "full"}


def narration_words() -> dict[str, str]:
    """The instruction texts the narrate stage sends inside its context (doc_narration builds them): one per frame,
    the density rules, and the plan's wording for every frame and depth, with and without cautions and 다른 풀이."""
    words = {f"frame:{frame}": doc_narration.frame_instructions(frame) for frame in doc_narration.FRAMES}
    words["density"] = doc_narration.density_instructions(SAMPLE_DENSITIES)
    for frame in doc_narration.FRAMES:
        words[f"plan:{frame}:legacy"] = doc_narration.plan_instructions(
            {**doc_narration.legacy_plan(frame), "depth": "standard"})
        for depth in ("short", "standard", "deep"):
            for name, traps, alternative in (("plain", [], None), ("traps", SAMPLE_TRAPS, None),
                                             ("traps+alternative", SAMPLE_TRAPS, SimpleNamespace(id="p2"))):
                plan = doc_narration.explanation_plan(SAMPLE_PATH, frame, depth, SAMPLE_DENSITIES, alternative,
                                                      traps=traps)
                # The plan itself is sent beside its wording, so both are pinned
                words[f"plan:{frame}:{depth}:{name}"] = doc_narration.plan_instructions(plan) + "\n" + stable_hash(plan)
    return words


def current() -> dict:
    words = {}
    for stage in STAGES:
        words[stage] = instructions(stage, {})
    words["explore:open"] = instructions("explore", {"open_contract": {}})
    words["explore:repair"] = instructions("explore", {"repair_feedback": {"error": "x"}}, repair=True)
    words.update({f"narrate:{key}": text for key, text in narration_words().items()})
    schemas = {
        f"{module.__name__}.{name}": stable_hash(value)
        for module in SCHEMA_MODULES
        for name, value in sorted(vars(module).items())
        if name.endswith("_SCHEMA") and isinstance(value, dict) and getattr(module, "__name__", "") and (
            module is contracts or getattr(contracts, name, None) is not value)
    }
    return {
        "prompt_version": PROMPT_VERSION,
        "instructions": {key: hashlib.sha256(text.encode()).hexdigest() for key, text in words.items()},
        "schemas": schemas,
    }


class PromptPins(unittest.TestCase):
    maxDiff = None

    def test_instructions_and_schemas_are_what_was_pinned(self):
        pinned = json.loads(PINS.read_text(encoding="utf-8"))
        self.assertEqual(current(), pinned,
                         "Model input changed. If that was intended, bump PROMPT_VERSION and run "
                         "`python test_prompt_pins.py --write`; a refactoring must not get here.")


if __name__ == "__main__":
    if "--write" in sys.argv:
        PINS.write_text(json.dumps(current(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {PINS.name}")
    else:
        unittest.main()
