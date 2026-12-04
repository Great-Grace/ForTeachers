"""Check explanation block structure in live_eval results (spec §4).

Usage: python check_blocks.py results-standard.jsonl [results-lesson.jsonl ...]
Reports per frame: solutions with a document, required blocks present, block order,
and mistake count/categories. Correctness of answers is graded separately by grade.py.
"""
import json
import sys
from collections import Counter
from pathlib import Path

ORDER = {
    "standard": ("concept", "step", "mistake", "answer", "check", "teacher_note"),
    "lesson": ("concept", "step", "mistake", "check", "answer", "teacher_note"),
    "mistakes": ("concept", "step", "mistake", "answer", "check", "teacher_note"),
}
REQUIRED = {"standard": {"concept", "step", "answer"}, "lesson": {"concept", "step", "check", "answer"},
            "mistakes": {"concept", "step", "mistake", "answer", "check"}}


def problems(frame: str, blocks: list[dict]) -> list[str]:
    kinds = [block["kind"] for block in blocks]
    found = []
    missing = REQUIRED[frame] - set(kinds)
    if missing:
        found.append(f"missing {sorted(missing)}")
    ranks = [ORDER[frame].index(kind) if kind in ORDER[frame] else -1 for kind in kinds]
    if -1 in ranks or ranks != sorted(ranks):
        found.append(f"order {kinds}")
    mistakes = [block.get("category") for block in blocks if block["kind"] == "mistake"]
    if frame == "mistakes" and not (2 <= len(mistakes) <= 3 and mistakes.count("arithmetic") <= 1
                                    and any(c != "arithmetic" for c in mistakes)):
        found.append(f"mistakes {mistakes}")
    if frame != "mistakes" and mistakes:
        found.append(f"unexpected mistakes {mistakes}")
    return found


def main(paths: list[str]) -> None:
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
        tally, categories = Counter(), Counter()
        for row in rows:
            frame, solution = row.get("frame", "standard"), row.get("solution") or {}
            blocks = solution.get("document") or []
            if not blocks:
                tally["no_document"] += 1
                continue
            found = problems(frame, blocks)
            tally["ok" if not found else "structure_issue"] += 1
            categories.update(block.get("category") for block in blocks if block["kind"] == "mistake")
            for issue in found:
                print(f"{row['id']:10} {frame:8} {issue}")
        print(f"{path}: {dict(tally)} mistake categories {dict(categories)}")


if __name__ == "__main__":
    main(sys.argv[1:])
