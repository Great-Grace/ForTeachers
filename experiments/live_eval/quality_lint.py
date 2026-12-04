"""Rule counts over stored explanations, with no model call: what a rubric review keeps finding, as numbers.

    python quality_lint.py --data <data-dir> --title "QA 2027-09"            # a worksheet in app.sqlite3
    python quality_lint.py --data <data-dir> --title "QA 2027-09" --render out.txt   # also what a judge should read

It reads the worksheet's solutions as the teacher sees them (student edition: check notes are not on the page) and
counts, per worksheet: formula-only steps by the role the solver gave them, summaries that only join headings,
raw grammar left in a sentence, formulas a display cannot typeset, and symbols a sentence uses that the problem and
the steps before it never introduced. `--render` writes the student page block by block, as the PDF prints it
(labels, the 틀린 예 label before a wrong formula, a figure's caption, a wide chain of equations on its lines), so a
model judge and a person read what a student gets. Two judges of the 2027-09 round graded the engine notes of an
earlier render ("식만: … 설명을 접음" as a step title, an "empty" figure block, a bare wrong formula) that the page
never printed. Counts are a trend to compare runs by, not a verdict.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (ROOT / "experiments/solution_space", ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from server.export_document import CATEGORY_LABELS, display_lines
from server.presentation import (
    counting_context,
    display_latex,
    display_text,
    point_names,
    triangles_named,
)

# One $…$ or $$…$$ span (as server/export_document.py MATH_SPAN reads it): group 2 is the formula.
MATH = re.compile(r"(\$\$?)([^$]{1,400})\1")
# Grammar a sentence must not show: a function call typed without its backslash, a caret or star, ASCII relations
RAW_PROSE = re.compile(r"(?<![A-Za-z\\])(?:sqrt|root|log|ln|sin|cos|tan|exp)\(|[\^*]|<=|>=|!=|->")
RAW_MATH = re.compile(r"(?<![A-Za-z\\])(?:sqrt|root|abs|diff|integrate|limit)\(|\*\*|<=|>=|!=")
DEGENERATE_SUMMARY = re.compile(r"^\s*풀이\s*\d+(?:\s*→\s*풀이\s*\d+)*\s*$")
# The labels the page prints (docs/product/TYPESETTING_SPEC.md §3); a step's title is its own, a caution's its category
KINDS = {"concept": "접근", "step": "풀이 단계", "answer": "답", "check": "확인", "mistake": "주의", "figure": "그림",
         "alternative": "다른 풀이"}


def figure_caption(block: dict) -> str:
    """The caption the page prints with a figure block (server/export_document.py diagram_figure,
    server/scene_drawing.py frame_caption, src/doc-blocks.ts diagramCaption)."""
    diagram = block.get("diagram") or {}
    match diagram.get("kind"):
        case "source":
            return "문제의 그림"
        case "scene":
            stages, frame = diagram.get("stages") or [], diagram.get("frame") or 0
            if stages and frame > 0:
                stage = stages[frame] if frame < len(stages) else {}
                return stage.get("caption") or f"{frame}단계 그림"
            return diagram.get("caption") or ""
        case _:
            return ", ".join(f"{plot.get('label') or plot.get('expr')}의 그래프" for plot in diagram.get("functions") or [])


def render(solution: dict, problem_text: str = "") -> str:
    """The student page, block by block, numbered for a judge's issues. Nothing the page does not print: no title,
    no engine note on a folded step (it prints as its formula alone), no figure without its caption, and the wrong
    formula of a caution under its 틀린 예 label. Formulas pass the same display rules as the page
    (server.presentation), so the render shows what a student reads."""
    points, triangles = point_names(problem_text), triangles_named(problem_text)
    counting = counting_context(problem_text)
    lines = []
    blocks = [b for b in solution.get("document") or [] if b.get("edition") != "teacher"]
    for index, block in enumerate(blocks, 1):
        kind = block["kind"]
        label = f"[{index}] {KINDS.get(kind, kind)}"
        if kind == "mistake":
            label += f" · {CATEGORY_LABELS.get(block.get('category') or '', '')}"
        if kind == "figure":
            caption = figure_caption(block)
            lines.append(f"{label} — {caption}" if caption else label)
            continue
        heading = (block.get("heading") or "").strip()
        lines.append(f"{label} — {heading}" if heading else label)
        if block.get("body"):
            lines.append(display_text(block["body"], points, triangles, counting))
        if block.get("latex"):
            latex = display_latex(block["latex"], points, triangles, counting)
            if kind == "mistake":
                lines.append(f"틀린 예: $${latex}$$")
            else:
                lines.extend(f"$${line}$$" for line in display_lines(latex))
    return "\n".join(lines)


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        depth += (char == "{") - (char == "}")
        if depth < 0:
            return False
    return depth == 0


def _roles(data: Path) -> dict[str, dict[str, dict]]:
    """generation id -> step id -> the solver's step (role, key, checks), from the run store when it is there."""
    path = data / "runs.sqlite3"
    if not path.exists():
        return {}
    found: dict[str, dict[str, dict]] = {}
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        for (raw,) in db.execute("SELECT result_json FROM runs WHERE result_json IS NOT NULL"):
            result = json.loads(raw)
            selected = result.get("selected_path")
            chosen = selected if isinstance(selected, str) else (selected or {}).get("id")
            path_row = next((c for c in result.get("candidates") or [] if c.get("id") == chosen), None)
            if result.get("generation_id") and path_row:
                found[result["generation_id"]] = {step["id"]: step for step in path_row.get("steps", [])}
    return found


