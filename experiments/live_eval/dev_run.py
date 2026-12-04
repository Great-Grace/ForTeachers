"""Run eval cases through the harness with a development model (claude, deepseek, opencode or commandcode), no server.

Usage: python dev_run.py --provider claude|deepseek|opencode|commandcode [--model sonnet] --data DIR --out results.jsonl
       [--cases cases.json] [--frame standard] [--audience case] [--jobs 2] [--method-check] [ids...]

Each completed row carries the server's Solution (what a teacher would see), so judge.py can score it directly.
seconds is measured on a clock that stops while the machine sleeps.

Runs are stored under --data (runs.sqlite3 and harness/rejected) in the layout record_fixtures.py reads,
so a dev run can become replay fixtures. Resumable: id+frame+audience rows already in --out are skipped.
Results are for development and model comparison; they are not production-model measurements.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (ROOT / "experiments/solution_space", ROOT, HERE):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from cli_providers import dev_provider
from contracts import GenerationRequest
from grade import verdict, want_text
from pipeline import HarnessPipeline
from store import RunStore

_lock = threading.Lock()


STARTED = int(time.time())


def run_case(pipeline: HarnessPipeline, case: dict, frame: str, audience: str, tag: str) -> dict:
    direction = {"frame": frame} | ({"audience": audience} if audience != "auto" else {})
    job_id = f"{tag}-{case['id']}-{frame}-{audience}"
    # The key carries this process's start time: the run store would otherwise hand back an earlier run of the same
    # case, a failed one included, instead of calling the model again (results are resumed from the jsonl, not the store)
    request = GenerationRequest(teacher_id="dev_eval", domain_id="kr-middle-high1-v1", text=case["text"],
                                direction=direction, mode="dev", idempotency_key=f"{job_id}:dev:{STARTED}",
                                teacher_policy={"version": 1, "teacher_id": "dev_eval", "rules": []})
    started = time.monotonic()
    result = pipeline.generate(request)
    raw = (result.selected_path or {}).get("final_answer")
    done = result.state == "draft_ready"  # only verified or cross-checked drafts reach teachers
    calls = [{"stage": c.get("stage"), "model": c.get("response_model"), "status": c.get("status"), "error": c.get("error_code"),
              "message": (c.get("error_message") or "")[:200] or None,
              "sec": round((c.get("latency_ms") or 0) / 1000, 1),
              "in": (c.get("usage") or {}).get("input_tokens"), "out": (c.get("usage") or {}).get("output_tokens")}
             for c in (result.provenance or {}).get("provider_results", [])]
    return {"id": case["id"], "frame": frame, "audience": audience, "jobId": job_id,
            # "state" keeps record_fixtures' meaning (completed = a deliverable draft); the answer is graded either way.
            "state": "completed" if done else "failed", "pipeline_state": result.state,
            "failure_code": result.failure_code, "reason": (result.reason or "")[:300], "raw": raw,
            "want": want_text(case), "verdict": verdict(case, raw, done=raw is not None),
            "seconds": round(time.monotonic() - started, 1), "calls": calls,
            "resolved_audience": (result.provenance or {}).get("audience"),
            "step_methods": (result.provenance or {}).get("step_methods"),
            "review_pending": result.human_review_pending,
            "profile": (result.provenance or {}).get("profile"), "solution": server_solution(result, case, frame, audience)}


def server_solution(result, case: dict, frame: str, audience: str) -> dict | None:
    """The Solution the server would store for this result, or None when the server would refuse it."""
    from server.harness import (
        GenerationInput,
        LiveHarness,
        _is_releasable_proof,
        _refuse_unreleasable,
    )
    from server.models import APIError, Problem
    path = result.selected_path
    if path is None:
        return None
    is_proof = _is_releasable_proof(result)
    try:
        _refuse_unreleasable(result, is_proof)
    except APIError:
        return None
    request = GenerationInput(problem=Problem(id="p1", number="1", text=case["text"], confirmed=True),
                              key=result.generation_id, frame=frame, audience=audience)
    checks = LiveHarness._checks(result, path, is_proof)
    return LiveHarness._solution(request, result, path, checks, is_proof).model_dump(mode="json")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", required=True, choices=("claude", "deepseek", "opencode", "commandcode"))
    parser.add_argument("--cap", type=float, default=2.5, help="deepseek only: hard USD cap for this run")
    parser.add_argument("--model")
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cases", default=str(HERE / "cases.json"))
    parser.add_argument("--frame", default="standard", choices=("standard", "lesson", "mistakes"))
    parser.add_argument("--audience", default="case",
                        help="case (each case's audience in cases.json), auto (the extract estimate) or an audience id")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--method-check", action="store_true", help="classify each step's methods against the audience")
    parser.add_argument("--stop-on-quota", action="store_true",
                        help="start no further case once a call is refused for quota (a free tier's block included)")
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()

    extra = {"cap_usd": args.cap} if args.provider == "deepseek" else {}
    provider = dev_provider(args.provider, args.model, timeout=args.timeout, **extra)
    args.data.mkdir(parents=True, exist_ok=True)
    store = RunStore(args.data / "runs.sqlite3")
    pipeline = HarnessPipeline(args.data / "inputs", provider, run_store=store, output_dir=args.data / "harness",
                               method_check=args.method_check)
    rows = [json.loads(line) for line in args.out.read_text().splitlines()] if args.out.exists() else []
    def audience(case: dict) -> str:
        return case["audience"] if args.audience == "case" else args.audience

    done = {(r["id"], r["frame"], r["audience"]) for r in rows}
    cases = [c for c in json.loads(Path(args.cases).read_text())
             if (c["id"], args.frame, audience(c)) not in done and (not args.ids or c["id"] in args.ids)]
    tag = f"{args.provider}-{provider.model}"

    stopped = threading.Event()

    def one(case: dict) -> None:
        if stopped.is_set():
            return
        try:
            row = run_case(pipeline, case, args.frame, audience(case), tag)
        except Exception as exc:  # noqa: BLE001 - one case's crash is recorded, the batch goes on
            row = {"id": case["id"], "frame": args.frame, "audience": audience(case), "state": "crashed",
                   "verdict": "no_output", "reason": f"{type(exc).__name__}: {exc}"[:300]}
        if args.stop_on_quota and any(call.get("error") == "quota" for call in row.get("calls", [])):
            # Not written, so a resumed run retries it; no further case starts while the quota refuses calls
            stopped.set()
            print(row["id"], "quota: stopping the batch", flush=True)
            return
        with _lock, args.out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(row["id"], row["state"], row.get("verdict"), row.get("failure_code"), row.get("seconds"), flush=True)

    try:
        with ThreadPoolExecutor(max(1, args.jobs)) as pool:
            list(pool.map(one, cases))
    finally:
        store.close()
        if hasattr(provider, "spent"):
            print(f"spent (peak prices) ${provider.spent:.4f} of cap ${provider.cap}", flush=True)
    if stopped.is_set():
        sys.exit(3)  # stopped on quota: a calling script should not start its next batch


if __name__ == "__main__":
    main()
