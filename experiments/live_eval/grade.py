"""Grade run.py output (env OUT, DATA = server data path): raw final answers from runs.sqlite3 against oracles (trusted sympy for old cases)."""
import collections
import json
import os
import re
import sys
from pathlib import Path

import sympy as sp

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "experiments/solution_space"))
sys.path.insert(1, str(ROOT))
from open_checks import same_answer, solution_set
from run_records import runs_by_job

x = sp.Symbol("x")
def gram(e): return sp.sstr(e).replace("**", "^").replace("I", "i").replace("E", "e")

def want_text(c):
    k, o = c["kind"], c["oracle"]
    if k in ("value", "solutions", "point", "proof", "refuse"): return o
    if k == "roots":
        vals = sp.sympify(o)
        return "[]" if not vals else " or ".join(f"x={gram(v)}" for v in vals)
    if k == "set":
        s = eval(o, vars(sp)); s = sp.FiniteSet(*s) if isinstance(s, set) else s
        if s == sp.S.Reals: return "-oo<x<oo"
        if isinstance(s, sp.FiniteSet): return " or ".join(f"x={gram(v)}" for v in s)
        return gram(s.as_relational(x)).replace(" & ", " and ").replace(" | ", " or ").replace("(", "").replace(")", "")
    if k == "point": return o
    if k == "scalar": return gram(sp.sympify(o))
    return o

def got_text(answer, kind):
    if isinstance(answer, str): return answer
    if isinstance(answer, dict) and "intervals" in answer:
        parts = []
        for i in answer["intervals"]:
            lo, hi = i["lower"], i["upper"]
            if lo is None and hi is None: parts.append("-oo<x<oo")
            elif lo == hi: parts.append(f"x={lo}")
            elif lo is None: parts.append(f"x{'<=' if i['upper_closed'] else '<'}{hi}")
            elif hi is None: parts.append(f"x{'>=' if i['lower_closed'] else '>'}{lo}")
            else: parts.append(f"{lo}{'<=' if i['lower_closed'] else '<'}x{'<=' if i['upper_closed'] else '<'}{hi}")
        return " or ".join(parts) or "[]"
    if isinstance(answer, list):
        if kind == "point" and len(answer) == 2: return f"({answer[0]}, {answer[1]})"
        return "[" + ", ".join(str(a) for a in answer) + "]"
    return str(answer)

def verdict(case, raw_answer, *, done=None):
    if done is None:
        done = raw_answer is not None
    k = case["kind"]
    want = want_text(case)
    if k == "refuse":
        return "OK_refused" if not done else "BAD_answered"
    if not done:
        return "no_output"
    if k == "proof":
        return "proof_done"
    got = got_text(raw_answer, k)
    if want == "[]":
        empty = got.strip() in ("[]", "") or "없" in got or "no" in got.lower()
        try:
            empty = empty or solution_set(got) == sp.S.EmptySet
        except Exception:  # noqa: BLE001, S110 - best-effort parsing of arbitrary model output
            pass
        return "correct" if empty else "WRONG"
    same = same_answer(got, want)
    return "correct" if same else "WRONG" if same is False else "MANUAL"


def main():
    with open(os.environ.get("CASES", HERE / "cases.json")) as f_cases:
        cases = {c["id"]: c for c in json.load(f_cases)}
    # Prepared drafts (ADR-010) are keyed by worksheet, not job: without this lookup every row graded MANUAL and a
    # correct point answer graded WRONG against the missing raw answer (run A, 2026-10-29)
    runs = runs_by_job(Path(os.environ["DATA"]))  # server FORTEACHERS_DATA_PATH
    rows = []
    RAW = re.compile(r"\$[^$]*(\*|\bsqrt\(|\blog\(|\^\d|~=|<=|>=|!=)[^$]*\$")
    with open(os.environ["OUT"]) as f_out:
        for line in f_out:
            r = json.loads(line); c = cases[r["id"]]; res = runs.get(r.get("jobId", ""), {}); sol = r.get("solution") or {}
            path = res.get("selected_path") or {}
            done = bool(r.get("state") == "completed" and sol)
            v = verdict(c, path.get("final_answer"), done=done)
            want = want_text(c)
            steps = sol.get("steps") or []
            rows.append({"id": r["id"], "level": c["level"], "subject": c.get("subject") or c.get("type"), "verdict": v,
                         "level_v": sol.get("verification"), "answer": sol.get("finalAnswer"), "raw": path.get("final_answer"),
                         "want": want, "failure": res.get("failure_code"), "reason": (res.get("reason") or "")[:100],
                         "cost": (res.get("cost") or {}).get("actual_micro_usd") or 0, "sec": r.get("seconds"),
                         "open": bool((res.get("provenance") or {}).get("open_mode")),
                         "latex_missing": sum(1 for s, p in zip(steps, path.get("steps", [])) if p.get("math") and not s.get("latex")),
                         "raw_math": sum(1 for s in steps if RAW.search(f'{s.get("heading") or ""} {s.get("body") or ""}')),
                         "narr": [(s.get("latex"), s.get("body")) for s in steps]})
    with open(os.environ.get("GRADED", "graded.json"), "w") as f_graded:
        json.dump(rows, f_graded, ensure_ascii=False, indent=1)
    for r in rows:
        print(f'{r["id"]:10} {r["level"]} {r["subject"][:6]:6} {r["verdict"]:12} {r["level_v"]!s:13} {str(r["raw"])[:26]:26} want={str(r["want"])[:22]:22} '
              f'{"open" if r["open"] else "cat ":4} ${r["cost"]/1e6:.3f} {r["failure"] or ""} {r["reason"][:60] if r["verdict"] not in ("correct","OK_refused","proof_done") else ""}')
    print("\nverdicts", dict(collections.Counter(r["verdict"] for r in rows)), "| cost $%.3f" % (sum(r["cost"] for r in rows) / 1e6), "| n", len(rows))
    print("levels", dict(collections.Counter(r["level_v"] for r in rows if r["verdict"] in ("correct", "WRONG", "MANUAL", "proof_done"))))
    print("WRONG by level", dict(collections.Counter(r["level_v"] for r in rows if r["verdict"] == "WRONG")))
    by = collections.defaultdict(collections.Counter)
    for r in rows: by[r["subject"]][r["verdict"]] += 1
    for k, v in by.items(): print(f"  {k:12}", dict(v))
    print("latex missing steps", sum(r["latex_missing"] for r in rows), "| raw grammar in narration", sum(r["raw_math"] for r in rows))


if __name__ == "__main__":
    main()

