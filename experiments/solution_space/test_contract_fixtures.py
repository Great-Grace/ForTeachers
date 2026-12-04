"""Fixture boundaries use real preparation, generated media, and provider payloads."""
import copy
import json
import shutil
import sys
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import EXPLORE_SCHEMA, FACTS_SCHEMA, GenerationRequest
from fixture_contracts import (
    ContractCase,
    FixtureValidationError,
    contract_call_specs,
    generate_media_assets,
    load_contract_cases,
    missing_capabilities,
    reject_oracle_attachment,
    validate_source_groups,
)
from fixtures import (
    DATA_DIR,
    FixtureSeedProvider,
    call_context,
    prepare,
    read_json,
    read_jsonl,
)
from pipeline import HarnessPipeline
from providers import OpenAIResponsesProvider, ReplayProvider
from pydantic import ValidationError


class ContractFixtureTests(unittest.TestCase):
    def setUp(self):
        self.resources = ExitStack()
        self.addCleanup(self.resources.close)
        self.root = Path(self.resources.enter_context(TemporaryDirectory()))
        self.cases = load_contract_cases(DATA_DIR)

    def input_directory(self):
        directory = self.root / "data"
        directory.mkdir()
        for name in ("harness_cases.json", "harness_oracles.json", "teacher_profiles.json",
                     "harness_contract_cases.json", "harness_contract_oracles.json"):
            shutil.copyfile(DATA_DIR / name, directory / name)
        return directory

    def test_metadata_and_source_relationships_when_loading_authored_inputs(self):
        # Given / When: parse the actual source-only file.
        by_id = {case.id: case for case in self.cases}
        # Then: all requested source shapes and relations survive parsing.
        self.assertEqual(len(by_id), 10)
        self.assertEqual(len(by_id["contract-two-column"].questions), 2)
        shared = by_id["contract-shared-passage"]
        self.assertEqual([q.passageIds for q in shared.questions], [["passage-price"], ["passage-price"]])
        boundary = by_id["contract-page-boundary"]
        self.assertEqual(len(boundary.pages), 2)
        self.assertEqual(boundary.questions[0].blockIds, ["boundary-start", "boundary-end"])
        self.assertEqual(by_id["contract-diagram-marked"].pages[0].diagram, "marked")
        self.assertEqual(by_id["contract-diagram-unmarked"].pages[0].diagram, "unmarked")
        marked, unmarked = by_id["contract-diagram-marked"], by_id["contract-diagram-unmarked"]
        self.assertEqual((marked.sourceGroupId, marked.split), (unmarked.sourceGroupId, unmarked.split))
        for case in self.cases:
            self.assertTrue(case.sourceGroupId and case.subject and case.domainId and case.requiredCapabilities)
            self.assertEqual(case.inputRights, "project_authored")

    def test_group_variants_when_crossing_train_validation_or_eval_are_rejected(self):
        # Given: crop, student answer and derived explanation share an original.
        for split in ("validation", "eval"):
            for suffix in ("crop", "student-answer", "derived-explanation"):
                variant = self.cases[0].model_copy(update={"id": suffix, "split": split})
                # When / Then: variants cannot cross split boundaries.
                with self.subTest(split=split, variant=suffix), self.assertRaises(FixtureValidationError):
                    validate_source_groups([self.cases[0], variant])

    def test_group_variants_when_kept_in_one_split_remain_allowed(self):
        # Given / When
        variant = self.cases[0].model_copy(update={"id": "same-group-crop"})
        groups = validate_source_groups([self.cases[0], variant])
        # Then
        self.assertEqual(groups["train"], [self.cases[0].sourceGroupId])
        self.assertEqual(groups["eval"], [])

    def test_preparation_when_source_groups_cross_splits_fails_before_writing(self):
        # Given
        data = self.input_directory()
        rows = read_json(data / "harness_contract_cases.json")
        rows[1]["sourceGroupId"] = rows[0]["sourceGroupId"]
        (data / "harness_contract_cases.json").write_text(json.dumps(rows))
        output = self.root / "rejected"
        # When / Then
        with self.assertRaisesRegex(FixtureValidationError, "crosses splits"):
            prepare(output, data_dir=data)
        self.assertFalse(output.exists())

    def test_preparation_when_oracle_is_attached_to_source_fails_before_writing(self):
        # Given
        data = self.input_directory()
        rows = read_json(data / "harness_contract_cases.json")
        rows[0]["oracle"] = {"answer": [4], "expectedPages": []}
        (data / "harness_contract_cases.json").write_text(json.dumps(rows))
        output = self.root / "rejected"
        # When / Then
        with self.assertRaises(ValidationError):
            prepare(output, data_dir=data)
        self.assertFalse(output.exists())

    def test_malformed_source_boxes_links_and_rights_when_parsed_are_rejected(self):
        # Given
        source = self.cases[0].model_dump(mode="json")
        for key, value in (("inputRights", "unknown"), ("sourceGroupId", ""), ("oracleId", "injected")):
            # When / Then
            with self.subTest(key=key), self.assertRaises(ValidationError):
                ContractCase.model_validate({**source, key: value})
        for box in ([0.7, 0.1, 0.2, 0.9], [0, 0, 1.1, 1]):
            malformed = copy.deepcopy(source)
            malformed["pages"][0]["blocks"][0]["box"] = box
            with self.subTest(box=box), self.assertRaises(ValidationError):
                ContractCase.model_validate(malformed)
        malformed = copy.deepcopy(source)
        malformed["questions"][0]["blockIds"] = ["foreign"]
        with self.assertRaises(ValidationError):
            ContractCase.model_validate(malformed)

    def test_missing_capabilities_when_subject_or_domain_is_unsupported(self):
        # Given / When
        gaps = {case.id: missing_capabilities(case) for case in self.cases}
        # Then
        self.assertEqual(gaps["contract-linear"], [])
        self.assertEqual(gaps["contract-quadratic"], [])
        self.assertEqual(gaps["contract-higher-math"], ["math_verification:calculus"])
        self.assertIn("subject_solver:korean", gaps["contract-nonmath"])
        self.assertIn("ocr", gaps["contract-scan"])

    def test_actual_extract_and_explore_calls_when_seeded_are_oracle_isolated(self):
        # Given
        seed = FixtureSeedProvider()
        pipeline = HarnessPipeline(DATA_DIR, seed, output_dir=self.root / "runs")
        self.resources.callback(pipeline.store.close)
        request = GenerationRequest("teacher-concept", "kr-high1-algebra-v1", text=seed.cases["algebra-linear"]["text"],
                                    problem_family="algebra-linear")
        # When: actual pipeline construction and invocation, not a fabricated spec.
        result = pipeline.generate(request)
        # Then: source identity is allowed; evaluator identities/answers are not.
        self.assertEqual(result.state, "draft_ready")
        self.assertEqual({c["stage"] for c in seed.calls}, {"extract", "explore", "narrate"})
        for recorded in seed.calls:
            if recorded["stage"] in {"extract", "explore"}:
                reject_oracle_attachment(recorded["payload"])
        assert result.selected_path is not None
        self.assertEqual(result.selected_path["final_answer"], [4])

    def test_actual_calls_when_nested_oracle_is_attached_fail_explicitly(self):
        # Given
        pipeline = HarnessPipeline(DATA_DIR, None, output_dir=self.root / "calls")
        self.resources.callback(pipeline.store.close)
        request = GenerationRequest("teacher-concept", "kr-high1-algebra-v1", text="x=4")
        for stage, schema in (("extract", FACTS_SCHEMA), ("explore", EXPLORE_SCHEMA)):
            spec = pipeline._spec(request, stage, {"problem_text": "x=4"}, schema)
            for attachment in ("oracleId", "answer", "expectedPages", "geometryOracle"):
                payload = copy.deepcopy(spec.payload)
                context = json.loads(payload["input"][1]["content"][0]["text"])
                context["source"] = {attachment: "forged"}
                payload["input"][1]["content"][0]["text"] = json.dumps(context)
                # When / Then
                with self.subTest(stage=stage, field=attachment), self.assertRaises(FixtureValidationError):
                    call_context(replace(spec, payload=payload))

    def test_provider_serialization_when_authored_specs_are_built_has_no_oracle(self):
        # Given
        pipeline = HarnessPipeline(DATA_DIR, None, output_dir=self.root / "calls")
        self.resources.callback(pipeline.store.close)
        provider = OpenAIResponsesProvider("test-only-not-a-key")
        # When: use the real provider serializer without dispatch or token counting.
        specs = contract_call_specs(self.cases, {}, pipeline)
        payloads = [provider._payload(spec, None) for spec in specs]
        # Then
        self.assertEqual(len(payloads), 10)
        for spec in specs:
            reject_oracle_attachment(spec.payload)
        serialized = json.dumps(payloads)
        for oracle in read_json(DATA_DIR / "harness_contract_oracles.json"):
            self.assertNotIn(oracle["oracleId"], serialized)

    def test_media_when_rendered_preserves_columns_pages_labels_and_scan_semantics(self):
        # Given
        from PIL import Image
        from pypdf import PdfReader
        # When
        media = generate_media_assets([case.model_dump(mode="json") for case in self.cases], self.root)
        # Then: actual pixels/page structure, not an OCR success assertion.
        for identifier in ("contract-two-column", "contract-shared-passage"):
            with Image.open(media[identifier]["png"]["path"]) as image:
                self.assertEqual(image.size, (1300, 1000))
                self.assertEqual(image.crop((52, 80, 598, 400)).getextrema()[0], (0, 255))
                self.assertEqual(image.crop((702, 80, 1248, 620)).getextrema()[0], (0, 255))
        self.assertEqual(len(media["contract-page-boundary"]["pages"]), 2)
        self.assertEqual(len(PdfReader(media["contract-page-boundary"]["scan_pdf"]["path"]).pages), 2)
        scan = PdfReader(media["contract-scan"]["scan_pdf"]["path"])
        self.assertEqual(scan.pages[0].extract_text(), "")
        self.assertTrue(scan.pages[0].images)
        with (Image.open(media["contract-diagram-marked"]["png"]["path"]) as marked,
              Image.open(media["contract-diagram-unmarked"]["png"]["path"]) as unmarked):
            self.assertEqual(marked.getpixel((380, 730)), (0, 0, 0))
            self.assertEqual(unmarked.getpixel((380, 730)), (255, 255, 255))

    def test_prepare_when_run_without_media_preserves_replay_and_separates_oracles(self):
        # Given / When
        manifest = prepare(self.root / "prepared")
        # Then
        self.assertEqual(manifest["expected_count"], 216)
        self.assertEqual(manifest["contract_case_count"], 10)
        prepared = self.root / "prepared"
        inputs = read_jsonl(prepared / "contract_inputs.jsonl")
        oracles = read_jsonl(prepared / "evaluator_contract_oracles.jsonl")
        self.assertEqual(len(inputs), len(oracles))
        self.assertTrue(all(row["ocrStatus"] == "unassessed" for row in inputs))
        self.assertTrue(all(row["provenance"] == "synthetic_expected_page" for row in oracles))
        for row in inputs:
            reject_oracle_attachment(row)
        groups = manifest["source_groups_by_split"]
        self.assertFalse(set(groups["train"]) & set(groups["eval"]))
        self.assertFalse(set(groups["validation"]) & set(groups["eval"]))
        records = read_jsonl(prepared / "replay_records.jsonl")
        self.assertTrue(records)
        self.assertTrue(all(record["provenance"] == "synthetic_fixture_seed" for record in records))
        replay = ReplayProvider(records)
        pipeline = HarnessPipeline(DATA_DIR, replay, output_dir=self.root / "replay")
        self.resources.callback(pipeline.store.close)
        row = read_jsonl(prepared / "requests.jsonl")[0]
        result = pipeline.generate(GenerationRequest(**row["request"]))
        self.assertEqual(result.state, "draft_ready")

    def test_prepare_when_only_legacy_data_exists_preserves_synthetic_rows(self):
        # Given
        data = self.root / "legacy-only"
        data.mkdir()
        for name in ("harness_cases.json", "harness_oracles.json", "teacher_profiles.json"):
            shutil.copyfile(DATA_DIR / name, data / name)
        # When
        manifest = prepare(self.root / "legacy-prepared", data_dir=data)
        # Then
        self.assertEqual(manifest["expected_count"], 216)
        self.assertEqual(manifest["contract_case_count"], 0)
        self.assertEqual(manifest["fixture_provenance"], "synthetic_fixture_seed")


if __name__ == "__main__":
    unittest.main()
