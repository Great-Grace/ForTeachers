#!/usr/bin/env python3
"""What a teacher does, against a running server: add a problem, ask for the explanations, download the PDF.

    python3 scripts/smoke_client.py http://127.0.0.1:8030

The problems are public evaluation problems whose answers are recorded (`agent/worker.py run --backend replay`), so
this costs nothing and needs no model. With a real worker connected it makes the same drafts with that model.
Python's standard library only.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

# Two problems of experiments/live_eval/fixtures/replay_public.jsonl recorded for this audience.
AUDIENCE = "algebra"
PROBLEMS = ("첫째항이 3, 공차가 4인 등차수열의 첫째항부터 제10항까지의 합을 구하시오.",
            "방정식 4ˣ - 5·2ˣ + 4 = 0의 모든 실근을 구하시오.")
ANSWERS = ("210", "2")


def call(base: str, method: str, path: str, payload=None, *, raw: bytes | None = None, headers=None):
    body = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
    request = urllib.request.Request(base + path, data=body, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
            kind = response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{method} {path} -> {error.code}: {error.read()[:400].decode(errors='replace')}") from None
    return json.loads(data) if kind.startswith("application/json") and data else data


def main() -> None:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8030").rstrip("/")
    health = call(base, "GET", "/api/health")
    print("health:", json.dumps(health, ensure_ascii=False)[:200])

    deadline = time.monotonic() + 60
    while not (status := call(base, "GET", "/api/agent/status")).get("connected"):
        if time.monotonic() > deadline:
            raise SystemExit("no agent connected: start one with ./ft worker (or --backend replay)")
        time.sleep(1)
    print("agent:", [worker["backend"] for worker in status["workers"]])

    made = []
    for text in PROBLEMS:
        worksheet = call(base, "POST", "/api/worksheets", {"title": "smoke"})
        worksheet = call(base, "POST", f"/api/worksheets/{worksheet['id']}/source", raw=text.encode(),
                         headers={"Content-Type": "text/plain", "X-File-Name": "problem.txt"})
        problems = worksheet["problems"]
        for problem in problems:
            problem["confirmed"] = True
        worksheet = call(base, "PATCH", f"/api/worksheets/{worksheet['id']}",
                         {"revision": worksheet["revision"], "title": worksheet["title"],
                          "frame": worksheet["frame"], "problems": problems, "audience": AUDIENCE})
        job = call(base, "POST", f"/api/worksheets/{worksheet['id']}/generate",
                   {"revision": worksheet["revision"], "problemIds": [p["id"] for p in worksheet["problems"]]})
        made.append((worksheet["id"], job["jobId"]))

    deadline = time.monotonic() + 600
    for (identifier, job), expected in zip(made, ANSWERS, strict=True):
        while (state := call(base, "GET", f"/api/jobs/{job}"))["state"] not in ("completed", "failed"):
            if time.monotonic() > deadline:
                raise SystemExit("the job did not finish in 10 minutes")
            time.sleep(1)
        if state["state"] != "completed":
            raise SystemExit("the job failed: " + json.dumps(state, ensure_ascii=False)[:600])
        worksheet = call(base, "GET", f"/api/worksheets/{identifier}")
        solution = worksheet["problems"][0].get("solution")
        if not solution or expected not in solution["finalAnswer"]:
            raise SystemExit(f"no checked draft with {expected}: {json.dumps(solution, ensure_ascii=False)[:300]}")
        print("draft:", solution["finalAnswer"], "|", len(solution["document"]), "blocks |", solution.get("model"))
        # A teacher reads the draft and approves it; only approved explanations are printed.
        solution["status"] = "approved"
        worksheet = call(base, "PATCH", f"/api/worksheets/{identifier}",
                         {"revision": worksheet["revision"], "title": worksheet["title"],
                          "frame": worksheet["frame"], "problems": worksheet["problems"], "audience": AUDIENCE})

    pdf = call(base, "GET", f"/api/worksheets/{worksheet['id']}/export.pdf")
    if not isinstance(pdf, bytes) or not pdf.startswith(b"%PDF"):
        raise SystemExit("the export is not a PDF")
    print(f"pdf: {len(pdf)} bytes")
    print("SMOKE PASSED")


if __name__ == "__main__":
    main()
