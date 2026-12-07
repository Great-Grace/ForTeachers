"""Per-teacher reuse of verified explanations (2026-10-19 decision: never shared between teachers).

The same problem generated again with the same frame, audience, memo, figure and policy reuses the teacher's
earlier verified explanation instead of calling the model. A result is not reused for the very problem it was
made for, so deleting an explanation and generating again still gives a fresh one.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

from server.models import Problem, Solution

# Bump when a change to the engine or the document assembly should stop old explanations from being reused.
CACHE_VERSION = 17  # 17: v23 prompts, page readings no longer turn answer keys into problems (2026-11-23); 16: v22 prompts, conics drawn whole from their equations (2026-11-21); 15: v21 prompts; the standard page drops a check step that only restates the answer, folded steps keep a checked title, every figure has a caption, a caution whose wrong example is the solution's own formula is left out (2026-11-19)
REUSABLE = ("verified", "cross_checked")


# Bump when a change to the page reader or its checks should stop old readings from being reused.
# 2: pages are read by Haiku first (routing.CLAUDE_ROUTES); 3: a reading that skips a condition box is sent back; 4: also a <보기> box or the question; 5: also a detected table the text points to; 6: pages are read by Sonnet first; 7: the regions come from the reading model, not the layout model
PAGE_CACHE_VERSION = 7


def page_key(identity: str, page_png: bytes, boxes: list, expected: list[dict] | None) -> str:
    """One page image read by one generator: the same file uploaded or read again costs nothing (the page's figure
    boxes and the text layer's anchors are part of what the reader was shown)."""
    material = {"version": PAGE_CACHE_VERSION, "identity": identity, "page": hashlib.sha256(page_png).hexdigest(),
                "boxes": [[[round(v, 4) for v in box.crop], box.is_table, box.placement] for box in boxes], "expected": expected}
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def regions_key(identity: str, page_png: bytes) -> str:
    """Where one page image's figures and tables are, as one generator's reader located them (engine page_figures):
    kept beside the page readings, so the boxes a reading was shown are the same when the page is read again."""
    material = {"version": PAGE_CACHE_VERSION, "identity": identity, "regions": hashlib.sha256(page_png).hexdigest()}
    return "regions:" + hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def lookup_page(db: sqlite3.Connection, owner: str, key: str) -> list[dict] | None:
    row = db.execute("SELECT problems FROM transcription_cache WHERE owner=? AND key=?", (owner, key)).fetchone()
    return json.loads(row["problems"]) if row else None


def store_page(db: sqlite3.Connection, owner: str, key: str, worksheet: str, problems: list[dict]) -> None:
    db.execute("INSERT OR REPLACE INTO transcription_cache(owner, key, worksheet, problems) VALUES (?,?,?,?)",
               (owner, key, worksheet, json.dumps(problems, ensure_ascii=False)))


def cache_key(identity: str, problem: Problem, inputs: dict, figure_png: bytes | None) -> str:
    """identity names the generator (provider, mode, prompt version); inputs hold frame, audience and policy."""
    from server.harness import pipeline_text
    material = {
        "version": CACHE_VERSION, "identity": identity, "text": pipeline_text(problem), "memo": problem.memo,
        "depth": problem.depth,
        "inputs": inputs, "figure": hashlib.sha256(figure_png).hexdigest() if figure_png else None,
        "graph": problem.graphChoice.model_dump() if problem.graphChoice and problem.needsFigure else None,
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def lookup(db: sqlite3.Connection, owner: str, key: str, worksheet: str, problem: str) -> Solution | None:
    row = db.execute("SELECT worksheet, problem, solution FROM generation_cache WHERE owner=? AND key=?",
                     (owner, key)).fetchone()
    if row is None or (row["worksheet"], row["problem"]) == (worksheet, problem):
        return None
    return Solution.model_validate_json(row["solution"]).model_copy(update={"status": "draft"})


def store(db: sqlite3.Connection, owner: str, key: str, worksheet: str, problem: str, solution: Solution) -> None:
    if solution.verification not in REUSABLE:
        return
    db.execute("INSERT OR REPLACE INTO generation_cache(owner, key, worksheet, problem, solution) VALUES (?,?,?,?,?)",
               (owner, key, worksheet, problem, solution.model_copy(update={"status": "draft"}).model_dump_json()))
