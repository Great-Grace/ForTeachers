"""Authored source preparation, never recognition or evaluator-assisted inference."""
from __future__ import annotations

import hashlib
import json
import textwrap
from pathlib import Path
from typing import ClassVar, Literal

from contracts import CallSpec
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    model_validator,
)


class FixtureValidationError(ValueError):
    """A source, split, or provider boundary violated the fixture contract."""


class InputModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", frozen=True)


class SourceBlock(InputModel):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    box: tuple[float, float, float, float]

    @model_validator(mode="after")
    def ordered_box(self) -> SourceBlock:
        left, top, right, bottom = self.box
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise FixtureValidationError("Invalid source block box")
        return self


class SourcePage(InputModel):
    blocks: list[SourceBlock] = Field(min_length=1)
    diagram: Literal["marked", "unmarked"] | None = None


class SourceQuestion(InputModel):
    id: str = Field(min_length=1)
    blockIds: list[str] = Field(min_length=1)
    passageIds: list[str] = Field(default_factory=list)


class ContractCase(InputModel):
    id: str = Field(min_length=1, pattern=r"^[a-z0-9-]+$")
    sourceGroupId: str = Field(min_length=1)
    inputRights: Literal["project_authored"]
    subject: str = Field(min_length=1)
    domainId: str = Field(min_length=1)
    requiredCapabilities: list[str] = Field(min_length=1)
    split: Literal["train", "validation", "eval"]
    modality: Literal["text", "image", "scan_pdf"]
    text: str = Field(min_length=1)
    pages: list[SourcePage] = Field(min_length=1)
    passages: dict[str, list[str]] = Field(default_factory=dict)
    questions: list[SourceQuestion] = Field(min_length=1)

    @model_validator(mode="after")
    def source_links(self) -> ContractCase:
        blocks = [block.id for page in self.pages for block in page.blocks]
        if len(set(blocks)) != len(blocks) or len({q.id for q in self.questions}) != len(self.questions):
            raise FixtureValidationError("Duplicate source block or question")
        for references in self.passages.values():
            if not references or not set(references) <= set(blocks):
                raise FixtureValidationError("Unknown passage block")
        for question in self.questions:
            if not set(question.blockIds) <= set(blocks) or not set(question.passageIds) <= self.passages.keys():
                raise FixtureValidationError("Unknown question source link")
        return self


def reject_oracle_attachment(value: JsonValue) -> None:
    """Reject structured evaluator fields, including JSON nested in message text."""
    from verification import VERIFIER_CONTRACT

    forbidden = {"oracle", "oracle_id", "oracleId", "oracle_identity", "oracleIdentity",
                 "expected", "expectedPages", "expected_pages", "expected_answer",
                 "expectedAnswer", "answer", "answers", "geometry_oracle", "geometryOracle"}
    match value:
        case dict() as fields:
            if fields == VERIFIER_CONTRACT:
                return
            if forbidden.intersection(fields):
                raise FixtureValidationError("Evaluator-only oracle attachment")
            for item in fields.values():
                reject_oracle_attachment(item)
        case list() as items:
            for item in items:
                reject_oracle_attachment(item)
        case str() as text if text.lstrip().startswith(("{", "[")):
            try:
                parsed: JsonValue = json.loads(text)
            except json.JSONDecodeError:
                return
            reject_oracle_attachment(parsed)


def load_contract_cases(data_dir: Path) -> list[ContractCase]:
    """Parse sources only; evaluator oracle files are deliberately not read."""
    path = data_dir / "harness_contract_cases.json"
    if not path.exists():
        return []
    return TypeAdapter(list[ContractCase]).validate_json(path.read_text(encoding="utf-8"))


def validate_source_groups(cases: list[ContractCase]) -> dict[str, list[str]]:
    """Variants may share a group only inside the same split."""
    groups: dict[str, str] = {}
    identifiers: set[str] = set()
    for case in cases:
        if case.id in identifiers:
            raise FixtureValidationError("Duplicate authored case ID")
        identifiers.add(case.id)
        previous = groups.setdefault(case.sourceGroupId, case.split)
        if previous != case.split:
            raise FixtureValidationError("Source group crosses splits")
    return {split: sorted(group for group, assigned in groups.items() if assigned == split)
            for split in ("train", "validation", "eval")}


def missing_capabilities(case: ContractCase) -> list[str]:
    """Availability is not a successful OCR, solver, or human quality assessment."""
    from verification import DOMAIN_METHODS, VERIFIER_CONTRACT

    available = {"text_input"}
    if case.subject == "math" and case.domainId in DOMAIN_METHODS:
        available.update("math_verification:" + name
                         for name in VERIFIER_CONTRACT["facts_by_problem_type"])
    return sorted(set(case.requiredCapabilities) - available)


