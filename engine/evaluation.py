"""Oracle-separated evaluation with manifest-based denominators and honest provenance."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from contracts import stable_hash
from evaluation_metrics import (
    METRICS,
    OBSERVATIONS,
    STRUCTURAL,
    external_assessment,
    metric,
    observation,
    summarize,
)
from fixtures import DATA_DIR, read_json, read_jsonl


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, str) or isinstance(right, str):
        try:
            import sympy
            from verification import safe_expression
            return sympy.simplify(safe_expression(str(left)) - safe_expression(str(right))) == 0
        except (ImportError, ValueError, TypeError, AttributeError):
            pass
    return left == right


def _policy(result: dict) -> dict:
    provenance = result.get("provenance", {})
    return provenance.get("policy", provenance.get("effective_policy", provenance.get("compiled_policy", {})))


def evaluate_rows(rows: list[dict], manifest: dict, *, oracles: list[dict] | None = None,
                  profiles: list[dict] | None = None) -> dict:
    """Every expected row counts once; missing, duplicates and errors fail that row."""
    if oracles is None:
        oracles = read_json(DATA_DIR / "harness_oracles.json")
    if profiles is None:
        profiles = read_json(DATA_DIR / "teacher_profiles.json")
    oracle_map = {o["case_id"]: o for o in oracles}
    profile_map = {p["teacher_id"]: p for p in profiles}
    expected = manifest.get("expected", [])
    ids = [r["row_id"] for r in expected]
    if len(set(ids)) != len(ids):
        raise ValueError("Expected manifest contains duplicate row IDs")
    by_id: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_id[row.get("row_id", "")].append(row)
    row_reports = []
    metric_names = STRUCTURAL
    totals = Counter()
    breakdowns: dict[str, Counter] = defaultdict(Counter)
    live_totals = Counter()
    live_denominator = 0
    synthetic_denominator = 0
    assessments = []
    live_assessments = []
    grouped_assessments = defaultdict(list)
    observation_counts = Counter()
    for item in expected:
        found = by_id.get(item["row_id"], [])
        result = found[0].get("result", {}) if len(found) == 1 else {}
        failures = []
        scores = {name: False for name in metric_names}
        metrics = {name: metric() for name in METRICS}
        oracle = oracle_map.get(item["case_id"])
        profile = profile_map.get(item["teacher_id"], {})
        if len(found) == 0:
            failures.append("missing_result")
        elif len(found) > 1:
            failures.append("duplicate_result")
        elif found[0].get("error"):
            failures.append("execution_error")
        elif oracle is None:
            failures.append("missing_oracle")
        else:
            selected = result.get("selected_path") or {}
            scores["completed"] = result.get("state") in {"draft_ready", "completed"}
            extracted = result.get("extracted") or {}
            facts = {f.get("key"): f.get("value") for f in extracted.get("facts", [])}
            scores["fact_fidelity"] = (extracted.get("problem_type") == oracle["problem_type"]
                                        and facts.keys() == oracle["facts"].keys()
                                        and all(_same(facts[k], v) for k, v in oracle["facts"].items()))
            scores["answer_accuracy"] = bool(selected) and _same(selected.get("final_answer"), oracle["answer"])
            reports = result.get("checks", [])
            # A pass marker alone is insufficient: selected mathematical steps must be covered.
            steps = selected.get("steps", [])
            targets = {s.get("id") for s in steps} | {selected.get("id")}
            selected_reports = [c for c in reports if c.get("target") in targets]
            passed_targets = {c.get("target") for c in selected_reports if c.get("status") == "pass"
                              and c.get("verifier_version") == "math-v1"}
            scores["local_math_verified"] = (bool(steps) and selected.get("verified") is True
                                             and not any(c.get("status") != "pass" for c in selected_reports)
                                             and all(s.get("id") in passed_targets for s in steps))
            actual_moves = {s.get("move") for s in steps}
            effective = _policy(result)
            direction = item.get("direction", {})
            must = set(profile.get("must_use", [])) | set(direction.get("must_use", []))
            forbidden = set(profile.get("must_not_use", [])) | set(direction.get("must_not_use", []))
            scores["hard_constraints"] = bool(selected) and must <= actual_moves and not (forbidden & actual_moves)
            prefs = profile.get("move_preferences", {})
            if prefs:
                def score(path: dict, prefs=prefs) -> float:
                    moves = set(path.get("moves", [])) | {s.get("move") for s in path.get("steps", [])}
                    return sum(prefs.get(m, 0) for m in moves)
                valid = [p for p in result.get("candidates", []) if p.get("verified") is True]
                scores["teacher_preference"] = bool(valid) and score(selected) >= max(score(p) for p in valid)
            else:
                scores["teacher_preference"] = bool(selected)
            expected_granularity = profile.get("granularity", "normal")
            expected_emphasis = profile.get("emphasis", [])
            audience = item.get("audience", "intermediate")
            for rule in profile.get("rules", []):
                when = rule.get("when", {})
                actual = audience if when.get("field") == "audience" else (oracle["problem_type"] if when.get("field") == "problem_type" else item.get("domain_id"))
                matches = actual == when.get("value") if when.get("op") == "eq" else actual in when.get("value", [])
                if matches:
                    expected_granularity = rule.get("effect", {}).get("granularity", expected_granularity)
                    expected_emphasis = rule.get("effect", {}).get("emphasis", expected_emphasis)
            # Raw is intentionally not compiled; assess its actual raw instructions separately.
            if item.get("variant") == "raw":
                scores["conditional_policy"] = (effective.get("raw_instructions") == profile.get("raw_instructions")
                                                  and effective.get("audience") == audience)
            else:
                scores["conditional_policy"] = (effective.get("granularity") == expected_granularity
                                                  and effective.get("emphasis") == expected_emphasis
                                                  and effective.get("audience") == audience)
            narration = result.get("narration", [])
            narrated = [n.get("source_step_id") for n in narration]
            step_ids = [s.get("id") for s in steps]
            scores["narration_fidelity"] = (bool(steps) and all(step_ids) and len(set(step_ids)) == len(step_ids)
                                              and narrated == step_ids
                                              and all(isinstance(n.get("explanation"), str) and n["explanation"].strip() for n in narration))
            metrics["math_verification"] = metric(scores["local_math_verified"], unsupported=any(
                c.get("status") in {"unsupported", "manual_review"} for c in selected_reports))
            metrics["narration_structure"] = metric(scores["narration_fidelity"])
            metrics["method_constraints"] = metric(scores["hard_constraints"])
            for name in ("source_semantics", "narration_semantics", "teacher_preference", "export_identity"):
                metrics[name] = external_assessment(oracle.get("assessments", []), name,
                                                    item["row_id"], stable_hash(result))
            failures.extend(f"structural:{name}" for name, passed in scores.items() if not passed)
        blocked = bool(failures) and (len(found) != 1 or bool(found[0].get("error")) or oracle is None)
        if blocked:
            for name in ("math_verification", "narration_structure", "method_constraints"):
                metrics[name] = metric(False)
        if result.get("state") == "unsupported":
            metrics["math_verification"] = metric(unsupported=True)
        failures.extend(name for name, value in metrics.items()
                        if value["status"] == "assessed" and value["numerator"] == 0 and name not in failures)
        mode = item.get("mode", manifest.get("execution_mode", "replay"))
        provenance = result.get("provenance", {})
        observed = observation(mode, item.get("observationKind", manifest.get("observationKind")),
                               item.get("input_provenance", manifest.get("input_provenance")),
                               found[0].get("mode") if len(found) == 1 else None,
                               found[0].get("input_provenance", found[0].get("input_rights",
                                   provenance.get("input_provenance"))) if len(found) == 1 else None,
                               provenance, provenance.get("provider_results", []))
        if "execution_mode" in manifest and manifest["execution_mode"] != mode:
            observed["conflicts"].append("manifest_mode_mismatch")
            observed["provenance_conflict"] = True
        if observed["provenance_conflict"]:
            failures.append("provenance_conflict")
            observation_counts["provenance_conflict"] += 1
        kind = observed["observationKind"]
        if kind:
            observation_counts[kind] += 1
        if not observed["provenance_conflict"] and kind in {"authored_live", "representative_live"}:
            live_denominator += 1
            live_totals.update({k: int(v) for k, v in scores.items()})
            live_assessments.append(metrics)
        else:
            synthetic_denominator += 1
        assessments.append(metrics)
        totals.update({k: int(v) for k, v in scores.items()})
        for group in ("variant", "teacher_id", "modality"):
            key = f"{group}:{item.get(group, 'unknown')}"
            breakdowns[key]["denominator"] += 1
            breakdowns[key].update({k: int(v) for k, v in scores.items()})
            grouped_assessments[key].append(metrics)
        row_reports.append({"row_id": item["row_id"], "state": result.get("state", "missing"),
                            "mode": mode, **observed, "metrics": metrics, "structural_metrics": scores, "failures": failures,
                            "human_semantic_review": "pending"})
    denominator = len(expected)

    def summary(counts: Counter, n: int, assessed_rows: list) -> dict:
        structural = {k: {"passed": counts[k], "numerator": counts[k], "denominator": n,
                         "rate": counts[k] / n if n else None, "scope": "structural"}
                      for k in metric_names}
        return {"denominator": n, "metrics": {**{k: v for k, v in structural.items() if k not in METRICS},
                                             **summarize(assessed_rows)}, "structural_metrics": structural}

    extras = sorted(set(by_id) - set(ids))
    return {"schema_version": "harness-evaluation-v1", "expected_count": denominator,
            "observed_rows": len(rows), "missing_count": sum(not by_id.get(i) for i in ids),
            "duplicate_count": sum(len(by_id.get(i, [])) > 1 for i in ids), "unexpected_row_ids": extras,
            "overall": summary(totals, denominator, assessments),
            "structural_aliases": {name: f"structural_metrics.{name}" for name in STRUCTURAL},
            "observation_counts": {k: observation_counts[k] for k in (*OBSERVATIONS, "provenance_conflict")},
            "synthetic_pipeline_validation": {"denominator": synthetic_denominator,
                "scope": "Non-live or conflicting rows do not establish model, OCR or teacher-fit quality."},
            "live_model_performance": summary(live_totals, live_denominator, live_assessments),
            "breakdowns": {k: summary(v, v["denominator"], grouped_assessments[k]) for k, v in sorted(breakdowns.items())},
            "rows": row_reports,
            "human_review_pending": ["natural_language_logic", "real_teacher_fit", "visual_input_interpretation"]}


def evaluate_files(results_path: Path, manifest_path: Path, *, output_path: Path | None = None,
                   data_dir: Path = DATA_DIR) -> dict:
    report = evaluate_rows(read_jsonl(Path(results_path)), read_json(Path(manifest_path)),
                           oracles=read_json(Path(data_dir) / "harness_oracles.json"),
                           profiles=read_json(Path(data_dir) / "teacher_profiles.json"))
    if output_path:
        Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def markdown_report(report: dict) -> str:
    lines = ["# Solution harness evaluation", "", f"Expected rows: {report['expected_count']}; observed rows: {report['observed_rows']}.",
             f"Missing: {report['missing_count']}; duplicate expected rows: {report['duplicate_count']}.", "",
             "Structural aliases are wiring checks, not semantic or teacher-fit quality. Live evidence requires agreeing provenance.", "",
             "| Check | Status | Passed / assessed or planned | Rate |", "| --- | --- | ---: | ---: |"]
    for name, value in report["overall"]["metrics"].items():
        rate = f"{value['rate']:.1%}" if value["rate"] is not None else "n/a"
        lines.append(f"| {name} | {value.get('status', 'structural')} | "
                     f"{value['numerator']} / {value['denominator']} | {rate} |")
    lines += ["", f"Live model performance denominator: {report['live_model_performance']['denominator']}.", "",
              "Human review remains pending for natural language logic, teacher fit, and visual interpretation."]
    return "\n".join(lines) + "\n"