def lint_solution(solution: dict, steps: dict[str, dict]) -> Counter:
    counts: Counter = Counter()
    blocks = [b for b in solution.get("document") or [] if b.get("edition") != "teacher"]
    for block in blocks:
        text = " ".join(str(block.get(key) or "") for key in ("heading", "body"))
        if block.get("kind") == "step":
            counts["steps"] += 1
            if not text.strip():
                step = steps.get(str(block.get("id") or "").removeprefix("step-")) or steps.get(str(block.get("id") or "")) or {}
                counts["formula_only"] += 1
                counts[f"formula_only:{step.get('role', 'unknown')}"] += 1
                if not block.get("latex"):
                    counts["empty_step"] += 1
        prose = MATH.sub(" ", text)
        if RAW_PROSE.search(prose):
            counts["raw_in_prose"] += 1
        for _dollars, segment in MATH.findall(text):
            if RAW_MATH.search(segment) or not _balanced(segment):
                counts["raw_in_formula"] += 1
        if block.get("latex") and not _balanced(block["latex"]):
            counts["unbalanced_latex"] += 1
    summary = solution.get("summary") or ""
    if DEGENERATE_SUMMARY.match(summary) or not summary.strip():
        counts["summary_is_step_labels"] += 1
    elif "→" in summary:
        counts["summary_joins_headings"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--title", required=True, help="worksheet title (exact)")
    parser.add_argument("--render", type=Path, default=None, help="write the student edition of every solution here")
    args = parser.parse_args()
    with sqlite3.connect(f"file:{args.data / 'app.sqlite3'}?mode=ro", uri=True) as db:
        sheets = [json.loads(row[0]) for row in db.execute("SELECT document FROM worksheets")]
    sheet = next(s for s in sheets if s["title"] == args.title)
    roles = _roles(args.data)
    total: Counter = Counter()
    rendered = []
    for problem in sheet["problems"]:
        solution = problem.get("solution")
        if not solution:
            total["no_solution"] += 1
            continue
        total["solutions"] += 1
        total.update(lint_solution(solution, roles.get(solution.get("generationId") or "", {})))
        label = f"{problem.get('subject') or '공통'} {problem['number']}번"
        rendered.append(f"===== {label} =====\n[문제]\n{problem['text']}\n\n[해설]\n"
                        f"{render(solution, problem['text'])}\n"
                        f"[요약] {solution.get('summary', '')}\n[답] {solution.get('finalAnswer', '')}\n")
    if args.render:
        args.render.write_text("\n".join(rendered))
    print(f"{args.title}: " + ", ".join(f"{key}={value}" for key, value in sorted(total.items())))
    if total["steps"]:
        print(f"formula-only steps {total['formula_only']}/{total['steps']} "
              f"({100 * total['formula_only'] / total['steps']:.0f}%)")


if __name__ == "__main__":
    main()
