"""Load and validate review files exported by the golden review page.

Usage: python load_reviews.py reviews-YYYY-MM-DD.jsonl [SELECTION_JSON]

Each line: {"key": "<case>@<frame>", "R1": 1-4, ..., "R7": 1-4, "verdict": "A"|"B"|"C"|"D", "note": ""}.
The key must be a case@frame of the selection (default selection.json; the quality gate's run-A sample has its own).
Any bad line raises ValueError naming its line number.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
SCORES = tuple(f"R{n}" for n in range(1, 8))
FIELDS = {"key", *SCORES, "verdict", "note"}


def selection_keys(path: Path = HERE / "selection.json") -> set[str]:
    return {f"{s['id']}@{s['frame']}" for s in json.loads(Path(path).read_text())}


def check_row(row: object, keys: set[str]) -> dict:
    if type(row) is not dict:
        raise ValueError("not a JSON object")
    unknown = set(row) - FIELDS
    if unknown:
        raise ValueError(f"unknown fields {sorted(unknown)}")
    if row.get("key") not in keys:
        raise ValueError(f"unknown key {row.get('key')!r}")
    for name in SCORES:
        value = row.get(name)
        if type(value) is not int or not 1 <= value <= 4:
            raise ValueError(f"{name} must be an integer 1..4, got {value!r}")
    if row.get("verdict") not in ("A", "B", "C", "D"):
        raise ValueError(f"verdict must be A, B, C or D, got {row.get('verdict')!r}")
    note = row.get("note", "")
    if type(note) is not str:
        raise ValueError(f"note must be a string, got {note!r}")
    return {"key": row["key"], **{name: row[name] for name in SCORES}, "verdict": row["verdict"], "note": note}


def load_reviews(path: str | Path, keys: set[str] | None = None) -> list[dict]:
    keys = selection_keys() if keys is None else keys
    rows: list[dict] = []
    seen: set[str] = set()
    for number, line in enumerate(Path(path).read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = check_row(json.loads(line), keys)
        except json.JSONDecodeError as error:
            raise ValueError(f"line {number}: invalid JSON ({error.msg})") from error
        except ValueError as error:
            raise ValueError(f"line {number}: {error}") from error
        if row["key"] in seen:
            raise ValueError(f"line {number}: duplicate key {row['key']!r}")
        seen.add(row["key"])
        rows.append(row)
    return rows


def main(path: str, selection: str | None = None) -> int:
    try:
        rows = load_reviews(path, selection_keys(Path(selection)) if selection else None)
    except ValueError as error:
        print(f"{path}: {error}", file=sys.stderr)
        return 1
    verdicts = {v: sum(r["verdict"] == v for r in rows) for v in "ABCD"}
    print(f"{len(rows)} reviews from {path}; verdicts {verdicts}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
