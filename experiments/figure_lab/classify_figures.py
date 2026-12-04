"""Sort the explanation figures stored in QA data folders into shape families (offline, no model).

    server/.venv/bin/python experiments/figure_lab/classify_figures.py <data folder> [<data folder> ...]

Reads each folder's app.sqlite3 read-only. A family is decided from the scene (axes, curve kinds, regions, circles,
polygons) and words in the problem text; the same problem made again in another folder counts again.
"""

from __future__ import annotations

import collections
import json
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "solution_space"))
sys.path.insert(0, str(HERE.parents[1]))

import sympy as sp
from scene import _function

WORDS = ("포물선", "타원", "쌍곡선", "초점", "준선", "좌표공간", "정사면체", "넓이", "접선", "원", "삼각형", "사각형",
         "수직선", "속도", "위치", "외접", "내접")


def curve_kind(expr: str) -> str:
    try:
        e = _function(expr)[0]
    except ValueError:
        return "bad"
    if e.has(sp.sin, sp.cos, sp.tan):
        return "trig"
    if e.has(sp.log):
        return "log"
    if e.has(sp.exp) or any(a.is_Pow and not a.exp.is_number for a in sp.preorder_traversal(e)):
        return "exp"
    try:
        return f"poly{sp.Poly(e, *e.free_symbols).total_degree() if e.free_symbols else 0}"
    except sp.PolynomialError:
        return "other"


def family(scene: dict, text: str, subject: str) -> str:
    words = {w for w in WORDS if w in text}
    curves = {curve_kind(c["expr"]) for c in scene.get("curves") or []}
    if words & {"포물선", "타원", "쌍곡선", "초점", "준선"} and subject == "기하":
        return ("이차곡선: 쌍곡선" if "쌍곡선" in words else "이차곡선: 타원" if "타원" in words else "이차곡선: 포물선")
    if words & {"좌표공간", "정사면체"}:
        return "공간도형"
    if not scene.get("axes"):
        if scene.get("circles"):
            return "원과 도형(내접·외접·접선)"
        return "삼각형·사각형(길이·각·넓이)" if scene.get("polygons") or scene.get("segments") else "기타(축 없음)"
    if words & {"속도", "위치", "수직선"}:
        return "수직선 위 운동"
    if not curves:
        return "좌표평면 위 점·선분·원"
    if scene.get("regions") or ("넓이" in words and len(scene.get("curves") or []) >= 2):
        return "곡선으로 둘러싸인 넓이"
    if "trig" in curves:
        return "삼각함수 그래프"
    if curves & {"exp", "log"}:
        return "지수·로그 그래프와 직선"
    if curves & {"poly3", "poly4"}:
        return "삼차·사차 함수(극값·접선)"
    if any(c.startswith("poly") for c in curves):
        return "일차·이차 함수"
    return "유리·무리 함수 등"


def figures(folders: list[str]):
    for folder in folders:
        db = Path(folder) / "app.sqlite3"
        if not db.exists():
            continue
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
            for (doc,) in con.execute("SELECT document FROM worksheets"):
                for problem in json.loads(doc)["problems"]:
                    for block in (problem.get("solution") or {}).get("document") or []:
                        scene = block.get("diagram") if block.get("kind") == "figure" else None
                        if scene and scene.get("kind") == "scene":
                            yield scene, problem.get("text", ""), problem.get("subject") or "공통"


def main(folders: list[str]) -> None:
    counts = collections.Counter(family(*row) for row in figures(folders))
    total, running = sum(counts.values()), 0
    for name, n in counts.most_common():
        running += n
        print(f"{n:4d} {100 * n / total:5.1f}%  누적 {100 * running / total:5.1f}%  {name}")


if __name__ == "__main__":
    main(sys.argv[1:])
