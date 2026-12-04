"""Build the offline golden review page from live_eval run outputs.

Usage: python build_review.py [--run DIR] [--out HTML] [--json OUT_JSON] [--selection JSON]

DIR holds standard.jsonl, lesson.jsonl and mistakes.jsonl (default: v1). The page
(default: review/index.html) lists every `<case>@<frame>` of the selection (default: selection.json; the quality
gate passes a sample of run A, todo 14), renders math with
KaTeX inlined from node_modules (LaTeX source is shown when KaTeX is missing), autosaves
scores in the browser and exports `reviews-<date>.jsonl` (read it with load_reviews.py).
--json also writes the old golden.json item list.
Keeps only completed solutions. Verifier check notes are dropped (they are the same
for every item); the generated teaching point ("지도 포인트") is kept. A `figure` block keeps its
diagram and is drawn at build time with the product's own renderers (server/diagrams.py `render`, the same
path `POST /api/diagrams/render` and the exporters use), so the review page shows the picture the teacher
would see; a drawing that cannot be made leaves a visible reason in its place.
"""
import argparse
import base64
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:  # the product renderers live in server/, not in this script's folder
    sys.path.insert(0, str(ROOT))
KATEX = HERE.parent.parent / "node_modules" / "katex" / "dist"


def load_cases(path: Path) -> dict:
    """The cases a run refers to, by id (the public list by default; a private list for private pages)."""
    return {c["id"]: c for c in json.loads(path.read_text())}


CASES = load_cases(HERE.parent / "live_eval" / "cases.json")
SELECTION = HERE / "selection.json"
FRAMES = ("standard", "lesson", "mistakes")


def item(row: dict, cases: dict | None = None) -> dict | None:
    solution = row.get("solution")
    if row.get("state") != "completed" or not solution:
        return None
    case = (cases or CASES)[row["id"]]
    blocks = []
    for block in solution["document"]:
        if block["kind"] == "teacher_note" and block.get("heading") != "지도 포인트":
            continue
        kept = {k: block.get(k) for k in ("kind", "category", "heading", "body", "latex")}
        if block["kind"] == "figure":
            kept["diagram"] = block.get("diagram")
        blocks.append(kept)
    entry = {"id": row["id"], "frame": row["frame"], "level": case["level"], "type": case["type"],
             "problem": case["text"], "title": solution["title"], "verification": solution.get("verification"),
             "blocks": blocks}
    if case.get("scene"):  # the problem's own figure, when the case file carries one (a figure-theme review)
        entry["problemFigure"] = draw_problem_figure(case["scene"])
    return entry


def figure_spec(diagram: dict):
    """A stored diagram as the product's own spec object (the one POST /api/diagrams/render parses)."""
    from server.diagrams import DiagramSpec
    from server.scene_drawing import SceneSpec

    match diagram.get("kind"):
        case "function_graph":
            return DiagramSpec(**diagram)
        case "scene":
            return SceneSpec(**diagram)
        case other:
            raise ValueError(f"{other} 그림은 다시 그리지 않습니다")


def draw_problem_figure(scene: dict) -> dict:
    """The problem statement's figure as inline SVG, or the reason it cannot be drawn."""
    try:
        from server.diagrams import render
        from server.scene_drawing import SceneSpec
        return {"svg": render(SceneSpec(**scene), "svg").decode("utf-8")}
    except Exception as error:  # noqa: BLE001 - the reviewer must see that the statement figure is missing
        return {"error": " ".join(str(error).split())[:300] or type(error).__name__}


def draw_figure(block: dict) -> dict:
    """The figure block's drawing as inline SVG, or the reason it cannot be drawn; never dropped.

    A staged scene's block carries the whole scene and its own frame: the block is drawn as that frame (the same
    object the PDF, Word, HWPX and screen renderers draw) and gets the caption the print layouts give it.
    """
    from server.diagrams import render

    try:
        spec = figure_spec(block["diagram"])
        if block["diagram"].get("kind") == "scene":
            from server.scene_drawing import frame_caption
            block["frame"] = spec.frame
            block["caption"] = frame_caption(spec)
        block["svg"] = render(spec, "svg").decode("utf-8")
    except Exception as error:  # noqa: BLE001 - a review page must show what failed, not hide the block
        block["figureError"] = " ".join(str(error).split())[:300] or type(error).__name__
    return block


