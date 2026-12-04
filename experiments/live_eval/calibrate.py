"""Measure how well the judge (judge.py) agrees with teacher reviews of the same explanations.

Usage:
  python calibrate.py --reviews reviews/a.jsonl reviews/b.jsonl --judge judged.jsonl --out calibration.json

Reviews are teacher grades exported from the review page:
  {"key": "<case>@<frame>", "R1": 1..4, ..., "R7": 1..4, "verdict": "A|B|C|D", "note": ""}
Judge rows are judge.py output lines; their key is derived as `<id>@<frame>`.

Reported (rubric section 4-5): per-item share of scores within +-1, exact verdict
agreement, the verdict confusion matrix, and the number of joined pairs. Fewer than
20 joined pairs is refused (exit 2) so a handful of grades cannot certify the judge.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ITEMS = ("R1", "R2", "R3", "R4", "R5", "R6", "R7")
VERDICTS = ("A", "B", "C", "D")
MIN_PAIRS = 20
PASS_LINE = {"item_within_one": 0.80, "verdict_agreement": 0.70}


class InputError(ValueError):
    pass


def _score(row: dict, item: str, where: str) -> int:
    value = row.get(item)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 4:
        raise InputError(f"{where}: {item} must be an integer 1-4, got {value!r}")
    return value


def _verdict(row: dict, field: str, where: str) -> str:
    value = row.get(field)
    if value not in VERDICTS:
        raise InputError(f"{where}: {field} must be one of A/B/C/D, got {value!r}")
    return value


def load_reviews(paths: list[Path]) -> dict[str, dict]:
    reviews: dict[str, dict] = {}
    for path in paths:
        if not path.is_file():
            raise InputError(f"reviews file not found: {path}")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            where = f"{path}:{number}"
            try:
                row = json.loads(line)
            except json.JSONDecodeError as err:
                raise InputError(f"{where}: not valid JSON ({err.msg})") from err
            if not isinstance(row, dict):
                raise InputError(f"{where}: expected a JSON object")
            key = row.get("key")
            if not isinstance(key, str) or "@" not in key:
                raise InputError(f"{where}: key must look like '<case>@<frame>', got {key!r}")
            scores = {item: _score(row, item, where) for item in ITEMS}
            verdict = _verdict(row, "verdict", where)
            reviews[key] = scores | {"verdict": verdict}
    return reviews


def load_judged(path: Path) -> dict[str, dict]:
    if not path.is_file():
        raise InputError(f"judge file not found: {path}")
    judged: dict[str, dict] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        where = f"{path}:{number}"
        try:
            row = json.loads(line)
        except json.JSONDecodeError as err:
            raise InputError(f"{where}: not valid JSON ({err.msg})") from err
        if not isinstance(row, dict):
            raise InputError(f"{where}: expected a JSON object")
        if "overall" not in row:
            continue  # judge.py writes {"error": ...} rows for failed calls; they are not scores
        case = row.get("id")
        if not isinstance(case, str) or not case:
            raise InputError(f"{where}: id must be a non-empty string, got {case!r}")
        key = f"{case}@{row.get('frame', 'standard')}"
        scores = {item: _score(row, item, where) for item in ITEMS}
        judged[key] = scores | {"verdict": _verdict(row, "overall", where)}
    return judged


def summarise(reviews: dict[str, dict], judged: dict[str, dict]) -> dict:
    keys = sorted(reviews.keys() & judged.keys())
    n = len(keys)
    item_share = {
        item: sum(abs(reviews[k][item] - judged[k][item]) <= 1 for k in keys) / n for item in ITEMS
    }
    agreement = sum(reviews[k]["verdict"] == judged[k]["verdict"] for k in keys) / n
    confusion = {reviewed: dict(Counter(judged[k]["verdict"] for k in keys if reviews[k]["verdict"] == reviewed))
                 for reviewed in VERDICTS}
    within_one = sum(
        abs(reviews[k][item] - judged[k][item]) <= 1 for k in keys for item in ITEMS
    ) / (n * len(ITEMS))
    passed = all(share >= PASS_LINE["item_within_one"] for share in item_share.values()) and (
        agreement >= PASS_LINE["verdict_agreement"]
    )
    return {
        "n_pairs": n,
        "n_reviews": len(reviews),
        "n_judged": len(judged),
        "item_within_one": {item: round(share, 4) for item, share in item_share.items()},
        "min_item_within_one": round(min(item_share.values()), 4),
        "pooled_item_within_one": round(within_one, 4),
        "verdict_agreement": round(agreement, 4),
        "verdict_confusion": confusion,
        "pass_line": PASS_LINE,
        "passed": passed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reviews", required=True, nargs="+", type=Path,
                        help="teacher review jsonl files (keys <case>@<frame>)")
    parser.add_argument("--judge", required=True, type=Path, help="judge.py output jsonl")
    parser.add_argument("--out", required=True, type=Path, help="calibration json to write")
    args = parser.parse_args(argv)

    try:
        reviews = load_reviews(args.reviews)
        judged = load_judged(args.judge)
    except InputError as err:
        print(f"calibrate: {err}", file=sys.stderr)
        return 2

    try:
        report = summarise(reviews, judged)
    except ZeroDivisionError:
        report = None
    if report is None or report["n_pairs"] < MIN_PAIRS:
        joined = 0 if report is None else report["n_pairs"]
        shared = sorted(reviews.keys() & judged.keys())
        print(f"calibrate: only {joined} joined pairs (<case>@<frame> present in both reviews and judge); "
              f"need at least {MIN_PAIRS}. More teacher grades are required before the judge can be trusted.",
              file=sys.stderr)
        if shared:
            print(f"calibrate: joined keys: {', '.join(shared[:5])}"
                  f"{' ...' if len(shared) > 5 else ''}", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"calibrate: n={report['n_pairs']} items="
          f"{report['item_within_one']} verdict_agreement={report['verdict_agreement']} "
          f"passed={report['passed']} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
