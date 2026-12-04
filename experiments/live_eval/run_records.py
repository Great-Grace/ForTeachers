"""Find the harness run behind each run.py result row (`jobId`).

A generation job keys its runs `<jobId>:...`. A draft started while the teacher checks the problems (ADR-010) runs
before any job exists and is keyed `prepare:<worksheet>:<problem>:<nonce>`; the job then adopts it and has no run of its
own. So a job id without its own run resolves through the server's jobs table to its worksheet's latest prepared run.
run.py makes one worksheet per case with one problem, so a worksheet's prepared run is that problem's run.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path


def runs_by_job(data_path: Path) -> dict[str, dict]:
    """Map job id -> run result for a server data folder (runs.sqlite3, and app.sqlite3 for prepared runs)."""
    connection = sqlite3.connect(data_path / "runs.sqlite3")
    try:
        rows = connection.execute("SELECT idempotency_key, result_json FROM runs WHERE result_json IS NOT NULL "
                                  "ORDER BY finished_at, created_at").fetchall()
    finally:
        connection.close()
    by_job: dict[str, dict] = {}
    by_worksheet: dict[str, dict] = {}
    for key, raw in rows:
        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            continue
        parts = key.split(":")
        if parts[0] == "prepare" and len(parts) >= 3:
            by_worksheet[parts[1]] = result  # rows are ordered, so the latest finished run wins
        else:
            by_job[parts[0]] = result
    app = data_path / "app.sqlite3"
    if by_worksheet and app.is_file():
        connection = sqlite3.connect(app)
        try:
            jobs = connection.execute("SELECT id, worksheet FROM jobs").fetchall()
        finally:
            connection.close()
        for job, worksheet in jobs:
            if job not in by_job and worksheet in by_worksheet:
                by_job[job] = by_worksheet[worksheet]
    return by_job
