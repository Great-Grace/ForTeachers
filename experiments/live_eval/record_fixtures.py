"""Record live evaluation runs into replay fixture jsonl files.

CLI usage:
  python record_fixtures.py --data DIR --results FILE --cases FILE --out FILE.jsonl
  python record_fixtures.py --data D1 --results R1 --data D2 --results R2 --cases FILE --out FILE.jsonl
  python record_fixtures.py --data D2 --results R2 --cases FILE --out FILE.jsonl --append
  python record_fixtures.py --data D2 --results R2 --cases FILE --out FILE.jsonl --replace --retire k1 --retire k2

--replace rewrites an existing file in place: every line stays and keeps its order, a line whose key was recorded again
is swapped for the new record, and only lines marked `superseded` may be swapped (a fresh record never clobbers a good
one). Keys that are not already in the file are never appended. --retire drops a key outright.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

from run_records import runs_by_job as load_runs


def extract_stage_outputs(stage_artifacts: dict) -> dict[str, list[dict]] | None:
    """Pick per stage the highest attempt for extract, crosscheck, explore, narrate.

    Returns None if any required stage in {"extract", "explore", "narrate"} is missing.
    """
    artifacts_by_stage: dict[str, list[tuple[int, dict]]] = collections.defaultdict(list)
    for key, data in stage_artifacts.items():
        parts = key.split(":")
        if len(parts) >= 4:
            stage = parts[1]
            try:
                attempt = int(parts[2])
            except ValueError:
                attempt = 0
            artifacts_by_stage[stage].append((attempt, data))

    if "extract" not in artifacts_by_stage:
        return None

    outputs: dict[str, list[dict]] = {}
    for stage in ("extract", "crosscheck", "explore", "narrate"):
        if stage in artifacts_by_stage:
            artifacts_by_stage[stage].sort(key=lambda x: x[0])
            outputs[stage] = [artifacts_by_stage[stage][-1][1]]
    return outputs


def with_rejected(outputs: dict[str, list[dict]], rejected_dir: Path) -> dict[str, list[dict]]:
    """Rejected attempts come first, in call order, so retries and catalog-to-open fallbacks replay as they ran."""
    if not rejected_dir.is_dir():
        return outputs
    merged = {stage: list(items) for stage, items in outputs.items()}
    found: dict[str, list[tuple[int, dict]]] = collections.defaultdict(list)
    for path in rejected_dir.glob("*-*.json"):
        stage, _, attempt = path.stem.rpartition("-")
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data.get("output"), dict) and attempt.isdigit():
            found[stage].append((int(attempt), data["output"]))
    for stage, items in found.items():
        merged[stage] = [output for _, output in sorted(items, key=lambda item: item[0])] + merged.get(stage, [])
    return merged


def collect_fixtures(
    pairs: list[tuple[Path, Path]],
    cases_file: Path,
    skip: frozenset[str] = frozenset(),
) -> list[dict]:
    cases_data = json.loads(cases_file.read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in cases_data}

    records_by_key: dict[tuple[str, str, str], dict] = {}

    for data_dir, results_file in pairs:
        db_path = data_dir / "runs.sqlite3"
        if not db_path.is_file():
            print(f"Warning: db file not found: {db_path}", file=sys.stderr)
            continue
        if not results_file.is_file():
            print(f"Warning: results file not found: {results_file}", file=sys.stderr)
            continue

        # Prepared drafts (ADR-010) are keyed by worksheet; runs_by_job resolves a job to its worksheet's run
        runs_by_job = load_runs(data_dir)

        results_lines = results_file.read_text(encoding="utf-8").splitlines()
        for line in results_lines:
            line = line.strip()
            if not line:
                continue
            try:
                res_row = json.loads(line)
            except json.JSONDecodeError:
                continue

            if res_row.get("state") not in ("completed", "failed"):
                continue
            key = f"{res_row.get('id')}:{res_row.get('frame', 'standard')}:{res_row.get('audience', 'auto')}"
            if res_row.get("state") == "completed" and key in skip:  # solved under a since-fixed defect
                continue

            case_id = res_row.get("id")
            if not case_id or case_id not in cases:
                continue
            case = cases[case_id]

            job_id = res_row.get("jobId")
            if not job_id or job_id not in runs_by_job:
                continue

            run_result = runs_by_job[job_id]
            stage_artifacts = run_result.get("stage_artifacts") or {}
            outputs = extract_stage_outputs(stage_artifacts)
            if outputs is None:
                continue
            expect = None
            if res_row.get("state") == "failed":
                # Only refusals the current design intends are kept, with the refusal as the expected outcome.
                if run_result.get("failure_code") != "above_audience":
                    continue
                expect = {"state": run_result.get("state"), "failure_code": "above_audience"}
            elif not {"explore", "narrate"} <= set(outputs):
                continue
            run_id = run_result.get("generation_id")
            if run_id:
                outputs = with_rejected(outputs, data_dir / "harness" / "rejected" / run_id)

            frame = res_row.get("frame", "standard")
            audience = res_row.get("audience", "auto")

            record = {
                "id": case_id,
                "frame": frame,
                "audience": audience,
                "text": case["text"],
                "kind": case["kind"],
                "oracle": case["oracle"],
                "outputs": outputs,
            }
            if expect:
                record["expect"] = expect
            records_by_key[(case_id, frame, audience)] = record

    return list(records_by_key.values())


def fixture_key(obj: dict) -> tuple[str, str, str]:
    return (obj["id"], obj.get("frame", "standard"), obj.get("audience", "auto"))


def key_text(key: tuple[str, str, str]) -> str:
    return ":".join(key)


def parse_key(value: str) -> tuple[str, str, str]:
    parts = value.split(":")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"expected id:frame:audience, got {value!r}")
    return (parts[0], parts[1], parts[2])


def replace_in_file(out_file: Path, records: list[dict], retire: frozenset[tuple[str, str, str]]) -> dict[str, list[str]]:
    """Rewrite an existing fixture file in place: same lines, same order, superseded keys swapped, retired keys dropped.

    A record whose key is absent from the file is reported, never appended; a key that is not marked `superseded`
    keeps its recorded line even when a new record exists for it.
    """
    by_key = {fixture_key(record): record for record in records}
    lines: list[str] = []
    replaced: list[str] = []
    refused: list[str] = []
    retired: list[str] = []
    known: set[tuple[str, str, str]] = set()

    for line in out_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        key = fixture_key(obj)
        known.add(key)
        if key in retire:
            retired.append(key_text(key))
            continue
        record = by_key.get(key)
        if record is None:
            lines.append(line)
        elif obj.get("superseded"):
            lines.append(json.dumps(record, ensure_ascii=False))
            replaced.append(key_text(key))
        else:
            lines.append(line)
            refused.append(key_text(key))

    out_file.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return {
        "replaced": replaced,
        "refused": refused,
        "retired": retired,
        "absent": [key_text(key) for key in by_key if key not in known and key not in retire],
        "not_found_retired": [key_text(key) for key in sorted(retire - known)],
    }


def main():
    parser = argparse.ArgumentParser(description="Record live evaluation runs into replay fixture jsonl files.")
    parser.add_argument("--data", nargs="+", action="extend", required=True, help="Data directory containing runs.sqlite3")
    parser.add_argument("--results", nargs="+", action="extend", required=True, help="Results jsonl file")
    parser.add_argument("--cases", required=True, help="Cases json file")
    parser.add_argument("--out", required=True, help="Output fixture jsonl file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--append", action="store_true", help="Append new entries to output file")
    mode.add_argument("--replace", action="store_true",
                      help="Rewrite the existing file in place, swapping only lines marked superseded; never appends")
    parser.add_argument("--retire", action="append", default=[], metavar="ID:FRAME:AUDIENCE",
                        help="Drop this key from the output (repeatable)")
    parser.add_argument("--skip", action="append", default=[], help="id:frame:audience of a completed run recorded under a since-fixed defect")

    args = parser.parse_args()

    if len(args.data) != len(args.results):
        parser.error(f"Number of --data ({len(args.data)}) must match number of --results ({len(args.results)})")

    try:
        retire = frozenset(parse_key(value) for value in args.retire)
    except ValueError as error:
        parser.error(str(error))

    pairs = [(Path(d), Path(r)) for d, r in zip(args.data, args.results)]
    cases_file = Path(args.cases)
    out_file = Path(args.out)

    records = [record for record in collect_fixtures(pairs, cases_file, frozenset(args.skip))
               if fixture_key(record) not in retire]

    out_file.parent.mkdir(parents=True, exist_ok=True)

    if args.replace:
        if not out_file.is_file():
            parser.error(f"--replace needs an existing file to rewrite: {out_file}")
        report = replace_in_file(out_file, records, retire)
        print(f"Replaced {len(report['replaced'])} records in {out_file}: {', '.join(report['replaced']) or '-'}")
        if report["refused"]:
            print(f"Kept {len(report['refused'])} record(s) that are not superseded: {', '.join(report['refused'])}",
                  file=sys.stderr)
        if report["retired"]:
            print(f"Retired {len(report['retired'])}: {', '.join(report['retired'])}")
        if report["not_found_retired"]:
            print(f"Warning: retire key(s) not in the file: {', '.join(report['not_found_retired'])}", file=sys.stderr)
        if report["absent"]:
            print(f"Not in the file, left alone (not appended): {', '.join(report['absent'])}", file=sys.stderr)
    elif args.append and out_file.exists():
        existing_lines = out_file.read_text(encoding="utf-8").splitlines()
        existing_keys = set()
        for line in existing_lines:
            if line.strip():
                try:
                    obj = json.loads(line)
                    existing_keys.add((obj["id"], obj.get("frame", "standard"), obj.get("audience", "auto")))
                except json.JSONDecodeError:
                    pass
        new_records = [r for r in records if (r["id"], r["frame"], r["audience"]) not in existing_keys]
        with out_file.open("a", encoding="utf-8") as f:
            for r in new_records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"Appended {len(new_records)} records to {out_file} (total collected: {len(records)})")
    else:
        with out_file.open("w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"Recorded {len(records)} fixtures to {out_file}")


if __name__ == "__main__":
    main()
