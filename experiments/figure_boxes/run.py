"""Where are the figures on a scanned page: the layout model (PP-DocLayoutV2) against the reading model.

The page set is the figure-theme worksheet (experiments/live_eval/figure_theme, our own problems and figures) typeset
by the product's PDF layout, every third figure set beside its text, and scanned the way build_worksheet.py scans it.
Typesetting it a second time with each figure replaced by a block of its own colour gives the true position of every
figure; the clean page gives the tight box around its ink. Nothing here reads anyone else's paper.

    PY=server/.venv/bin/python
    $PY experiments/figure_boxes/run.py pages  --out DIR               # free: page PNGs + truth.json
    $PY experiments/figure_boxes/run.py paddle --pages DIR             # free, local; the first run downloads the
                                                                       #   layout model's weights (about 212 MB)
    $PY experiments/figure_boxes/run.py ai     --pages DIR --dry-run   # free: what would be sent
    $PY experiments/figure_boxes/run.py ai     --pages DIR --fake      # free: jittered truth, to check the flow
    $PY experiments/figure_boxes/run.py ai     --pages DIR --model sonnet --cap 1.0   # PAID: claude -p, one call a page
    $PY experiments/figure_boxes/run.py score  --pages DIR             # free: every *.json prediction in DIR

`ai` asks for each figure's box, the problem it belongs to and whether the text runs beside it, one `claude -p` call
per page through the worker's own Claude backend (agent/worker.py). Costs are token-equivalent (subscription), not
billed amounts. A paid run needs the administrator's approval each time.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (HERE, ROOT, ROOT / "agent", ROOT / "experiments" / "live_eval"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from boxes import color_rects, ink_rect, mask_colors, normalized, score

CASES = ROOT / "experiments" / "live_eval" / "figure_theme" / "cases.json"
DPI = 200
SIDE_EVERY = 3

INSTRUCTIONS = (
    "This is one scanned page of a Korean math exam. Find every figure on it: a drawing, diagram, graph, chart or "
    "picture. Text, formulas, answer choices written as text, data tables, boxes drawn around conditions, headers and "
    "page numbers are not figures. For each figure give box = [x0, y0, x1, y1] in the coordinate frame the input "
    "names, tight around the figure's ink: include its own labels (point names, lengths, angle marks, axis names) and "
    "leave out the problem's text. problem: the number of the problem the figure belongs to, as printed on the page "
    "(e.g. \"3\"); \"\" when you cannot tell. placement: \"right\" when that problem's text runs beside the figure, "
    "to its left; \"below\" otherwise. List the figures in reading order: the left column from top to bottom, then "
    "the right column. figures is [] when the page has none.")
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["figures"], "properties": {"figures": {
    "type": "array", "items": {"type": "object", "additionalProperties": False,
                               "required": ["box", "problem", "placement"], "properties": {
        "box": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
        "problem": {"type": "string"}, "placement": {"type": "string", "enum": ["right", "below"]}}}}}}


# ---- pages -----------------------------------------------------------------------------------------------------

def build_pages(out: Path, seed: int, side_every: int) -> dict:
    from figure_theme.build_worksheet import scan_pages
    from PIL import Image

    from server.diagrams import render
    from server.export_document import (
        Figure,
        Para,
        Run,
        Section,
        figure_from_png,
        layout_figure_group,
        question_parts,
        side_figure,
    )
    from server.pdf_export import _compile_typst, font_paths, typst_source
    from server.scene_drawing import SceneSpec

    cases = json.loads(CASES.read_text(encoding="utf-8"))
    items: list = [Section(1), Para("title", [Run("도형 문항 평가 문제지", bold=True)]), Section(2)]
    figures: list[dict] = []
    for number, case in enumerate(cases, 1):
        points, question = question_parts(case["text"])
        items.append(Para("problem", [Run(str(number), bold=True, accent=True), Run(points or f"{case['points']}점")]))
        items.extend(question)
        figure = figure_from_png(render(SceneSpec(**case["scene"]), "png"))
        beside = bool(side_every) and number % side_every == 0
        items.extend([side_figure(figure)] if beside else layout_figure_group([figure]))
        figures.append({"id": case["id"], "problem": str(number), "placement": "right" if beside else "below"})

    placed = [item for item in items if isinstance(item, Figure)]
    colors = mask_colors(len(placed))
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        paths = {id(figure): f"fig_{index}.png" for index, figure in enumerate(placed)}
        for index, figure in enumerate(placed):
            (root / paths[id(figure)]).write_bytes(figure.png)
        source = typst_source(items, paths)
        pdf = _compile_typst(source, font_paths(), root=root)
        for index, figure in enumerate(placed):  # the same layout, each figure a block of its own colour
            with Image.open(root / paths[id(figure)]) as image:
                Image.new("RGB", image.size, colors[index]).save(root / paths[id(figure)])
        mask_pdf = _compile_typst(source, font_paths(), root=root)

    scanned = scan_pages(pdf, seed)
    rng = random.Random(seed)  # scan_pages draws one rotation a page from this sequence
    angles = [rng.uniform(-0.35, 0.35) for _ in scanned]
    clean, masks = _raster(pdf, angles, smooth=True), _raster(mask_pdf, angles, smooth=False)

    out.mkdir(parents=True, exist_ok=True)
    truth_pages = []
    for index, (page, plain, mask) in enumerate(zip(scanned, clean, masks, strict=True)):
        page.save(out / f"page-{index + 1:02d}.png")
        width, height = page.size
        found = []
        for figure_index, rect in sorted(color_rects(mask, colors).items(), key=lambda item: item[0]):
            ink = ink_rect(plain, rect)
            found.append({**figures[figure_index], "rect": normalized(rect, width, height),
                          "ink": normalized(ink, width, height)})
        truth_pages.append({"page": index + 1, "file": f"page-{index + 1:02d}.png", "width": width,
                            "height": height, "figures": found})
    truth = {"cases": str(CASES.relative_to(ROOT)), "seed": seed, "side_every": side_every, "dpi": DPI,
             "pages": truth_pages}
    (out / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
    placed_count = sum(len(page["figures"]) for page in truth_pages)
    print(f"{len(truth_pages)} pages, {placed_count}/{len(cases)} figures located -> {out}")
    return truth


def _raster(pdf: bytes, angles: list[float], smooth: bool) -> list:
    import pypdfium2 as pdfium
    from PIL import Image

    document = pdfium.PdfDocument(pdf)
    pages = []
    for index in range(len(document)):
        with document[index].render(scale=DPI / 72).to_pil() as image:
            page = image.convert("RGB")
        pages.append(page.rotate(angles[index], resample=Image.BICUBIC if smooth else Image.NEAREST,
                                 fillcolor=(255, 255, 255)))
    document.close()
    return pages


# ---- predictions -----------------------------------------------------------------------------------------------

def load_truth(pages: Path) -> dict:
    return json.loads((pages / "truth.json").read_text(encoding="utf-8"))


def paddle(pages: Path, cache: Path | None) -> dict:
    from server.figures import detect_figures, merge_neighbours

    truth = load_truth(pages)
    pngs = [(pages / page["file"]).read_bytes() for page in truth["pages"]]
    started = time.monotonic()
    found = detect_figures(pngs, cache_dir=cache or (Path.home() / ".cache" / "forteachers-figure-boxes"))
    seconds = time.monotonic() - started
    out = {"source": "paddle", "model": "PP-DocLayoutV2", "seconds": round(seconds, 1), "pages": [
        {"page": page["page"], "figures": [{"box": list(box.crop), "problem": None, "placement": box.placement}
                                           for box in merge_neighbours(boxes) if not box.is_table]}
        for page, boxes in zip(truth["pages"], found, strict=True)]}
    (pages / "paddle.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"paddle: {sum(len(p['figures']) for p in out['pages'])} boxes in {seconds:.1f}s -> {pages / 'paddle.json'}")
    return out


def frame(width: int, height: int, coords: str) -> str:
    if coords == "norm":
        return "0 to 1000 across the page's width and down its height; origin at the top-left corner, x right, y down"
    return f"pixels of this image, {width} wide and {height} high; origin at the top-left corner, x right, y down"


def page_image(path: Path, max_edge: int) -> tuple[bytes, int, int]:
    import io

    from PIL import Image

    with Image.open(path) as image:
        page = image.convert("RGB")
    scale = min(1.0, max_edge / max(page.size))
    if scale < 1.0:
        page = page.resize((round(page.width * scale), round(page.height * scale)), Image.LANCZOS)
    buffer = io.BytesIO()
    page.save(buffer, "PNG", optimize=True)
    return buffer.getvalue(), page.width, page.height


def from_answer(output: dict, width: int, height: int, coords: str) -> list[dict]:
    span_w, span_h = (1000, 1000) if coords == "norm" else (width, height)
    figures = []
    for figure in output.get("figures") or []:
        box = normalized(figure.get("box") or [], span_w, span_h)
        if box:
            figures.append({"box": list(box), "problem": str(figure.get("problem") or ""),
                            "placement": figure.get("placement")})
    return figures


def fake(pages: Path, seed: int = 7) -> dict:
    """Truth with a few percent of jitter, one figure dropped and one problem number wrong: checks the flow free."""
    rng, truth = random.Random(seed), load_truth(pages)
    out = {"source": "fake", "model": "jittered-truth", "pages": []}
    for page_index, page in enumerate(truth["pages"]):
        figures = []
        for index, figure in enumerate(page["figures"]):
            if page_index == 0 and index == 0:
                continue
            x0, y0, x1, y1 = figure["ink"]
            w, h = x1 - x0, y1 - y0
            box = [x0 + rng.uniform(-0.06, 0.04) * w, y0 + rng.uniform(-0.06, 0.04) * h,
                   x1 + rng.uniform(-0.04, 0.06) * w, y1 + rng.uniform(-0.04, 0.06) * h]
            problem = figure["problem"] if (page_index, index) != (0, 1) else "0"
            figures.append({"box": box, "problem": problem, "placement": figure["placement"]})
        out["pages"].append({"page": page["page"], "figures": figures})
    (pages / "fake.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"fake -> {pages / 'fake.json'}")
    return out


def ai(pages: Path, model: str, effort: str | None, coords: str, max_edge: int, cap: float, dry_run: bool,
       timeout: float) -> dict | None:
    truth = load_truth(pages)
    first, width, height = page_image(pages / truth["pages"][0]["file"], max_edge)
    if dry_run:
        print(f"{len(truth['pages'])} calls of claude -p --model {model}" + (f" --effort {effort}" if effort else ""))
        print(f"image {width}x{height} PNG ({len(first) // 1024} KB) per page; cap ${cap:.2f} (token-equivalent)")
        print("\n[system]\n" + INSTRUCTIONS + "\n\n[input]\n" + json.dumps({"coordinates": frame(width, height, coords)},
                                                                         ensure_ascii=False))
        print("\n[schema]\n" + json.dumps(SCHEMA))
        return None

    import worker

    backend = worker.Claude(model, timeout)
    name = f"ai-{model}-{coords}" + (f"-{effort}" if effort else "")
    out = {"source": "ai", "model": model, "effort": effort, "coords": coords, "max_edge": max_edge, "pages": [],
           "calls": [], "cost_usd": 0.0}
    for page in truth["pages"]:
        most = max((call["cost_usd"] or 0 for call in out["calls"]), default=0.0)
        if out["cost_usd"] + most > cap:
            print(f"stopping before page {page['page']}: ${out['cost_usd']:.3f} spent, cap ${cap:.2f}")
            break
        png, width, height = page_image(pages / page["file"], max_edge)
        request = {"stage": "figure_boxes", "request_key": f"figure_boxes:{page['file']}", "instructions": INSTRUCTIONS,
                   "input": json.dumps({"coordinates": frame(width, height, coords)}, ensure_ascii=False),
                   "schema": SCHEMA, "hint": {"model": model, "effort": effort}}
        started = time.monotonic()
        try:
            answer = backend.answer(request, (png, "image/png"))
        except worker.WorkerError as error:
            print(f"page {page['page']}: {error.code} {error}")
            out["calls"].append({"page": page["page"], "error": error.code, "cost_usd": None})
            if error.code == "quota":
                break
            continue
        usage = answer.get("usage") or {}
        details = usage.get("input_tokens_details") or {}
        cost = worker.price({"model": answer.get("model"), "input_tokens": usage.get("input_tokens"),
                             "output_tokens": usage.get("output_tokens"), "cached_tokens": details.get("cached_tokens"),
                             "write_tokens": details.get("cache_write_tokens")})
        out["cost_usd"] = round(out["cost_usd"] + (cost or 0), 4)
        out["calls"].append({"page": page["page"], "model": answer.get("model"), "seconds": round(time.monotonic() - started, 1),
                             "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
                             "cost_usd": cost})
        out["pages"].append({"page": page["page"], "figures": from_answer(answer["output"], width, height, coords)})
        print(f"page {page['page']}: {len(out['pages'][-1]['figures'])} figures, ${cost or 0:.4f}")
        (pages / f"{name}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{name}: ${out['cost_usd']:.3f} token-equivalent -> {pages / (name + '.json')}")
    return out


# ---- score -----------------------------------------------------------------------------------------------------

def report(pages: Path, names: list[str]) -> list[dict]:
    truth = load_truth(pages)
    files = [pages / name for name in names] if names else sorted(p for p in pages.glob("*.json") if p.name != "truth.json")
    results = []
    print("| 출처 | 찾음 | 빠뜨림 | 헛잡음 | 평균 IoU | 최소 IoU | 잉크 다 담음 | 평균 담은 비율 | 문항 번호 | 배치 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for file in files:
        predicted = json.loads(file.read_text(encoding="utf-8"))
        result = score(truth["pages"], predicted["pages"])
        t = result["totals"]
        cell = lambda value: "-" if value is None else value
        print(f"| {file.stem} | {t['found']}/{t['figures']} | {len(t['missed'])} | {t['extra']} | {cell(t['mean_iou'])} | "
              f"{cell(t['min_iou'])} | {t['full_keep']}/{t['found']} | {cell(t['mean_kept'])} | {cell(t['problem_ok'])} | "
              f"{cell(t['placement_ok'])} |")
        results.append({"source": file.stem, **result})
    (pages / "score.out").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("pages")
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--seed", type=int, default=45)
    build.add_argument("--side-every", type=int, default=SIDE_EVERY)
    layout = commands.add_parser("paddle")
    layout.add_argument("--pages", type=Path, required=True)
    layout.add_argument("--cache", type=Path)
    model = commands.add_parser("ai")
    model.add_argument("--pages", type=Path, required=True)
    model.add_argument("--model", default="sonnet", choices=("haiku", "sonnet", "opus"))
    model.add_argument("--effort", choices=("low", "medium", "high"))
    model.add_argument("--coords", default="px", choices=("px", "norm"))
    model.add_argument("--max-edge", type=int, default=1568)
    model.add_argument("--cap", type=float, default=0.0, help="USD token-equivalent; the run stops before passing it")
    model.add_argument("--timeout", type=float, default=300)
    model.add_argument("--dry-run", action="store_true")
    model.add_argument("--fake", action="store_true")
    scoring = commands.add_parser("score")
    scoring.add_argument("--pages", type=Path, required=True)
    scoring.add_argument("names", nargs="*")
    args = parser.parse_args(argv)

    if args.command == "pages":
        build_pages(args.out, args.seed, args.side_every)
    elif args.command == "paddle":
        paddle(args.pages, args.cache)
    elif args.command == "ai" and args.fake:
        fake(args.pages)
    elif args.command == "ai":
        if not args.dry_run and args.cap <= 0:
            parser.error("a paid run needs --cap (USD, token-equivalent)")
        ai(args.pages, args.model, args.effort, args.coords, args.max_edge, args.cap, args.dry_run, args.timeout)
    else:
        report(args.pages, args.names)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
