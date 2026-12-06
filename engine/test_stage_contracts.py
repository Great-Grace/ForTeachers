"""Stage envelopes share the API contract without changing provider wire formats."""

import json
import unittest

from contracts import (
    ContractError,
    SourceRef,
    stage_artifact_from_json,
    stage_source_from_ref,
)

from server.tests.test_stage_contracts import artifact_example, malformed_examples


class ExperimentStageContractTests(unittest.TestCase):
    def test_identity_when_stage_envelope_is_round_tripped(self):
        # Given
        payload = json.dumps(artifact_example())
        # When
        artifact = stage_artifact_from_json(payload)
        parsed = stage_artifact_from_json(artifact.model_dump_json())
        # Then
        self.assertEqual(parsed, artifact)
        self.assertEqual(parsed.artifactId, "artifact-1")

    def test_rejection_when_stage_envelope_is_invalid(self):
        # Given / When / Then
        for name, payload in malformed_examples().items():
            with self.subTest(name=name), self.assertRaises(ContractError):
                _ = stage_artifact_from_json(json.dumps(payload))

    def test_provenance_when_explicit_source_identity_is_available(self):
        # Given
        source = SourceRef("a" * 64, page=2, crop=[0.1, 0.2, 0.9, 0.8], text_span=[2, 5])
        # When
        parsed = stage_source_from_ref(source, "authored-source")
        # Then
        self.assertEqual(parsed.sourceId, "authored-source")
        self.assertEqual(parsed.documentHash, "sha256:" + source.document_hash)
        self.assertEqual(list(parsed.crop), source.crop)
        self.assertEqual(parsed.textSpan, (2, 5))
