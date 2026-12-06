"""Authored inputs and explicitly synthetic provider records for offline replay.

Only ``prepare`` constructs this provider. Runtime replay loads recorded exact calls;
there is deliberately no on-demand fallback from a missing record to an oracle.
"""
from __future__ import annotations

import copy
import json
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import Any

from contracts import CallSpec, GenerationRequest, ProviderResult, canonical_json
from fixture_contracts import (
    ContractCase,
    SourceBlock,
    SourcePage,
    SourceQuestion,
    contract_call_specs,
    generate_media_assets,
    load_contract_cases,
    prepare_contract_inputs,
    reject_oracle_attachment,
    validate_source_groups,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
SEED_PROVENANCE = "synthetic_fixture_seed"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(canonical_json(row) + "\n" for row in rows), encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def call_context(spec: CallSpec) -> dict:
    """Read the structured context supplied by the actual pipeline."""
    reject_oracle_attachment(spec.payload)
    messages = spec.payload.get("input", [])
    user = next((m for m in reversed(messages) if m.get("role") == "user"), None)
    if user is None:
        raise ValueError("Fixture seed call has no user context")
    content = user.get("content")
    if isinstance(content, list):
        content = "".join(item.get("text", "") for item in content if item.get("type") in {"input_text", "text"})
    context = json.loads(content)
    if not isinstance(context, dict):
        raise ValueError("Fixture seed context must be a JSON object")  # noqa: TRY004 - callers expect ValueError for invalid context format
    return context


class FixtureSeedProvider:
    """Hand-written outputs, captured under real pipeline hashes, never model output."""

    provenance = SEED_PROVENANCE

    def __init__(self, data_dir: Path = DATA_DIR):
        self.cases = {c["id"]: c for c in read_json(Path(data_dir) / "harness_cases.json")}
        self.oracles = {c["case_id"]: c for c in read_json(Path(data_dir) / "harness_oracles.json")}
        self.records: list[dict] = []
        self.calls: list[dict] = []
        self._by_hash: dict[str, dict] = {}

    def count_input_tokens(self, spec: CallSpec) -> int:
        # Synthetic seed metadata is not a tokenizer measurement or billable usage.
        return 0

    def invoke(self, spec: CallSpec) -> ProviderResult:
        context = call_context(spec)
        self.calls.append({"stage": spec.stage, "payload": copy.deepcopy(spec.payload),
                           "input_hash": spec.input_hash, "route": asdict(spec.route),
                           "response_schema": spec.response_schema, "observationKind": "synthetic_seed_invoked"})
        case_id = context.get("case_id")
        if not isinstance(case_id, str) or case_id not in self.oracles:
            raise ValueError(f"No authored seed case for {case_id!r}")
        case, oracle = self.cases[case_id], self.oracles[case_id]
        if spec.stage == "extract":
            output = self._extract(case, oracle, context)
        elif spec.stage == "explore":
            output = {"paths": self._paths(case_id, oracle, context)}
        elif spec.stage == "narrate":
            output = self._narrate(context)
        else:
            raise ValueError(f"Unsupported fixture seed stage {spec.stage}")
        record = {"stage": spec.stage, "route": asdict(spec.route), "input_hash": spec.input_hash,
                  "schema": spec.response_schema, "schema_version": spec.route.schema_version,
                  "input_tokens": 0, "token_count_provenance": "synthetic_not_measured",
                  "output": output, "status": "completed", "usage": None,
                  "provenance": SEED_PROVENANCE}
        previous = self._by_hash.get(spec.input_hash)
        if previous is not None and canonical_json(previous) != canonical_json(record):
            raise ValueError("Conflicting synthetic outputs for an identical provider call")
        if previous is None:
            self.records.append(record)
            self._by_hash[spec.input_hash] = record
        return ProviderResult(copy.deepcopy(output), provenance=SEED_PROVENANCE, model=spec.route.model)

    def _extract(self, case: dict, oracle: dict, context: dict) -> dict:
        source = copy.deepcopy(context["source"])
        # A media source may carry additional ingestion metadata beside SourceRef.
        source = {k: source.get(k) for k in ("document_hash", "page", "crop", "text_span", "image_ref")}
        text = context.get("problem_text", "")
        origin = "explicit_text" if text else "explicit_mark"
        if text:
            source["text_span"] = [0, len(text)]
        evidence = text or case["text"]
        facts = [{"id": f"F:{key}", "key": key, "value": value, "origin": origin,
                  "evidence": evidence, "source": copy.deepcopy(source)}
                 for key, value in oracle["facts"].items()]
        ptype = oracle.get("problem_type")
        if ptype == "linear_equation":
            audience = "m1s1"
        elif ptype in {"pythagorean", "similarity"}:
            audience = "m2s2"
        elif ptype in {"prism_volume", "cylinder_surface", "cone_volume", "sphere_volume"}:
            audience = "m1s2"
        else:
            audience = "h1s1"
        return {"problem_type": oracle["problem_type"], "goal": case["text"], "facts": facts,
                "unknowns": [], "multiple_problems": False, "audience": oracle.get("audience", audience)}

    def _paths(self, case_id: str, oracle: dict, context: dict) -> list[dict]:
        answer = oracle["answer"]
        fact_ids = [f["id"] for f in context["facts"]["facts"]]
        ptype = oracle["problem_type"]

        if ptype == "linear_equation":
            ptype_standard = "[9수02-04]"
        elif ptype in {"pythagorean", "similarity"}:
            ptype_standard = "[9수03-12]" if ptype == "similarity" else "[9수03-15]"
        elif ptype in {"prism_volume", "cylinder_surface", "cone_volume", "sphere_volume"}:
            ptype_standard = "[9수03-08]"
        else:
            ptype_standard = "[10공수1-02-02]"

        def path(label: str, name: str, items: list[tuple[str, str, str, str]]) -> dict:
            steps = []
            for i, (move, claim, math, kind) in enumerate(items, 1):
                steps.append({"id": f"{label}:s{i}", "move": move, "claim": claim,
                              "math": math, "standard": ptype_standard,
                              "depends_on": [steps[-1]["id"]] if steps else [],
                              "checks": [{"kind": kind, "parameters": {}, "source_fact_ids": fact_ids}]})
            return {"id": f"{case_id}:{label}", "name": name,
                    "moves": list(dict.fromkeys(s["move"] for s in steps)),
                    "steps": steps, "final_answer": answer}

        final = canonical_json(answer) if isinstance(answer, (list, dict)) else str(answer)
        if ptype == "linear_equation":
            return [path("concept", "등식의 성질로 단계별 정리", [
                ("equation", "양변에서 상수를 빼 등식을 정리한다.", "2*x=8", "equation"),
                ("equation", "양변을 계수로 나누어 미지수의 값을 구한다.", "x=4", "equation"),
                ("check", "원래 식에 대입해 해를 확인한다.", final, "answer")]),
                path("formula", "일차방정식 계수로 해 계산", [
                ("substitution", "정리한 식의 상수항과 x의 계수로 해를 정한다.", "x=-(-8)/2", "equation"),
                ("check", "계산한 해를 원래 조건과 비교한다.", final, "answer")])]
        if ptype == "quadratic_equation":
            return [path("concept", "인수분해와 영인수의 성질", [
                ("factorization", "합과 곱의 조건을 만족하는 두 수로 인수분해한다.", "x^2-5*x+6=(x-2)*(x-3)", "identity"),
                ("factorization", "곱이 영이면 적어도 한 인수가 영이라는 성질을 적용한다.", final, "answer")]),
                path("formula", "판별식과 근의 공식", [
                ("quadratic_formula", "계수를 넣어 판별식을 계산한다.", "(-5)^2-4*1*6=1", "discriminant"),
                ("quadratic_formula", "근의 공식에서 두 부호를 각각 계산한다.", final, "answer")])]
        if ptype == "quadratic_inequality":
            return [path("concept", "인수의 부호와 경계 포함", [
                ("factorization", "두 근을 경계로 부호가 바뀌는 곱의 꼴을 만든다.", "x^2-4*x-5=(x-5)*(x+1)", "identity"),
                ("sign_chart", "두 근 사이에서 곱의 부호와 등호 조건을 확인한다.", final, "answer")]),
                path("formula", "완전제곱식의 범위", [
                ("complete_square", "제곱의 크기로 범위를 읽을 수 있게 정리한다.", "x^2-4*x-5=(x-2)^2-9", "identity"),
                ("complete_square", "제곱의 범위 조건을 원래 변수의 구간으로 되돌린다.", "(x-2)^2<=9", "inequality"),
                ("check", "경계와 내부를 포함하는 구간을 기록한다.", final, "answer")])]
        if ptype == "vertex":
            return [path("concept", "완전제곱식에서 꼭짓점 읽기", [
                ("complete_square", "제곱 부분이 최소가 되는 위치와 나머지 상수를 분리한다.", "x^2-4*x+1=(x-2)^2-3", "identity"),
                ("complete_square", "제곱 부분이 최소인 위치와 그때의 함숫값을 꼭짓점 좌표로 구한다.", final, "answer")]),
                path("formula", "꼭짓점 공식 적용", [
                ("vertex_formula", "축의 위치를 구하고 해당 위치에서의 함숫값을 계산한다.", final, "answer")])]
        formulas = {
            "distance": ("distance_formula", "sqrt((4-1)^2+(6-2)^2)=5", "두 좌표 차를 직각변으로 삼아 거리를 계산한다."),
            "midpoint": ("midpoint_formula", final, "각 좌표를 각각 평균 내어 중점을 구한다."),
            "pythagorean": ("pythagorean", "sqrt(3^2+4^2)=5", "직각 표시를 확인한 뒤 두 직각변의 제곱합에서 빗변을 구한다."),
            "similarity": ("similarity", "4*3=12", "대응하는 변의 길이에 닮음비를 곱하여 길이를 구한다."),
            "prism_volume": ("prism_volume", "12*5=60", "밑넓이에 높이를 곱해 쌓인 부피를 구한다."),
            "cylinder_surface": ("cylinder_surface", "2*pi*3^2+2*pi*3*4=42*pi", "두 밑면과 직사각형으로 펼친 옆면의 넓이를 더한다."),
            "cone_volume": ("cone_volume", "pi*3^2*4/3=12*pi", "원기둥 부피에서 원뿔의 부피 비율을 적용하여 계산한다."),
            "sphere_volume": ("sphere_volume", "4*pi*3^3/3=36*pi", "구의 부피 공식에 반지름을 넣고 정확한 원주율 기호를 유지한다."),
        }
        move, math, claim = formulas[ptype]
        return [path("standard", "조건 확인과 공식 계산", [(move, claim, math, "answer" if ptype == "midpoint" else "value"),
                    ("check", "문제에서 요구한 값과 계산 결과를 확인한다.", final, "answer")])]

    def _narrate(self, context: dict) -> dict:
        policy = context["pedagogy"]
        fine = policy.get("granularity") == "fine"
        prefix = "이 단계가 필요한 이유를 먼저 확인한다. " if fine else ""
        steps = context["selected_path"]["steps"]
        frame = context.get("frame", "standard")
        lesson = frame == "lesson"
        mistakes = [{"step_id": steps[0]["id"], "category": "condition", "wrong_math": "",
                     "text": "문제의 조건을 빠뜨리고 식을 세우는 실수를 한다."},
                    {"step_id": steps[-1]["id"], "category": "arithmetic", "wrong_math": "",
                     "text": "마지막 계산에서 부호를 놓친다."}] if frame == "mistakes" else []
        title = context["selected_path"].get("name") or "조건 확인과 단계별 계산"
        step_density_map = {d["source_step_id"]: d["density"] for d in context.get("step_density", [])}
        narrate_steps = []
        for step in steps:
            d = step_density_map.get(step["id"], "full")
            if d == "fold":
                narrate_steps.append({"source_step_id": step["id"], "heading": "", "explanation": ""})
            elif d == "brief":
                narrate_steps.append({"source_step_id": step["id"], "heading": step["claim"], "explanation": step["claim"]})
            else:
                # No stock sentence shared by every step: the narration check rejects a sentence said in two blocks
                exp = (prefix + step["claim"]) if fine else f"주어진 조건을 바탕으로 {step['claim']} 다음 단계로 넘어간다."
                narrate_steps.append({"source_step_id": step["id"], "heading": step["claim"], "explanation": exp})
        return {"title": title,
                "concept": "조건을 식으로 옮겨 차례로 계산한다." + (" 각 단계가 왜 필요한지 확인한다." if lesson else ""),
                "steps": narrate_steps,
                "mistakes": mistakes, "check": "구한 값을 원래 조건에 넣어 성립하는지 확인한다." if frame != "standard" else "",
                "teacher_points": ""}



def prepare(output_dir: Path, *, data_dir: Path = DATA_DIR, include_media: bool = False) -> dict:
    """Seed all variants by running actual pipeline construction and recording exact calls."""
    from pipeline import HarnessPipeline

    output_dir, data_dir = Path(output_dir).resolve(), Path(data_dir).resolve()
    cases = read_json(data_dir / "harness_cases.json")
    reject_oracle_attachment(cases)
    authored = load_contract_cases(data_dir)
    legacy = [ContractCase(id=c["id"], sourceGroupId=c.get("sourceGroupId", "legacy:" + c["id"]),
                          inputRights=c["rights"], subject=c.get("subject", "math"), domainId=c["domain_id"],
                          requiredCapabilities=c.get("requiredCapabilities", ["text_input", "math_verification:" + c["problem_type"]]),
                          split=c.get("split", "eval"), modality="text", text=c["text"],
                          pages=[SourcePage(blocks=[SourceBlock(id=c["id"], text=c["text"], box=(0, 0, 1, 1))])],
                          questions=[SourceQuestion(id=c["id"], blockIds=[c["id"]])]) for c in cases]
    splits = validate_source_groups(legacy + authored)
    profiles = read_json(data_dir / "teacher_profiles.json")
    reject_oracle_attachment(profiles)
    output_dir.mkdir(parents=True, exist_ok=True)
    seed = FixtureSeedProvider(data_dir)
    media = generate_media_assets(cases + [c.model_dump(mode="json") for c in authored], output_dir) if include_media else {}
    contract_inputs = prepare_contract_inputs(authored, media)
    with ExitStack() as resources:
        pipeline = HarnessPipeline(data_dir, seed, output_dir=output_dir / "seed_runs")
        resources.callback(pipeline.store.close)
        requests, expected, seed_results = [], [], []
        for case_index, (case, metadata) in enumerate(zip(cases, legacy, strict=True)):
            modalities = ["text", "catalog"] + (list(media[case["id"]]) if include_media else [])
            for profile in profiles:
                for variant in ("raw", "compiled", "rag"):
                    for modality in modalities:
                        row_id = ":".join((case["id"], profile["teacher_id"], variant, modality))
                        audience = "beginner" if case_index % 2 == 0 else "advanced"
                        values = {"teacher_id": profile["teacher_id"], "domain_id": case["domain_id"],
                                  "direction": {"audience": audience}, "teacher_policy": profile,
                                  "mode": "replay", "idempotency_key": row_id, "variant": variant,
                                  "problem_family": case["problem_family"]}
                        if modality == "text":
                            values["text"] = case["text"]
                        elif modality == "catalog":
                            values["catalog_id"] = case["id"]
                        else:
                            values["source"] = media[case["id"]][modality]
                        request = GenerationRequest(**values)
                        generated = pipeline.generate(request).to_dict()
                        requests.append({"row_id": row_id, "request": asdict(request), "input_rights": case["rights"],
                                         **{key: metadata.model_dump()[key] for key in
                                            ("sourceGroupId", "inputRights", "subject", "domainId", "requiredCapabilities", "split")}})
                        expected.append({"row_id": row_id, "case_id": case["id"], "teacher_id": profile["teacher_id"],
                                         "variant": variant, "modality": modality, "mode": "replay", "audience": audience})
                        seed_results.append({"row_id": row_id, "result": generated})
        contract_calls = contract_call_specs(authored, media, pipeline)
    manifest = {"schema_version": "harness-v1", "fixture_provenance": SEED_PROVENANCE,
                "input_provenance": "project_authored", "profile_provenance": "synthetic_teacher_profile",
                "model_output": False, "ocr_accuracy_claim": False,
                "data_dir": str(data_dir), "prepared_dir": str(output_dir),
                "expected_count": len(expected), "expected": expected,
                "source_groups_by_split": splits, "contract_case_count": len(contract_inputs),
                "contract_inputs_file": "contract_inputs.jsonl",
                "evaluator_only_file": "evaluator_contract_oracles.jsonl",
                "expected_page_provenance": "synthetic_expected_page",
                "contract_cases": [{"caseId": row["id"], "missingCapabilities": row["missingCapabilities"],
                                    "ocrStatus": row["ocrStatus"], "capabilityStatus": row["capabilityStatus"]}
                                   for row in contract_inputs],
                "human_review_pending": ["natural_language_logic", "real_teacher_fit"],
                "media_path_binding": "Exact replay hashes include prepared absolute paths; prepare again after moving assets."}
    write_jsonl(output_dir / "requests.jsonl", requests)
    write_jsonl(output_dir / "replay_records.jsonl", seed.records)
    write_jsonl(output_dir / "seed_results.jsonl", seed_results)
    write_jsonl(output_dir / "provider_calls.jsonl", seed.calls)
    write_jsonl(output_dir / "contract_call_specs.jsonl", [
        {**asdict(spec), "input_hash": spec.input_hash, "observationKind": "constructed_not_dispatched"}
        for spec in contract_calls])
    write_jsonl(output_dir / "contract_inputs.jsonl", contract_inputs)
    oracle_path = data_dir / "harness_contract_oracles.json"
    oracles = read_json(oracle_path) if authored else []
    if {row["caseId"] for row in oracles} != {case.id for case in authored} or len(oracles) != len(authored):
        raise ValueError("Authored evaluator oracles do not match source cases")
    write_jsonl(output_dir / "evaluator_contract_oracles.jsonl", oracles)
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest
