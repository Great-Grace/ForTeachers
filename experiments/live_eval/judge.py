"""Score run.py explanations with the explanation rubric (docs/product/EXPLANATION_RUBRIC.md) through a dev CLI model.

Usage: python judge.py --results results.jsonl --cases cases.json --out judged.jsonl [--model sonnet] [--jobs 3] [ids...]

Development aid only. A model judge is not trusted until its agreement with teacher scores is measured
(rubric §4); until then use it to find failure patterns, not to accept a change. Resumable by id+frame+audience.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (ROOT / "experiments/solution_space", ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from cli_providers import ClaudeCLIProvider
from contracts import CallSpec, RouteSpec

ITEMS = ("R1", "R2", "R3", "R4", "R5", "R6", "R7")
FRAMES = {"standard": "기본: 간결하게 핵심만", "lesson": "수업: 각 단계의 '왜'가 있다",
          "mistakes": "오답 대비: 실수가 구체적이고 해당 단계와 바로잡는 방법이 있다"}
RUBRIC = """너는 한국 중고등학교 수학 교사다. 아래 해설을 루브릭으로 채점한다. 각 항목 1~4점(4 좋음, 3 작은 수정, 2 여러 군데 수정, 1 나쁨).
R1 설명의 정확성: 틀린 말이나 오해를 부르는 표현이 없다.
R2 단계의 연결: 학생이 따라갈 때 건너뛴 추론이 없다.
R3 핵심 개념: 이 문제에 맞는 개념·발상을 구체적으로 짚는다.
R4 학년 눈높이: 대상 학년 교과서의 용어와 난이도다.
R5 표기: 교과서 표기와 일치하고 내부 표기(x^2, <=, *, sqrt)가 보이지 않는다.
R6 분량: 필요한 만큼만 쓴다.
R7 양식 적합성: {frame}.
종합 판단: A 그대로 쓴다, B 조금 고쳐 쓴다, C 많이 고쳐야 한다, D 못 쓴다.
issues에는 고칠 곳을 블록 번호와 함께 구체적으로 적는다(없으면 빈 목록). reason은 종합 판단의 이유 한 문장.
정답 여부는 따로 채점하므로 계산 결과를 다시 검산하지 말고 설명의 질만 본다.
"식만"으로 표시된 단계는 일부러 설명을 접은 것이다. 미완성으로 보지 말되, 접힌 단계에 이 문제의 핵심 추론이 들어 있어
학생이 따라갈 수 없다면 R2에서 감점하고 issues에 적는다."""

SCHEMA = {"type": "object", "additionalProperties": False,
          "required": [*ITEMS, "overall", "reason", "issues"],
          "properties": {**{item: {"type": "integer", "minimum": 1, "maximum": 4} for item in ITEMS},
                         "overall": {"type": "string", "enum": ["A", "B", "C", "D"]},
                         "reason": {"type": "string"},
                         "issues": {"type": "array", "items": {"type": "string"}}}}

_lock = threading.Lock()


KINDS = {"concept": "개념", "step": "풀이 단계", "answer": "답", "check": "확인", "mistake": "자주 하는 실수"}


def render(solution: dict) -> str:
    """The student edition: teacher-only notes are system check messages, scored separately (not by the judge)."""
    lines = [f"제목: {solution.get('title', '')}"]
    blocks = [b for b in solution.get("document") or [] if b.get("edition") != "teacher"]
    for index, block in enumerate(blocks, 1):
        label = f"[{index}] {KINDS.get(block['kind'], block['kind'])}"
        if block["kind"] == "step" and not block.get("body") and not block.get("heading"):
            label += " (식만: 대상 학년이 이미 익힌 계산이라 설명을 접음)"
        lines.append(label + (f" — {block['heading']}" if block.get("heading") else ""))
        if block.get("body"):
            lines.append(block["body"])
        if block.get("latex"):
            lines.append(f"$${block['latex']}$$")
    return "\n".join(lines)


def judge_one(provider: ClaudeCLIProvider, row: dict, case: dict) -> dict:
    solution = row.get("solution") or {}
    audience = (solution.get("audience") or row.get("audience") or "auto")
    prompt = (f"대상: {audience}\n양식: {row.get('frame', 'standard')}\n\n문제:\n{case['text']}\n\n해설:\n{render(solution)}")
    instructions = RUBRIC.format(frame=FRAMES[row.get("frame", "standard")])
    spec = CallSpec("narrate", RouteSpec("narrate", "judge", "low", 8000, 2000),
                    {"input": [{"role": "developer", "content": [{"type": "input_text", "text": instructions}]},
                               {"role": "user", "content": [{"type": "input_text", "text": prompt}]}]},
                    SCHEMA, f"judge-{row['id']}")
    result = provider.invoke(spec)
    base = {"id": row["id"], "frame": row.get("frame", "standard"), "audience": row.get("audience", "auto")}
    if result.output is None:
        return base | {"error": result.error_message or result.error_code}
    return base | result.output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()

    cases = {c["id"]: c for c in json.loads(args.cases.read_text())}
    rows = [json.loads(line) for line in args.results.read_text().splitlines() if line.strip()]
    rows = [r for r in rows if r.get("state") == "completed" and (r.get("solution") or {}).get("document")
            and (not args.ids or r["id"] in args.ids)]
    done = set()
    if args.out.exists():
        done = {(j["id"], j["frame"], j["audience"]) for j in map(json.loads, args.out.read_text().splitlines()) if "overall" in j}
    rows = [r for r in rows if (r["id"], r.get("frame", "standard"), r.get("audience", "auto")) not in done]
    provider = ClaudeCLIProvider(args.model, timeout=300)

    def one(row: dict) -> None:
        judged = judge_one(provider, row, cases[row["id"]])
        with _lock, args.out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(judged, ensure_ascii=False) + "\n")
            print(judged["id"], judged.get("overall", judged.get("error")), flush=True)

    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        list(pool.map(one, rows))

    judged = [j for j in map(json.loads, args.out.read_text().splitlines()) if "overall" in j]
    if judged:
        means = {item: round(sum(j[item] for j in judged) / len(judged), 2) for item in ITEMS}
        print("n", len(judged), "means", means, "overall", dict(Counter(j["overall"] for j in judged)))


if __name__ == "__main__":
    main()
