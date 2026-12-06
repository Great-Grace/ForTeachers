"""Validated stage and content contracts."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Self, assert_never

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Model(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True, strict=True)


Identity = Annotated[str, Field(min_length=1, max_length=100)]
Fingerprint = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Crop = tuple[Coordinate, Coordinate, Coordinate, Coordinate]
Stage = Literal["restore", "confirm", "solve", "verify", "narrate", "approve", "export"]


def normalized_crop(value: Crop) -> Crop:
    if not (value[0] < value[2] and value[1] < value[3]):
        raise ValueError("Invalid normalized crop")
    return value


class SourceRef(Model):
    sourceId: Identity
    documentHash: Fingerprint
    page: Annotated[int, Field(ge=1, le=60)]
    crop: Crop
    textSpan: tuple[Annotated[int, Field(ge=0)], Annotated[int, Field(ge=0)]] | None = None
    imageRef: Fingerprint | None = None

    @field_validator("crop")
    @classmethod
    def rectangle(cls, value: Crop) -> Crop:
        return normalized_crop(value)

    @field_validator("textSpan")
    @classmethod
    def span(cls, value: tuple[int, int] | None) -> tuple[int, int] | None:
        if value is not None and value[0] >= value[1]:
            raise ValueError("Invalid text span")
        return value


class Block(Model):
    id: Identity
    sourceRefs: list[SourceRef] = Field(default_factory=list)


class TextBlock(Block):
    kind: Literal["text"]
    text: Annotated[str, Field(max_length=20000)]


class MathBlock(Block):
    kind: Literal["math"]
    latex: Annotated[str, Field(max_length=10000)]


class ImageBlock(Block):
    kind: Literal["image"]
    assetId: Identity
    alt: Annotated[str, Field(max_length=2000)] = ""


class TableBlock(Block):
    kind: Literal["table"]
    rows: Annotated[list[list[str]], Field(min_length=1, max_length=200)]

    @field_validator("rows")
    @classmethod
    def rectangular(cls, value: list[list[str]]) -> list[list[str]]:
        if not value[0] or any(len(row) != len(value[0]) for row in value):
            raise ValueError("Invalid table rows")
        return value


ContentBlock = Annotated[TextBlock | MathBlock | ImageBlock | TableBlock, Field(discriminator="kind")]


class Asset(Model):
    id: Identity
    problemId: Identity
    contentHash: Fingerprint
    mediaType: Literal["image/png", "image/jpeg"]
    source: SourceRef


class Passage(Model):
    id: Identity
    blockIds: Annotated[list[Identity], Field(min_length=1)]


class Choice(Model):
    id: Identity
    label: Annotated[str, Field(min_length=1, max_length=100)]
    blockIds: Annotated[list[Identity], Field(min_length=1)]
    passageIds: list[Identity] = Field(default_factory=list)


class ProblemContent(Model):
    """A problem-local graph, also used by immutable artifact snapshots."""

    sourceRefs: Annotated[list[SourceRef], Field(max_length=40)] = Field(default_factory=list)
    blocks: Annotated[list[ContentBlock], Field(max_length=200)] = Field(default_factory=list)
    passages: Annotated[list[Passage], Field(max_length=20)] = Field(default_factory=list)
    choices: Annotated[list[Choice], Field(max_length=10)] = Field(default_factory=list)
    assets: Annotated[list[Asset], Field(max_length=12)] = Field(default_factory=list)
    subject: Annotated[str, Field(max_length=100)] | None = None
    curriculum: Annotated[list[str], Field(max_length=20)] = Field(default_factory=list)

    def validate_relationships(self, problem_id: str) -> None:
        blocks = {block.id for block in self.blocks}
        assets = {asset.id for asset in self.assets}
        passages = {passage.id for passage in self.passages}
        documents = {source.sourceId: source.documentHash for source in self.sourceRefs}
        references = self.sourceRefs + [source for block in self.blocks for source in block.sourceRefs] + [
            asset.source for asset in self.assets]
        if any(documents.get(source.sourceId) != source.documentHash for source in references):
            raise ValueError("Unknown or inconsistent source reference")
        for items in (self.blocks, self.assets, self.passages, self.choices):
            if len({item.id for item in items}) != len(items):
                raise ValueError("Duplicate content identity")
        if any(asset.problemId != problem_id for asset in self.assets):
            raise ValueError("Foreign problem asset")
        if any(not set(passage.blockIds) <= blocks for passage in self.passages):
            raise ValueError("Unknown passage block")
        if any(not set(choice.blockIds) <= blocks or not set(choice.passageIds) <= passages
               for choice in self.choices):
            raise ValueError("Unknown choice relationship")
        for block in self.blocks:
            match block:
                case ImageBlock(assetId=asset_id):
                    if asset_id not in assets:
                        raise ValueError("Unknown image asset")
                    continue
                case TextBlock() | MathBlock() | TableBlock():
                    continue
            assert_never(block)


class StageCheck(Model):
    stage: Stage
    status: Literal["pass", "warning", "fail", "unsupported", "unassessed"]
    message: Annotated[str, Field(max_length=2000)]
    verifierVersion: Annotated[str, Field(min_length=1, max_length=100)] | None = None


class StageArtifact(ProblemContent):
    artifactId: Identity
    problemId: Identity
    inputFingerprint: Fingerprint
    sourceRefs: Annotated[list[SourceRef], Field(max_length=40)] = Field()
    policyVersion: Annotated[str, Field(min_length=1, max_length=100)]
    checks: list[StageCheck]
    createdFromRevision: Annotated[int, Field(ge=1)]
    stage: Stage
    status: Literal["pending", "ready", "failed", "needs_review", "approved"]

    @model_validator(mode="after")
    def relationships(self) -> Self:
        self.validate_relationships(self.problemId)
        return self