def generate_media_assets(cases: list[dict[str, JsonValue]], output_dir: Path) -> dict[str, dict]:
    """Keep the legacy media API while rendering authored page layouts and marks."""
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    asset_dir = output_dir / "assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    # Hangul-capable font: macOS system font locally, Noto CJK on Linux CI (fonts-noto-cjk).
    candidates = ("/System/Library/Fonts/AppleSDGothicNeo.ttc",
                  "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    font_path = next((path for path in candidates if Path(path).is_file()), None)
    if font_path is None:
        raise OSError(f"No Hangul font found; tried {candidates}")
    font = ImageFont.truetype(font_path, 28)
    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    result = {}
    for raw in cases:
        case = ContractCase.model_validate(raw) if "pages" in raw else None
        identifier, text = str(raw["id"]), str(raw["text"])
        pages = case.pages if case else [SourcePage(blocks=[
            SourceBlock(id="text", text=text, box=(0.04, 0.12, 0.96, 0.96))])]
        width, height = (1300, 1000) if case else (1300, 420)
        pdf_size = (900, height * 900 / width)
        text_path = (asset_dir / f"{identifier}-text.pdf").resolve()
        scan_path = (asset_dir / f"{identifier}-scan.pdf").resolve()
        text_pdf = canvas.Canvas(str(text_path), pagesize=pdf_size, invariant=1)
        scan_pdf = canvas.Canvas(str(scan_path), pagesize=pdf_size, invariant=1)
        page_paths = []
        for index, page in enumerate(pages, 1):
            with Image.new("RGB", (width, height), "white") as image:
                draw = ImageDraw.Draw(image)
                text_pdf.setFont("HYSMyeongJo-Medium", 16)
                for block in page.blocks:
                    left, top, right, bottom = block.box
                    lines = textwrap.wrap(block.text, width=max(1, int((right - left) * width / 28)))
                    if top * height + len(lines) * 40 > bottom * height:
                        raise FixtureValidationError("Authored text exceeds its source block")
                    for row, line in enumerate(lines):
                        x, y = left * width, top * height + row * 40
                        draw.text((x, y), line, fill="black", font=font)
                        text_pdf.drawString(x * 900 / width, pdf_size[1] - (y + 28) * 900 / width, line)
                if page.diagram:
                    draw.line([(350, 750), (350, 450), (750, 750), (350, 750)], fill="black", width=4)
                    for x, y, label in ((300, 750, "A"), (300, 420, "B"), (760, 740, "C"),
                                        (290, 580, "3 cm"), (500, 760, "4 cm")):
                        draw.text((x, y), label, fill="black", font=font)
                    if page.diagram == "marked":
                        draw.line([(350, 720), (380, 720), (380, 750)], fill="black", width=4)
                suffix = "" if index == 1 else f"-page-{index}"
                png = (asset_dir / f"{identifier}{suffix}.png").resolve()
                image.save(png)
                page_paths.append(str(png))
            scan_pdf.drawImage(str(png), 0, 0, width=pdf_size[0], height=pdf_size[1])
            scan_pdf.showPage()
            text_pdf.showPage()
        text_pdf.save()
        scan_pdf.save()
        result[identifier] = {
            "png": {"kind": "image", "path": page_paths[0], "rights": "project_authored"},
            "text_pdf": {"kind": "pdf", "path": str(text_path), "page": 1, "rights": "project_authored"},
            "scan_pdf": {"kind": "pdf", "path": str(scan_path), "page": 1, "rights": "project_authored"},
        }
        if case:
            result[identifier]["pages"] = page_paths
    return result


def prepare_contract_inputs(cases: list[ContractCase], media: dict[str, dict]) -> list[dict]:
    """Keep source relations and capability gaps, without copying expected labels."""
    rows = []
    for case in cases:
        gaps = missing_capabilities(case)
        assets = media.get(case.id, {})
        rows.append({**case.model_dump(mode="json"), "assets": assets,
                     "inputHash": hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
                     "missingCapabilities": gaps, "capabilityStatus": "unsupported" if gaps else "available",
                     "observationKind": "authored_input", "ocrStatus": "unassessed",
                     "sourceSemantics": "unassessed", "teacherFit": "unassessed"})
    return rows


def contract_call_specs(cases: list[ContractCase], media: dict[str, dict], pipeline) -> list[CallSpec]:
    """Construct real extraction CallSpecs without page oracle labels or answers."""
    from dataclasses import asdict

    from contracts import FACTS_SCHEMA, GenerationRequest, SourceRef

    specs = []
    for case in cases:
        request = GenerationRequest("authored-contract", case.domainId, text=case.text, problem_family=case.id)
        page_paths = media.get(case.id, {}).get("pages", []) if case.modality != "text" else []
        for page, image in enumerate(page_paths or [None], 1):
            content = Path(image).read_bytes() if image else case.text.encode()
            digest = hashlib.sha256(content).hexdigest()
            source = SourceRef(digest, page=page, image_ref="sha256:" + digest if image else None)
            context = {"case_id": case.id, "problem_text": "" if image else case.text,
                       "source": asdict(source), "direction": {}}
            spec = pipeline._spec(request, "extract", context, FACTS_SCHEMA, image=image)
            reject_oracle_attachment(spec.payload)
            specs.append(spec)
    return specs
