"""Run eval cases end-to-end through a running ForTeachers server: the connected agent (or API key) answers, so this
uses that subscription's allowance (or the key's money).

Usage: EVAL_BASE=http://127.0.0.1:8030 python run.py --out results.jsonl [--cases cases.json] [--frame standard|lesson|mistakes]
       [--audience case|m3s1|common1|...] [ids...]   (case: each case's own audience label in cases.json)
One worksheet per case; resumable (id+frame pairs already in --out are skipped). Two cases run at a time.
"""
import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
BASE = os.environ.get("EVAL_BASE", "http://127.0.0.1:8030")
_lock = threading.Lock()


def call(method, path, body=None):
    request = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(), method=method,
                                     headers={"Origin": BASE, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def run_case(case, frame="standard", audience="auto"):
    started = time.time()
    _, worksheet = call("POST", "/api/worksheets", {"title": case["id"]})
    problem = {"id": "p1", "number": "1", "text": case["text"], "confirmed": True}
    status, worksheet = call("PATCH", f"/api/worksheets/{worksheet['id']}",
                             {"revision": worksheet["revision"], "problems": [problem], "frame": frame, "audience": audience})
    if status != 200:
        return {"id": case["id"], "error": f"patch {status} {worksheet}"}
    status, job = call("POST", f"/api/worksheets/{worksheet['id']}/generate", {"revision": worksheet["revision"], "problemIds": ["p1"]})
    if status != 202:
        return {"id": case["id"], "error": f"generate {status} {job}"}
    snapshot = {}
    for _ in range(300):
        _, snapshot = call("GET", f"/api/jobs/{job['jobId']}")
        if snapshot.get("state") not in ("queued", "running"):
            break
        time.sleep(2)
    _, final = call("GET", f"/api/worksheets/{worksheet['id']}")
    return {"id": case["id"], "frame": frame, "audience": audience, "jobId": job["jobId"], "state": snapshot.get("state"), "message": snapshot.get("message"),
            "seconds": round(time.time() - started, 1), "solution": final["problems"][0].get("solution")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(HERE / "cases.json"))
    parser.add_argument("--out", required=True)
    parser.add_argument("--frame", default="standard", choices=("standard", "lesson", "mistakes"))
    parser.add_argument("--audience", default="case",
                        help="case (each case's audience in cases.json) or an audience id such as m3s1, common1")
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()
    out = Path(args.out)
    status, _ = call("GET", "/api/session")
    if status != 200:
        raise SystemExit(f"no ForTeachers server at {BASE}: {status}")
    rows = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
    def audience(case):
        return case["audience"] if args.audience == "case" else args.audience

    done = {(row["id"], row.get("audience", "auto")) for row in rows if row.get("frame", "standard") == args.frame}
    cases = [c for c in json.loads(Path(args.cases).read_text())
             if (c["id"], audience(c)) not in done and (not args.ids or c["id"] in args.ids)]

    def one(case):
        result = run_case(case, args.frame, audience(case))
        with _lock, out.open("a") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
            print(result["id"], result.get("state"), result.get("seconds"), (result.get("solution") or {}).get("finalAnswer"), flush=True)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(one, cases))


if __name__ == "__main__":
    main()
