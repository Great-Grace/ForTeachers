"""Reusable authored payloads for the stage contract tests."""

import json
from collections.abc import Iterator
from typing import Protocol, TypedDict

from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import JsonValue, TypeAdapter

from server.models import Problem, semantic_input_fingerprint
from server.testing import Reply


class SchemaValidator(Protocol):
    def iter_errors(self, instance: JsonValue) -> Iterator[SchemaValidationError]: ...


class ContractBrowser(Protocol):
    def request(self, method: str, path: str, *, raw: bytes | None = None) -> Reply: ...


class SourcePayload(TypedDict):
    sourceId: str
    documentHash: str
    page: int
    crop: list[float]
    textSpan: list[int] | None
    imageRef: str | None


class BlockPayload(TypedDict, total=False):
    id: str
    kind: str
    text: str
    latex: str
    assetId: str
    alt: str
    rows: list[list[str]]
    sourceRefs: list[SourcePayload]


class PassagePayload(TypedDict):
    id: str
    blockIds: list[str]


class ChoicePayload(PassagePayload):
    label: str
    passageIds: list[str]


class AssetPayload(TypedDict):
    id: str
    problemId: str
    contentHash: str
    mediaType: str
    source: SourcePayload


class ContentPayload(TypedDict):
    sourceRefs: list[SourcePayload]
    blocks: list[BlockPayload]
    passages: list[PassagePayload]
    choices: list[ChoicePayload]
    assets: list[AssetPayload]
    subject: str
    curriculum: list[str]


class ProblemPayload(ContentPayload):
    id: str
    number: str
    text: str
    memo: str
    page: int
    confirmed: bool
    solution: None


class CheckPayload(TypedDict):
    stage: str
    status: str
    message: str


class ArtifactPayload(ContentPayload):
    artifactId: str
    problemId: str
    inputFingerprint: str
    policyVersion: str
    checks: list[CheckPayload]
    createdFromRevision: int
    stage: str
    status: str


SOURCE: SourcePayload = {
    "sourceId": "source-1", "documentHash": "sha256:" + "a" * 64,
    "page": 1, "crop": [0.1, 0.2, 0.9, 0.8], "textSpan": None, "imageRef": None,
}
CONTENT: ContentPayload = {
    "sourceRefs": [SOURCE],
    "blocks": [
        {"id": "text-1", "kind": "text", "text": "x + 1 = 2", "sourceRefs": [SOURCE]},
        {"id": "math-1", "kind": "math", "latex": "x+1=2"},
        {"id": "image-1", "kind": "image", "assetId": "asset-1", "alt": "Authored diagram"},
        {"id": "table-1", "kind": "table", "rows": [["x", "y"], ["1", "2"]]},
    ],
    "passages": [{"id": "passage-1", "blockIds": ["text-1", "image-1"]}],
    "choices": [{"id": "choice-1", "label": "A", "blockIds": ["math-1"], "passageIds": ["passage-1"]}],
    "assets": [{
        "id": "asset-1", "problemId": "problem-1", "contentHash": "sha256:" + "b" * 64,
        "mediaType": "image/png", "source": SOURCE,
    }],
    "subject": "math", "curriculum": ["authored-example"],
}
LEGACY = {
    "id": "worksheet-legacy", "title": "Authored legacy worksheet", "revision": 1,
    "updatedAt": "2026-10-13T00:00:00Z",
    "problems": [{
        "id": "problem-legacy", "number": "1", "text": "x=1",
        "solution": {
            "title": "Legacy", "summary": "", "steps": [{"heading": "Solve", "body": "x=1"}],
            "finalAnswer": "1", "checks": [], "status": "draft",
        },
    }],
}


def problem_example() -> ProblemPayload:
    return TypeAdapter(ProblemPayload).validate_json(json.dumps({
        **CONTENT, "id": "problem-1", "number": "1", "text": "x + 1 = 2", "memo": "", "page": 1,
        "confirmed": True, "solution": None,
    }))


def artifact_example() -> ArtifactPayload:
    problem = Problem.model_validate_json(json.dumps(problem_example()))
    return TypeAdapter(ArtifactPayload).validate_json(json.dumps({
        **CONTENT, "artifactId": "artifact-1", "problemId": problem.id,
        "inputFingerprint": semantic_input_fingerprint(problem), "policyVersion": "teacher-policy-1",
        "checks": [{"stage": "verify", "status": "unassessed", "message": "Authored contract example"}],
        "createdFromRevision": 1, "stage": "solve", "status": "needs_review",
    }))


def malformed_examples() -> dict[str, ArtifactPayload]:
    examples: dict[str, ArtifactPayload] = {}
    for name in ("inverted_crop", "foreign_asset", "unknown_stage", "unknown_status", "invalid_fingerprint",
                 "unknown_block", "duplicate_block", "unknown_image_asset", "invalid_table", "foreign_artifact",
                 "unknown_source", "inconsistent_source", "unknown_artifact_status"):
        value = artifact_example()
        match name:
            case "inverted_crop":
                value["sourceRefs"][0]["crop"] = [0.9, 0.2, 0.1, 0.8]
            case "foreign_asset":
                value["assets"][0]["problemId"] = "other-problem"
            case "unknown_stage":
                value["stage"] = "pretend_success"
            case "unknown_status":
                value["checks"][0]["status"] = "verified"
            case "invalid_fingerprint":
                value["inputFingerprint"] = "sha256:not-a-hash"
            case "unknown_block":
                value["choices"][0]["blockIds"] = ["missing"]
            case "duplicate_block":
                value["blocks"].append(value["blocks"][0])
            case "unknown_image_asset":
                value["blocks"][2]["assetId"] = "missing"
            case "invalid_table":
                value["blocks"][3]["rows"] = [["x"], ["1", "2"]]
            case "foreign_artifact":
                value["problemId"] = "other-problem"
            case "unknown_source":
                value["assets"][0]["source"]["sourceId"] = "missing"
            case "inconsistent_source":
                references = value["blocks"][0].get("sourceRefs")
                assert references is not None
                references[0]["documentHash"] = "sha256:" + "c" * 64
            case "unknown_artifact_status":
                value["status"] = "pretend_success"
        examples[name] = value
    return examples