def page_items(rows: list[dict], selection: list[dict], cases: dict | None = None) -> list[dict]:
    """One entry per selected case@frame; a missing or failed run keeps its slot with the reason."""
    cases = cases or CASES
    by_key = {(r["id"], r["frame"]): r for r in rows}
    out = []
    for sel in selection:
        row = by_key.get((sel["id"], sel["frame"]), {})
        case = cases[sel["id"]]
        entry = item(row, cases) if row else None
        entry = entry or {"id": sel["id"], "frame": sel["frame"], "level": case["level"], "type": case["type"],
                          "problem": case["text"], "title": None, "verification": None, "blocks": None,
                          "message": row.get("message") or "실행 결과에 이 문항이 없습니다.",
                          **({"problemFigure": draw_problem_figure(case["scene"])} if case.get("scene") else {})}
        entry["key"] = f"{sel['id']}@{sel['frame']}"
        entry["audience"] = case.get("audience")
        for block in entry["blocks"] or []:
            if block["kind"] == "figure":
                draw_figure(block)
        out.append(entry)
    return out


def katex_assets() -> tuple[str, str]:
    if not (KATEX / "katex.min.js").exists():
        return "", ""

    def font(match: re.Match) -> str:
        data = base64.b64encode((KATEX / "fonts" / f"{match.group(1)}.woff2").read_bytes()).decode()
        return f'src:url(data:font/woff2;base64,{data}) format("woff2")'

    css = re.sub(r'src:url\(fonts/([\w-]+)\.woff2\) format\("woff2"\)(?:,url\([^)]*\) format\("[^"]*"\))*',
                 font, (KATEX / "katex.min.css").read_text())
    js = (KATEX / "katex.min.js").read_text()
    if "url(fonts/" in css or "</script" in js.lower():
        raise ValueError("unexpected KaTeX asset layout")
    return css, js


def render_page(run: str, items: list[dict]) -> str:
    css, js = katex_assets()
    data = json.dumps({"run": run, "items": items}, ensure_ascii=False).replace("</", "<\\/")
    template = (HERE / "review_page.html").read_text()
    return template.replace("/*KATEX_CSS*/", css).replace("/*KATEX_JS*/", js).replace("/*DATA*/", data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=Path, default=HERE / "v1", help="folder with <frame>.jsonl run outputs")
    parser.add_argument("--out", type=Path, default=HERE / "review" / "index.html")
    parser.add_argument("--json", type=Path, help="also write the golden.json item list here")
    parser.add_argument("--selection", type=Path, default=SELECTION, help="JSON list of {id, frame} to review")
    parser.add_argument("--cases", type=Path, default=HERE.parent / "live_eval" / "cases.json",
                        help="case list the run refers to (a private list for private pages)")
    args = parser.parse_args()
    paths = [args.run / f"{frame}.jsonl" for frame in FRAMES if (args.run / f"{frame}.jsonl").exists()]
    rows = [json.loads(line) for path in paths for line in path.read_text().splitlines() if line.strip()]
    cases = load_cases(args.cases)
    if args.json:
        items = [i for i in (item(r, cases) for r in rows) if i]
        args.json.write_text(json.dumps(items, ensure_ascii=False) + "\n")
        print(f"{len(items)} items of {len(rows)} rows -> {args.json}")
    entries = page_items(rows, json.loads(args.selection.read_text()), cases)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_page(args.run.resolve().name, entries))
    explained = sum(1 for e in entries if e["blocks"])
    print(f"{explained}/{len(entries)} explained, {args.out.stat().st_size // 1024} KB -> {args.out}")


if __name__ == "__main__":
    main()
