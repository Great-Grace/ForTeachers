"""Offline-first fixture preparation, deterministic replay, and bounded opt-in live runs."""
from __future__ import annotations

import argparse
import copy
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from contracts import GenerationRequest
from dataset_audit import audit_dataset
from evaluation import evaluate_files, markdown_report
from fixtures import DATA_DIR, prepare, read_json, read_jsonl, write_jsonl

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PREPARED = BASE_DIR / "out" / "harness"
LIVE_LEDGER = BASE_DIR / "out" / "harness-live-budget.sqlite3"


def _limit(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("limit must be a positive integer")
    return count


def _budget(value: str) -> int:
    try:
        decimal = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("budget must be a decimal USD amount") from exc
    if not decimal.is_finite() or not Decimal(0) < decimal <= Decimal("0.40"):
        raise argparse.ArgumentTypeError("budget must be greater than zero and at most USD 0.40")
    micro = decimal * 1_000_000
    if micro != micro.to_integral_value():
        raise argparse.ArgumentTypeError("budget supports at most six decimal places")
    return int(micro)


def _run_markdown(row: dict) -> str:
    result = row.get("result", {})
    lines = [f"# Harness run {row['row_id']}", "", f"State: {result.get('state', 'error')}",
             f"Execution mode: {row.get('mode', 'replay')}", ""]
    if row.get("error"):
        lines += [f"Execution error: {row['error']}", ""]
    if result.get("reason"):
        lines += [f"Reason: {result['reason']}", ""]
    path = result.get("selected_path") or {}
    if path:
        lines += [f"Selected path: {path.get('name')}", "", f"Answer: {json.dumps(path.get('final_answer'), ensure_ascii=False)}", ""]
    narration = {s.get("source_step_id"): s.get("explanation", "") for s in result.get("narration", [])}
    for i, step in enumerate(path.get("steps", []), 1):
        lines += [f"{i}. {narration.get(step['id'], step.get('claim', ''))}", f"   Math: `{step.get('math', '')}`", ""]
    lines += ["Local checks:", ""]
    for check in result.get("checks", []):
        lines.append(f"- {check.get('status')}: {check.get('target')} — {check.get('evidence', '')}")
    lines += ["", "Human review is pending for natural language logic and real teacher fit.", ""]
    return "\n".join(lines)


def _validate_live_rows(rows: list[dict], manifest: dict, data_dir: Path) -> None:
    """The first experiment accepts the project-authored fixture inputs only."""
    if manifest.get("input_provenance") != "project_authored":
        raise ValueError("Live runs require project-authored fixture inputs")
    cases = {c["id"]: c for c in read_json(data_dir / "harness_cases.json")}
    expected = {e["row_id"]: e for e in manifest["expected"]}
    asset_root = (Path(manifest["prepared_dir"]) / "assets").resolve()
    for row in rows:
        case = cases.get(expected[row["row_id"]]["case_id"])
        request = row["request"]
        if case is None or case.get("rights") != "project_authored" or row.get("input_rights") != "project_authored":
            raise ValueError("Live input rights are not verified as project-authored")
        if request.get("text") is not None and request["text"] != case["text"]:
            raise ValueError("Live text differs from the authored fixture")
        if request.get("catalog_id") is not None and request["catalog_id"] != case["id"]:
            raise ValueError("Live catalog ID differs from the authored fixture")
        source = request.get("source")
        if source is not None:
            path = Path(source.get("path", "")).resolve()
            if source.get("rights") != "project_authored" or not path.is_relative_to(asset_root) or not path.is_file():
                raise ValueError("Live media must be a prepared project-authored asset")


def run_prepared(prepared_dir: Path, *, output_dir: Path | None = None, live: bool = False,
                 limit: int | None = None, budget_micro_usd: int = 400_000) -> dict:
    from ledger import BudgetLedger
    from pipeline import HarnessPipeline
    from providers import OpenAIResponsesProvider, ReplayProvider
    from store import RunStore

    prepared_dir = Path(prepared_dir).resolve()
    manifest = read_json(prepared_dir / "manifest.json")
    data_dir = Path(manifest.get("data_dir", DATA_DIR)).resolve()
    rows = read_jsonl(prepared_dir / "requests.jsonl")
    expected_map = {e["row_id"]: e for e in manifest["expected"]}
    if len(expected_map) != len(manifest["expected"]) or len({r["row_id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate row IDs in prepared input")
    if set(expected_map) != {r["row_id"] for r in rows}:
        raise ValueError("Prepared requests do not match their expected manifest")
    if live and limit is None:
        limit = 1
    rows = rows[:limit] if limit else rows
    if live:
        _validate_live_rows(rows, manifest, data_dir)
    output_dir = Path(output_dir or prepared_dir / ("live_run" if live else "replay_run")).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if live:
        LIVE_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        ledger = BudgetLedger(LIVE_LEDGER, cap_micro_usd=budget_micro_usd)
        provider = OpenAIResponsesProvider()
    else:
        ledger = None
        provider = ReplayProvider(prepared_dir / "replay_records.jsonl")
    pipeline = HarnessPipeline(data_dir, provider, ledger=ledger,
                               run_store=RunStore(output_dir / "runs.sqlite3"), output_dir=output_dir / "artifacts")
    result_rows = []
    planned = []
    for i, row in enumerate(rows, 1):
        request_values = copy.deepcopy(row["request"])
        mode = "live" if live else "replay"
        request_values["mode"] = mode
        # Distinct mode keys prevent a stored replay result from satisfying a live call.
        request_values["idempotency_key"] = f"{mode}:{row['row_id']}"
        out = {"row_id": row["row_id"], "mode": mode}
        try:
            out["result"] = pipeline.generate(GenerationRequest(**request_values)).to_dict()
        except Exception as exc:  # noqa: BLE001 - catch pipeline/provider failures to keep in denominator
            # Provider and pipeline failures stay in the denominator. Avoid including
            # exception messages that might contain a backend credential or payload.
            out["error"] = type(exc).__name__
            out["result"] = {"state": "execution_error", "human_review_pending": ["natural_language_logic", "real_teacher_fit"]}
        result_rows.append(out)
        expected = copy.deepcopy(expected_map[row["row_id"]])
        expected["mode"] = mode
        expected["direction"] = request_values.get("direction", {})
        expected["domain_id"] = request_values["domain_id"]
        planned.append(expected)
        filename = row["row_id"].replace(":", "__") + ".md"
        run_dir = output_dir / "runs"
        run_dir.mkdir(exist_ok=True)
        (run_dir / filename).write_text(_run_markdown(out), encoding="utf-8")
        # Preserve progress if a later request is interrupted.
        write_jsonl(output_dir / "results.jsonl", result_rows)
    run_manifest = copy.deepcopy(manifest)
    run_manifest.update({"expected": planned, "expected_count": len(planned), "execution_mode": "live" if live else "replay",
                         "prepared_total_count": manifest["expected_count"], "subset_limit": limit})
    (output_dir / "manifest.json").write_text(json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = evaluate_files(output_dir / "results.jsonl", output_dir / "manifest.json",
                            output_path=output_dir / "evaluation.json", data_dir=data_dir)
    (output_dir / "evaluation.md").write_text(markdown_report(report), encoding="utf-8")
    return {"output_dir": str(output_dir), "mode": "live" if live else "replay", "expected_count": len(planned),
            "completed_count": report["overall"]["metrics"]["completed"]["passed"],
            "human_review_pending": report["human_review_pending"]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="Create explicitly synthetic exact-call replay fixtures")
    p.add_argument("--output-dir", type=Path, default=DEFAULT_PREPARED)
    p.add_argument("--data-dir", type=Path, default=DATA_DIR)
    p.add_argument("--include-media", action="store_true", help="Also generate Korean PNG, selectable-text PDF, and scanned PDF inputs")
    r = sub.add_parser("run", help="Run prepared replay requests; live API calls require --live")
    r.add_argument("--prepared-dir", type=Path, default=DEFAULT_PREPARED)
    r.add_argument("--output-dir", type=Path)
    r.add_argument("--limit", type=_limit)
    r.add_argument("--live", action="store_true", help="Explicitly enable live backend calls; default first-trial limit is 1")
    r.add_argument("--budget-usd", type=_budget, default=400_000, help="Global experiment cap, at most 0.40 USD")
    e = sub.add_parser("evaluate", help="Evaluate saved results against a manifest and separate local oracle")
    e.add_argument("--results", type=Path, required=True)
    e.add_argument("--manifest", type=Path, required=True)
    e.add_argument("--data-dir", type=Path, default=DATA_DIR)
    e.add_argument("--output", type=Path)
    a = sub.add_parser("audit", help="Audit local dataset inventory with rights manifest")
    a.add_argument("--dataset-id", choices=["479", "71859", "71716"], required=True)
    a.add_argument("--dataset-root", type=Path)
    a.add_argument("--rights-manifest", type=Path)
    a.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "prepare":
        manifest = prepare(args.output_dir, data_dir=args.data_dir, include_media=args.include_media)
        summary = {"prepared_dir": manifest["prepared_dir"], "expected_count": manifest["expected_count"],
                   "provenance": manifest["fixture_provenance"], "model_output": False}
    elif args.command == "run":
        summary = run_prepared(args.prepared_dir, output_dir=args.output_dir, live=args.live,
                               limit=args.limit, budget_micro_usd=args.budget_usd)
    elif args.command == "audit":
        report = audit_dataset(
            args.dataset_id,
            dataset_root=args.dataset_root,
            rights_manifest=args.rights_manifest,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary = {
            "dataset_id": report["datasetId"],
            "availability": report["availability"],
            "reason": report["reason"],
            "inspected": report["inspected"],
            "record_count": report["record_count"],
            "eligible_for_evaluation": report["eligible_for_evaluation"],
            "output": str(args.output),
        }
    else:
        report = evaluate_files(args.results, args.manifest, output_path=args.output, data_dir=args.data_dir)
        summary = {"expected_count": report["expected_count"], "missing_count": report["missing_count"],
                   "duplicate_count": report["duplicate_count"], "live_model_denominator": report["live_model_performance"]["denominator"]}
        if args.output:
            args.output.with_suffix(".md").write_text(markdown_report(report), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
