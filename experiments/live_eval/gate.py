"""Decide the quality gate from measured files, not from reading reports.

Usage:
  python gate.py --results run-a.jsonl run-b.jsonl --grade graded-a.json graded-b.json \
      --judge judged.jsonl --calibration calibration.json --verify-log verify.log \
      [--quality-run run-a.jsonl] [--grades reviews.jsonl [--sample sample.txt]] \
      [--hwpx-check report.md] [--out gate.json]

Criteria (one line each: PASS / FAIL / GAP and a number):
  (a) wrong answers across every result file AND the graded rows, naming the offending
      ids; --grade only adds information. grade.py writes ONE row per OUT line and
      carries neither frame nor audience, so coverage is counted per case id: a case
      that appears in N result rows needs at least N graded rows, and the id sets must
      match both ways. A results file that puts one id in more than one frame is
      refused (exit 2) unless the graded rows for that id carry an explicit "frame",
      because a frame-less row cannot be attributed. A repeated --results or --grade
      path is refused (exit 2) so rows are never counted twice. Rows with
      "seconds": 0 are stored-run replays, not live measurements, and FAIL (a)
      naming their ids.
      Without --grade every completed result unit must carry an embedded verdict; a
      completed unit without one FAILs (a) naming it, exactly like a result id missing
      from --grade - incomplete grading is a finding, not unreadable input (exit 2).
      A unit whose verdict is WRONG or BAD_answered FAILs (a) as well.
  (b) verify receipt whose last line is "ALL CHECKS PASSED" (optionally followed by an
      "EXIT=0" line, the project's nohup convention);
  (c) explanation quality, measured on ONE named run (--quality-run, default the first
      --results file) and, when the judge is not calibrated, on a teacher-graded
      SAMPLE of that run. The (c) line names the run file it measured.
        - calibrated judge: D = 0 and C <= 5% of the named run's completed units;
        - teacher grades: D = 0 and C <= 10% of the sample. The sample is the set of
          keys recorded with the grades (or --sample <ids file>); it needs at least 20
          items, every item must be a completed unit of the named run, and every
          sample item must have a grade.
      The unit is one completed result case as run.py writes it - id, frame and
      audience - and a teacher review names id@frame. EVERY completed unit of the
      named run counts, whatever its grade verdict: judge.py judges exactly those rows
      (proof_done and MANUAL explanations included), so a judge D on a proof case
      fails (c) and a sample may hold proof or MANUAL explanations like any other.
      The denominator is never narrowed by the verdicts or by a partial grade file.
      Rows whose exact unit belongs to another result file are ignored (the plan
      measures (c) on one run); rows for a case id absent from every results file still
      FAIL, as does an id split on '@' to cover another case. Every unit of the named
      run needs a usable verdict ("judged N of M"); error rows count as uncovered.
      Duplicate judge rows or teacher keys exit 2. With neither input the criterion
      FAILs.
  (d) HWPX user check: the report must be the Hancom checklist (per-.hwpx sections of
      item rows with "[ ] 통과 / [ ] 실패" slots) and must cover all six packet files
      (3 frames x 2 editions). Unrecognizable -> exit 2; any file section missing, any
      failed or unmarked item, or any mark that is not an explicit pass token
      (x/X/v/V/✓/o/O) -> FAIL; all items explicitly passed -> PASS. GAP when no
      report was supplied ("no user Hancom result", a recorded decision).
  The typed-table reader for --grade accepts grade.py's printed rows and its summary
  lines; any other non-blank line is a refusal (exit 2), never silently skipped.

Exit codes: 0 = every criterion PASS or GAP, 1 = at least one FAIL,
2 = bad input (missing/malformed file, unknown verdict, non-numeric score,
unparsable grade line, a repeated --results/--grade path, a results file mixing frames
for one id without framed grades).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ITEMS = ("R1", "R2", "R3", "R4", "R5", "R6", "R7")
LETTERS = ("A", "B", "C", "D")
GRADE_VERDICTS = {"correct", "WRONG", "MANUAL", "no_output", "OK_refused", "BAD_answered", "proof_done"}
WRONG_VERDICTS = {"WRONG", "BAD_answered"}
# Verdicts that put a case outside automatic grading: MANUAL means the answer could
# not be compared, proof_done means a person reads the proof, and OK_refused is the
# right refusal rather than an explanation. Such a case is not a released unit.
EXCLUDED_VERDICTS = {"MANUAL", "proof_done", "OK_refused"}
DEFAULT_FRAME = "standard"
DEFAULT_AUDIENCE = "auto"
SLOT = re.compile(r"\[([^\]]*)\]\s*통과\s*/\s*\[([^\]]*)\]\s*실패")
FILE_HEADING = re.compile(r"([\w.-]+\.hwpx)")
# The Hancom packet is 3 frames x 2 editions; names from its checklist.md.
EXPECTED_HWPX = ("standard-student.hwpx", "standard-teacher.hwpx",
                 "lesson-student.hwpx", "lesson-teacher.hwpx",
                 "mistakes-student.hwpx", "mistakes-teacher.hwpx")
# Only an explicit pass token marks an item passed; any other non-blank cell is not a
# pass (e.g. "[아니오] 통과" must not be read as consent).
PASS_TOKENS = {"x", "X", "v", "V", "✓", "o", "O"}
MIN_SAMPLE = 20
VERIFY_PASS = "ALL CHECKS PASSED"
EXIT_LINE = re.compile(r"(?:[A-Za-z_]+_)?EXIT=0")
# Summary lines grade.py prints after the data rows.
GRADE_SUMMARY = ("verdicts ", "levels ", "WRONG by level", "latex missing steps")
GRADE_COUNTER = re.compile(r"^ {2}.+ +\{.*\}\s*$")


class InputError(ValueError):
    """A file the gate was given cannot be trusted; exits 2."""


def _jsonl(path: Path) -> list[tuple[int, dict]]:
    if not path.is_file():
        raise InputError(f"{path}: file not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InputError(f"{path}: cannot read ({error})") from error
    rows: list[tuple[int, dict]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise InputError(f"{path}:{number}: not valid JSON ({error.msg})") from error
        if not isinstance(row, dict):
            raise InputError(f"{path}:{number}: expected a JSON object")
        rows.append((number, row))
    return rows


def _check_scores(row: dict, where: str) -> None:
    for item in ITEMS:
        value = row.get(item)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 4:
            raise InputError(f"{where}: {item} must be an integer 1-4, got {value!r}")


def _check_letter(row: dict, field: str, where: str) -> str:
    value = row.get(field)
    if value not in LETTERS:
        raise InputError(f"{where}: {field} must be one of A/B/C/D, got {value!r}")
    return value


def _field(row: dict, name: str, default: str, where: str) -> str:
    value = row.get(name, default)
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{where}: {name} must be a non-empty string, got {value!r}")
    return value


def _unit_key(unit: tuple[str, ...]) -> str:
    """Display a unit: case@frame, plus [audience] when the run named one."""
    suffix = f"[{unit[2]}]" if len(unit) == 3 and unit[2] != DEFAULT_AUDIENCE else ""
    return f"{unit[0]}@{unit[1]}{suffix}"


def load_results(path: Path) -> list[dict]:
    rows: list[dict] = []
    for number, row in _jsonl(path):
        if "verdict" in row and row["verdict"] not in GRADE_VERDICTS:
            raise InputError(f"{path}:{number}: unknown verdict {row['verdict']!r}")
        rows.append(row)
    return rows


def load_judge(path: Path) -> tuple[list[dict], int]:
    judged: list[dict] = []
    errors = 0
    seen: dict[tuple[str, str, str], int] = {}
    for number, row in _jsonl(path):
        where = f"{path}:{number}"
        if "error" in row:
            errors += 1
            continue
        if "overall" not in row:
            raise InputError(f"{where}: missing overall (judge rows need overall or error)")
        letter = _check_letter(row, "overall", where)
        _check_scores(row, where)
        case = row.get("id")
        if not isinstance(case, str) or not case:
            raise InputError(f"{where}: id must be a non-empty string, got {case!r}")
        frame = _field(row, "frame", DEFAULT_FRAME, where)
        audience = _field(row, "audience", DEFAULT_AUDIENCE, where)
        unit = (case, frame, audience)
        if unit in seen:
            raise InputError(f"{where}: duplicate judge row for {_unit_key(unit)} "
                             f"(first at line {seen[unit]})")
        seen[unit] = number
        judged.append({"id": case, "frame": frame, "audience": audience,
                       "key": _unit_key(unit), "verdict": letter})
    return judged, errors


def load_grades(path: Path) -> list[dict]:
    rows: list[dict] = []
    seen: dict[tuple[str, str], int] = {}
    for number, row in _jsonl(path):
        where = f"{path}:{number}"
        key = row.get("key")
        if not isinstance(key, str) or "@" not in key:
            raise InputError(f"{where}: key must look like '<case>@<frame>', got {key!r}")
        case, _, frame = key.rpartition("@")
        if not case or not frame:
            raise InputError(f"{where}: key must look like '<case>@<frame>', got {key!r}")
        _check_scores(row, where)
        letter = _check_letter(row, "verdict", where)
        unit = (case, frame)
        if unit in seen:
            raise InputError(f"{where}: duplicate key {key!r} (first at line {seen[unit]})")
        seen[unit] = number
        rows.append({"id": case, "frame": frame, "key": key, "verdict": letter})
    return rows


def load_calibration(path: Path) -> dict:
    if not path.is_file():
        raise InputError(f"{path}: file not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InputError(f"{path}: cannot read ({error})") from error
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise InputError(f"{path}:{error.lineno}: not valid JSON ({error.msg})") from error
    if not isinstance(data, dict):
        raise InputError(f"{path}:1: expected a JSON object")
    if not isinstance(data.get("passed"), bool):
        raise InputError(f"{path}:1: passed must be true or false")
    return data


def _grade_rows(data: object, path: Path) -> list[dict]:
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        if isinstance(data.get("rows"), list):
            rows = data["rows"]
        elif isinstance(data.get("results"), list):
            rows = data["results"]
        elif "verdict" in data:
            rows = [data]
        else:
            raise InputError(f"{path}:1: expected graded rows (a list or {{'rows': [...]}})")
    else:
        raise InputError(f"{path}:1: expected a JSON list of graded rows")
    checked: list[dict] = []
    for index, row in enumerate(rows, start=1):
        where = f"{path}:{index}"
        if not isinstance(row, dict):
            raise InputError(f"{where}: expected a JSON object")
        verdict = row.get("verdict")
        if verdict not in GRADE_VERDICTS:
            raise InputError(f"{where}: unknown verdict {verdict!r} (expected one of {sorted(GRADE_VERDICTS)})")
        case = row.get("id")
        if not isinstance(case, str) or not case:
            raise InputError(f"{where}: id must be a non-empty string, got {case!r}")
        entry = {"id": case, "verdict": verdict}
        # grade.py writes no frame; a hand-made row may carry one to disambiguate.
        frame = row.get("frame")
        if frame is not None:
            if not isinstance(frame, str) or not frame:
                raise InputError(f"{where}: frame must be a non-empty string, got {frame!r}")
            entry["frame"] = frame
        checked.append(entry)
    return checked


def load_grade(path: Path) -> list[dict]:
    """Accept grade.py's graded JSON array, a JSONL of graded rows, or its printed table."""
    if not path.is_file():
        raise InputError(f"{path}: file not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InputError(f"{path}: cannot read ({error})") from error
    try:
        return _grade_rows(json.loads(text), path)
    except json.JSONDecodeError:
        pass
    rows: list[dict] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if line.lstrip().startswith("{"):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise InputError(f"{path}:{number}: not valid JSON ({error.msg})") from error
            rows.extend(_grade_rows(row if isinstance(row, dict) else [row], Path(f"{path}:{number}")))
            continue
        tokens = line.split()
        if len(tokens) >= 4 and tokens[3] in GRADE_VERDICTS:
            rows.append({"id": tokens[0], "verdict": tokens[3]})
            continue
        if line.startswith(GRADE_SUMMARY) or GRADE_COUNTER.match(line):
            continue
        # Never silently skip a table line: a WRONG row with a spaced subject would
        # otherwise vanish behind a correct row for the same id.
        raise InputError(f"{path}:{number}: unparsable grade line {line.strip()!r}")
    if not rows:
        raise InputError(f"{path}: no graded rows found")
    return rows


def _grade_key(value: object, where: str) -> tuple[str, str]:
    if not isinstance(value, str) or "@" not in value:
        raise InputError(f"{where}: key must look like '<case>@<frame>', got {value!r}")
    case, _, frame = value.rpartition("@")
    if not case or not frame:
        raise InputError(f"{where}: key must look like '<case>@<frame>', got {value!r}")
    return case, frame


def load_sample(path: Path) -> list[tuple[str, str]]:
    """The graded sample: a JSON list of keys or one '<case>@<frame>' key per line."""
    if not path.is_file():
        raise InputError(f"{path}: file not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InputError(f"{path}: cannot read ({error})") from error
    stripped = text.strip()
    keys: list[tuple[str, str]] = []
    if stripped.startswith("["):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as error:
            raise InputError(f"{path}:{error.lineno}: not valid JSON ({error.msg})") from error
        if not isinstance(data, list):
            raise InputError(f"{path}:1: expected a JSON list of keys")
        for index, entry in enumerate(data, start=1):
            value = entry.get("key") if isinstance(entry, dict) else entry
            keys.append(_grade_key(value, f"{path}:{index}"))
    else:
        for number, line in enumerate(text.splitlines(), start=1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            keys.append(_grade_key(line.strip(), f"{path}:{number}"))
    if not keys:
        raise InputError(f"{path}: no sample keys found")
    if len(set(keys)) != len(keys):
        raise InputError(f"{path}: duplicate sample key")
    return keys


def load_grades_all(paths: list[Path]) -> list[dict] | None:
    """grade.py writes one graded file per OUT, so several --grade files are normal."""
    if not paths:
        return None
    rows: list[dict] = []
    for path in paths:
        rows.extend(load_grade(path))
    return rows


def check_grade_coverage(results: list[list[dict]], paths: list[Path],
                         graded: list[dict] | None) -> None:
    """Refuse a results file that mixes frames for one id without framed grades.

    grade.py writes one row per OUT line and no frame, so a frame-less row cannot be
    attributed to one of several frames. Counting rows per id still proves that every
    result row was graded, which is the check criterion (a) applies.
    """
    if graded is None:
        return
    framed = {(row["id"], row["frame"]) for row in graded if row.get("frame")}
    for path, rows_in_file in zip(paths, results):
        frames: dict[str, set[str]] = {}
        for row in rows_in_file:
            # Only rows that state a frame can mix frames; run.py's bare error row
            # {"id", "error"} does not, and defaulting it would refuse real output.
            case, frame = row.get("id"), row.get("frame")
            if isinstance(case, str) and case and isinstance(frame, str) and frame:
                frames.setdefault(case, set()).add(frame)
        for case, seen in frames.items():
            if len(seen) < 2:
                continue
            if not seen <= {frame for graded_id, frame in framed if graded_id == case}:
                raise InputError(
                    f"{path}: mixes frames for {case} ({', '.join(sorted(seen))}) "
                    f"but its grade rows carry no frame")


def load_hwpx(path: Path) -> list[dict]:
    """Parse the Hancom checklist: one dict per item row with state passed/failed/unresolved."""
    if not path.is_file():
        raise InputError(f"{path}: file not found")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InputError(f"{path}: cannot read ({error})") from error
    items: list[dict] = []
    sections: dict[str, int] = {}
    current: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        heading = re.match(r"^#{1,6}\s", line)
        if heading:
            match = FILE_HEADING.search(line)
            current = match.group(1) if match else None
            if current:
                sections.setdefault(current, 0)
            continue
        slot = SLOT.search(line)
        if not slot:
            continue
        if current is None:
            raise InputError(f"{path}:{number}: checklist item outside any '## <file>.hwpx' section")
        passed_mark, failed_mark = slot.group(1).strip(), slot.group(2).strip()
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if failed_mark:
            state = "failed"
        elif passed_mark in PASS_TOKENS:
            state = "passed"
        else:
            # "[아니오] 통과" or any other non-token text is not consent.
            state = "unresolved" if not passed_mark else "failed"
        items.append({"file": current, "item": f"{current}#{cells[0] or number}", "state": state})
        sections[current] += 1
    if not items:
        raise InputError(f"{path}: not a Hancom checklist (no per-file items with '통과 / 실패' slots)")
    empty = [name for name, count in sections.items() if count == 0]
    if empty:
        raise InputError(f"{path}: no checklist items under {', '.join(empty)}")
    return items


def _pct(count: int, total: int) -> str:
    return f"{100 * count / total:.2f}%" if total else "0.00%"


def _criterion(key: str, name: str, status: str, number: int, detail: str) -> dict:
    return {
        "id": key,
        "name": name,
        "status": status,
        "number": number,
        "detail": detail,
        "line": f"({key}) {name}: {status} {number} ({detail})",
    }


def _embedded(results: list[list[dict]]) -> list[dict]:
    return [row for rows_in_file in results for row in rows_in_file if "verdict" in row]


def _unit_of(row: dict) -> tuple[str, str, str] | None:
    """The (id, frame, audience) a result row names, defaulted exactly as judge.py does."""
    case = row.get("id")
    if not isinstance(case, str) or not case:
        return None
    frame = row.get("frame")
    audience = row.get("audience")
    return (case,
            frame if isinstance(frame, str) and frame else DEFAULT_FRAME,
            audience if isinstance(audience, str) and audience else DEFAULT_AUDIENCE)


def _result_units(results: list[list[dict]]) -> list[dict]:
    """One unit per completed result case, in file order."""
    units: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for rows_in_file in results:
        for row in rows_in_file:
            unit = _unit_of(row)
            if unit is None or row.get("state") != "completed" or unit in seen:
                continue
            seen.add(unit)
            units.append({"id": unit[0], "frame": unit[1], "audience": unit[2]})
    return units


def _excluded_units(results: list[list[dict]], graded: list[dict] | None) -> set[tuple[str, str, str]]:
    """Units automatic grading cannot score: MANUAL, proof_done, OK_refused.

    grade.py scores a case id, so its exclusion covers every audience of that id;
    embedded verdicts exclude one unit each.
    """
    known = {(unit["id"], unit["frame"], unit["audience"]) for unit in _result_units(results)}
    if graded is not None:
        excluded_ids = {row["id"] for row in graded if row["verdict"] in EXCLUDED_VERDICTS}
        # One scoreable row for an id keeps it released; only an id whose every graded
        # row is excluded drops out.
        excluded_ids -= {row["id"] for row in graded if row["verdict"] not in EXCLUDED_VERDICTS}
        return {unit for unit in known if unit[0] in excluded_ids}
    verdicts_by_unit: dict[tuple[str, str, str], set[str]] = {}
    for row in _embedded(results):
        unit = _unit_of(row)
        if unit is not None:
            verdicts_by_unit.setdefault(unit, set()).add(row["verdict"])
    return {unit for unit, verdicts in verdicts_by_unit.items() if verdicts <= EXCLUDED_VERDICTS}


def _released_units(results: list[list[dict]], graded: list[dict] | None) -> list[dict]:
    """One unit per completed result case - always the whole released set.

    run.py records frame and audience on every result row, and judge.py resumes and
    writes its rows by (id, frame, audience), so that triple is the unit both agree
    on. Teacher reviews name only id@frame, so they collapse audiences when matching.

    The released set is read from the results and is never narrowed by the verdicts:
    taking it from the "correct" rows would let a partly graded file judge only the
    cases it happened to grade. Only a case that automatic grading cannot score drops
    out (EXCLUDED_VERDICTS).
    """
    excluded = _excluded_units(results, graded)
    return [unit for unit in _result_units(results)
            if (unit["id"], unit["frame"], unit["audience"]) not in excluded]


def _names(ids: list[str], limit: int = 20) -> str:
    shown = ", ".join(ids[:limit])
    return shown + (f", ... and {len(ids) - limit} more" if len(ids) > limit else "")


def criterion_wrong(results: list[list[dict]], graded: list[dict] | None) -> dict:
    embedded = _embedded(results)
    if graded is None and not embedded:
        return _criterion("a", "wrong answers", "FAIL", 0,
                          "no grade output: pass --grade or embed verdicts in the results")
    rows = embedded + (graded or [])
    source = (f"graded {len(graded)} rows + {len(embedded)} verdicts embedded in results"
              if graded is not None else f"{len(embedded)} verdicts embedded in results")
    wrong = sorted({row["id"] for row in rows if row["verdict"] in WRONG_VERDICTS})
    no_output = sum(row["verdict"] == "no_output" for row in rows)
    files = len(results)
    coverage = f"{source} across {files} result file{'s' if files != 1 else ''}; no_output {no_output}"
    missing: list[str] = []
    extra: list[str] = []
    under: list[str] = []
    ungraded: list[str] = []
    result_counts: dict[str, int] = {}
    for rows_in_file in results:
        for row in rows_in_file:
            if isinstance(row.get("id"), str) and row["id"]:
                result_counts[row["id"]] = result_counts.get(row["id"], 0) + 1
    replays = sorted({_unit_key(unit) for rows_in_file in results for row in rows_in_file
                      for unit in [_unit_of(row)]
                      if unit is not None and not isinstance(row.get("seconds"), bool)
                      and isinstance(row.get("seconds"), (int, float))
                      and row["seconds"] == 0})
    if graded is not None:
        result_ids = set(result_counts)
        graded_ids = {row["id"] for row in graded}
        missing = sorted(result_ids - graded_ids)
        extra = sorted(graded_ids - result_ids)
        graded_counts: dict[str, int] = {}
        for row in graded:
            graded_counts[row["id"]] = graded_counts.get(row["id"], 0) + 1
        under = [f"{case} ({graded_counts.get(case, 0)} of {result_counts[case]})"
                 for case in sorted(result_ids)
                 if graded_counts.get(case, 0) < result_counts[case]]
    else:
        # Embedded verdicts are the only grading here: every completed unit needs one.
        released = list(dict.fromkeys((unit["id"], unit["frame"], unit["audience"])
                                      for unit in _released_units(results, None)))
        annotated = {_unit_of(row) for row in embedded}
        ungraded = [_unit_key(unit) for unit in released if unit not in annotated]
    if not rows:
        return _criterion("a", "wrong answers", "FAIL", 0, f"no graded rows ({coverage})")
    problems = ([f"wrong ids: {_names(wrong)}"] if wrong else [])
    problems += [f"result ids missing from grading: {_names(missing)}"] if missing else []
    problems += [f"graded ids absent from results: {_names(extra)}"] if extra else []
    problems += ([f"result rows without a grade: {_names(under)}"] if under else [])
    problems += ([f"stored-run replay rows (seconds 0): {_names(replays)}"] if replays else [])
    problems += ([f"completed units without an embedded verdict: {_names(ungraded)}"]
                 if ungraded else [])
    if problems:
        return _criterion("a", "wrong answers", "FAIL",
                          len(wrong) + len(missing) + len(extra) + len(under) + len(replays) + len(ungraded),
                          f"{'; '.join(problems)}; {coverage}")
    return _criterion("a", "wrong answers", "PASS", 0, coverage)


def criterion_verify(path: Path | None) -> dict:
    if path is None:
        return _criterion("b", "verify receipt", "FAIL", 0, "no --verify-log: the receipt is missing")
    if not path.is_file():
        return _criterion("b", "verify receipt", "FAIL", 0, f"verify log missing: {path}")
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, UnicodeError) as error:
        return _criterion("b", "verify receipt", "FAIL", 0, f"verify log unreadable ({error}): {path}")
    last = lines[-1] if lines else ""
    if last == VERIFY_PASS:
        return _criterion("b", "verify receipt", "PASS", 1, f'last line "{VERIFY_PASS}" ({path})')
    if (len(lines) >= 2 and lines[-2] == VERIFY_PASS and EXIT_LINE.fullmatch(last)):
        return _criterion("b", "verify receipt", "PASS", 1,
                          f'"{VERIFY_PASS}" followed by {last!r} ({path})')
    return _criterion("b", "verify receipt", "FAIL", 0,
                      f'last line is {last!r}, not "{VERIFY_PASS}" ({path})')


def criterion_quality(judged: list[dict], judge_errors: int, calibration: dict | None,
                      grades: list[dict] | None, sample: list[tuple[str, str]] | None,
                      units: list[dict], other_units: set[tuple[str, str, str]],
                      run_label: str) -> dict:
    name = "explanation quality"
    if calibration is not None and calibration["passed"]:
        return _quality_calibrated(name, judged, judge_errors, units, other_units, run_label)
    if grades is None:
        reason = ("calibration did not pass and no --grades was given" if calibration is not None
                  else "no --calibration and no --grades were given")
        return _criterion("c", name, "FAIL", 0,
                          f"quality bar was never measured: {reason}")
    return _quality_grades(name, grades, sample, units, run_label)


def _quality_calibrated(name: str, judged: list[dict], judge_errors: int,
                        units_in: list[dict], other_units: set[tuple[str, str, str]],
                        run_label: str) -> dict:
    name = f"{name} (calibrated judge)"
    # Every completed unit of the named run counts, proof_done and MANUAL included:
    # judge.py judges exactly these rows, and the plan says run A judge D = 0.
    units = list(dict.fromkeys((unit["id"], unit["frame"], unit["audience"]) for unit in units_in))
    released_set = set(units)
    matched: list[dict] = []
    unknown: list[dict] = []
    for row in judged:
        unit = (row["id"], row["frame"], row["audience"])
        if unit in released_set:
            matched.append(row)
        elif unit in other_units:
            # The plan measures (c) on one run; other runs' rows are ignored, not failures.
            continue
        else:
            unknown.append(row)

    total = len(units)
    c_count = sum(row["verdict"] == "C" for row in matched)
    d_count = sum(row["verdict"] == "D" for row in matched)
    # limit is the percentage: C passes only when c_count * (100/limit) <= total.
    c_ids = [row["key"] for row in matched if row["verdict"] == "C"]
    d_ids = [row["key"] for row in matched if row["verdict"] == "D"]
    covered = {(row["id"], row["frame"], row["audience"]) for row in matched}
    uncovered = [unit for unit in units if unit not in covered]
    detail = (f"run {run_label}: D {_pct(d_count, total)} ({d_count}/{total}), "
              f"C {_pct(c_count, total)} ({c_count}/{total}); limits D=0, C<=5%; "
              f"judged {total - len(uncovered)} of {total}")
    if judge_errors:
        detail += f"; {judge_errors} judge call errors skipped"
    over = c_count * 20 > total
    if total == 0:
        outside = f"; outside results: {_names([row['key'] for row in unknown])}" if unknown else ""
        return _criterion("c", name, "FAIL", len(unknown), f"{detail}; no completed cases to judge{outside}")
    if d_count or over or uncovered or unknown:
        offenders = ([f"D: {', '.join(d_ids)}"] if d_count else []) + ([f"C: {', '.join(c_ids)}"] if over else [])
        offenders += [f"uncovered: {_names([_unit_key(unit) for unit in uncovered])}"] if uncovered else []
        offenders += [f"outside results: {_names([row['key'] for row in unknown])}"] if unknown else []
        return _criterion("c", name, "FAIL", d_count + c_count + len(uncovered) + len(unknown),
                          f"{detail}; offending ids - {'; '.join(offenders)}")
    return _criterion("c", name, "PASS", 0, detail)


def _quality_grades(name: str, grades: list[dict], sample: list[tuple[str, str]] | None,
                    units: list[dict], run_label: str) -> dict:
    """D = 0 and C <= 10% of the teacher-graded SAMPLE of the named run."""
    name = f"{name} (teacher grades)"
    # Completed units, proof_done/MANUAL included: every completed row is an
    # explanation a teacher may be shown.
    run_keys = list(dict.fromkeys((unit["id"], unit["frame"]) for unit in units))
    run_key_set = set(run_keys)
    if sample is not None:
        sample_keys = list(dict.fromkeys(sample))
    else:
        # The grades file is the sample record: its keys define the denominator, and
        # any key outside the named run is a finding.
        sample_keys = list(dict.fromkeys((row["id"], row["frame"]) for row in grades))
    sample_set = set(sample_keys)
    covered = {(row["id"], row["frame"]) for row in grades}
    in_run = [key for key in sample_keys if key in run_key_set]
    outside = [key for key in sample_keys if key not in run_key_set]
    graded_in_sample = [row for row in grades if (row["id"], row["frame"]) in sample_set]
    graded_outside = [row for row in grades if (row["id"], row["frame"]) not in sample_set]
    uncovered = [key for key in in_run if key not in covered]

    total = len(in_run)
    c_count = sum(row["verdict"] == "C" for row in graded_in_sample)
    d_count = sum(row["verdict"] == "D" for row in graded_in_sample)
    c_keys = [row["key"] for row in graded_in_sample if row["verdict"] == "C"]
    d_keys = [row["key"] for row in graded_in_sample if row["verdict"] == "D"]
    over = c_count * 10 > total
    detail = (f"run {run_label}: D {_pct(d_count, total)} ({d_count}/{total}), "
              f"C {_pct(c_count, total)} ({c_count}/{total}); limits D=0, C<=10%; "
              f"sample {total} item{'s' if total != 1 else ''}, graded {len(graded_in_sample)}")
    small = max(0, MIN_SAMPLE - total)
    if not (d_count or over or uncovered or outside or graded_outside or small):
        return _criterion("c", name, "PASS", 0, detail)
    offenders = ([f"D: {', '.join(d_keys)}"] if d_count else []) + ([f"C: {', '.join(c_keys)}"] if over else [])
    offenders += [f"uncovered: {_names([f'{case}@{frame}' for case, frame in uncovered])}"] if uncovered else []
    offenders += [f"sample ids outside the run: {_names([f'{case}@{frame}' for case, frame in outside])}"] if outside else []
    offenders += [f"grades outside the sample: {_names([row['key'] for row in graded_outside])}"] if graded_outside else []
    offenders += [f"sample has {total} items, need at least {MIN_SAMPLE}"] if small else []
    return _criterion("c", name, "FAIL",
                      d_count + c_count + len(uncovered) + len(outside) + len(graded_outside) + small,
                      f"{detail}; offending ids - {'; '.join(offenders)}")


def criterion_hwpx(path: Path | None, items: list[dict] | None) -> dict:
    if path is None or items is None:
        return _criterion("d", "HWPX user check", "GAP", 0, "no user Hancom result")
    present = {item["file"] for item in items}
    missing = [name for name in EXPECTED_HWPX if name not in present]
    bad = [item for item in items if item["state"] != "passed"]
    if missing or bad:
        parts: list[str] = []
        if missing:
            parts.append(f"missing file sections: {', '.join(missing)}")
        if bad:
            parts.append("not marked passed: "
                         + _names([f"{item['item']} ({item['state']})" for item in bad]))
        return _criterion("d", "HWPX user check", "FAIL", len(missing) + len(bad),
                          f"{' ; '.join(parts)} in {path}")
    files = len(present)
    return _criterion("d", "HWPX user check", "PASS", 0,
                      f"{path}: all {len(items)} items across {files} files marked passed")


def _check_unique(paths: list[Path], flag: str) -> None:
    """A repeated input path would double-count rows; refuse it instead."""
    seen: dict[Path, int] = {}
    for index, path in enumerate(paths):
        key = path.resolve()
        if key in seen:
            raise InputError(f"{flag} {path} given more than once")
        seen[key] = index


def _run_index(results_paths: list[Path], quality_run: Path | None) -> int:
    if quality_run is None:
        return 0
    wanted = quality_run.resolve()
    for index, path in enumerate(results_paths):
        if path.resolve() == wanted:
            return index
    raise InputError(f"--quality-run {quality_run}: not one of the --results files")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--results", required=True, nargs="+", type=Path, help="run.py results jsonl files")
    parser.add_argument("--grade", nargs="+", type=Path, default=[], action="extend",
                        help="grade.py output, one per OUT (graded JSON, JSONL or printed table); repeatable")
    parser.add_argument("--quality-run", type=Path,
                        help="the results file criterion (c) is measured on (default: the first --results)")
    parser.add_argument("--judge", required=True, type=Path, help="judge.py output jsonl")
    parser.add_argument("--calibration", type=Path, help="calibrate.py output json")
    parser.add_argument("--grades", type=Path, help="teacher review jsonl")
    parser.add_argument("--sample", type=Path,
                        help="the graded sample keys (default: the keys in --grades)")
    parser.add_argument("--verify-log", type=Path, help="verify.sh log whose last line is ALL CHECKS PASSED")
    parser.add_argument("--hwpx-check", type=Path, help="HWPX user-check report")
    parser.add_argument("--out", type=Path, help="write the decision as JSON")
    args = parser.parse_args(argv)

    try:
        _check_unique(args.results, "--results")
        _check_unique(args.grade, "--grade")
        results = [load_results(path) for path in args.results]
        judged, judge_errors = load_judge(args.judge)
        graded = load_grades_all(args.grade)
        check_grade_coverage(results, args.results, graded)
        calibration = load_calibration(args.calibration) if args.calibration else None
        grades = load_grades(args.grades) if args.grades else None
        sample = load_sample(args.sample) if args.sample else None
        hwpx_items = load_hwpx(args.hwpx_check) if args.hwpx_check else None
        quality_index = _run_index(args.results, args.quality_run)
    except InputError as error:
        print(f"gate: {error}", file=sys.stderr)
        return 2

    quality_rows = results[quality_index]
    quality_units = _result_units([quality_rows])
    other_units = {(unit["id"], unit["frame"], unit["audience"])
                   for index, rows_in_file in enumerate(results) if index != quality_index
                   for unit in _result_units([rows_in_file])}

    criteria = [
        criterion_wrong(results, graded),
        criterion_verify(args.verify_log),
        criterion_quality(judged, judge_errors, calibration, grades, sample,
                          quality_units, other_units, str(args.results[quality_index])),
        criterion_hwpx(args.hwpx_check, hwpx_items),
    ]
    counts = {status: sum(c["status"] == status for c in criteria) for status in ("PASS", "FAIL", "GAP")}
    verdict = "FAIL" if counts["FAIL"] else "PASS"

    if args.out:
        summary = {
            "verdict": verdict,
            "counts": counts,
            "criteria": [{key: c[key] for key in ("id", "name", "status", "number", "detail")} for c in criteria],
            "inputs": {name: value for name, value in (
                ("results", [str(path) for path in args.results]),
                ("grade", [str(path) for path in args.grade]),
                ("quality_run", str(args.results[quality_index])),
                ("judge", str(args.judge)), ("calibration", args.calibration and str(args.calibration)),
                ("grades", args.grades and str(args.grades)), ("sample", args.sample and str(args.sample)),
                ("verify_log", args.verify_log and str(args.verify_log)),
                ("hwpx_check", args.hwpx_check and str(args.hwpx_check)))},
        }
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as error:
            print(f"gate: {args.out}: cannot write ({error})", file=sys.stderr)
            return 2

    for criterion in criteria:
        print(criterion["line"])
    print(f"VERDICT: {verdict} ({counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['GAP']} GAP)")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
