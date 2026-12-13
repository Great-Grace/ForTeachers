"""The sentence about JSON-encoded values goes only to the stages whose schema has such a field, naming those fields
(2022 수능 dogfood, 2026-12-13: locate and transcribe carried it with fact.value, check.parameters, final_answer)."""
import sys
import unittest
from pathlib import Path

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
from stage_execution import FLEXIBLE_FIELDS, flexible_note
from test_prompt_pins import STAGES, instructions

SCHEMAS = {"extract": contracts.FACTS_SCHEMA, "explore": contracts.EXPLORE_SCHEMA,
           "crosscheck": open_stages.CROSSCHECK_SCHEMA, "narrate": doc_narration.NARRATE_DOC_SCHEMA,
           "revise": block_revision.REVISE_SCHEMA, "transcribe": page_transcription.TRANSCRIBE_SCHEMA,
           "locate": page_figures.LOCATE_SCHEMA, "classify": method_levels.CLASSIFY_SCHEMA,
           "illustrate": scene.SCENE_SCHEMA}


def flexible(schema, name="") -> set[str]:
    """The names of the properties that are JSON-encoded values anywhere in a schema."""
    if not isinstance(schema, dict):
        return set()
    found = {name} if schema == contracts.JSON_VALUE else set()
    for key, value in (schema.get("properties") or {}).items():
        found |= flexible(value, key)
    return found | flexible(schema.get("items"), name)


class FlexibleNoteTests(unittest.TestCase):
    def test_the_named_fields_are_the_schemas_own(self):
        self.assertEqual(set(SCHEMAS), set(STAGES))
        for stage, schema in SCHEMAS.items():
            named = {field.rsplit(".", 1)[-1] for field in FLEXIBLE_FIELDS.get(stage, ())}
            self.assertEqual(named, flexible(schema), stage)

    def test_only_stages_with_such_fields_are_told(self):
        self.assertTrue(instructions("extract", {}).endswith(
            " Flexible JSON values (fact.value) must be JSON-encoded strings under the supplied strict schema."))
        self.assertTrue(instructions("explore", {}).endswith(
            " Flexible JSON values (check.parameters, final_answer) must be JSON-encoded strings under the supplied "
            "strict schema."))
        for stage in ("crosscheck", "narrate", "revise", "transcribe", "locate", "classify", "illustrate"):
            self.assertEqual(flexible_note(stage), "")
            self.assertNotIn("JSON-encoded", instructions(stage, {}), stage)


if __name__ == "__main__":
    unittest.main()
