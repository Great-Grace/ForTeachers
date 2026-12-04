"""Scan-like worksheet for the figure-theme evaluation: the product's print layout, rasterized with mild noise.

Each case's figure is drawn with the product's own scene renderer (`server/diagrams.render`, the same path the PDF,
Word, HWPX and screen renderers use), the paper is typeset by the product's PDF layout (`server/pdf_export` two-column
template, problem head, figure row), and the compiled pages are rasterized at 200 dpi with a small rotation and
grain so the upload goes through the scan flow (no text layer).

Usage: python build_worksheet.py [--cases cases.json] [--out worksheet.pdf] [--seed 45]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "experiments/solution_space") not in sys.path:
    sys.path.append(str(ROOT / "experiments/solution_space"))

from server.diagrams import render
from server.export_document import (
    Figure,
    Para,
    Run,
    Section,
    figure_from_png,
    layout_figure_group,
    question_parts,
)
from server.pdf_export import _compile_typst, font_paths, typst_source
from server.scene_drawing import SceneSpec


def items_for(cases: list[dict], figures: dict[str, bytes]) -> list:
    from server.export_document import Item  # noqa: F401  (the template's item types)

    trig = sum(1 for case in cases if case["id"].startswith("ft-T"))
    items: list = [Section(1), Para("title", [Run("도형 문항 평가 문제지", bold=True)]),
                   Para("meta", [Run(f"삼각함수의 활용 {trig}문항 · 등비급수와 도형 {len(cases) - trig}문항")]),
                   Section(2)]
    for number, case in enumerate(cases, 1):
        points, question = question_parts(case["text"])
        items.append(Para("problem", [Run(str(number), bold=True, accent=True), Run(points or f"{case['points']}점")]))
        items.extend(question)
        items.extend(layout_figure_group([figure_from_png(figures[case["id"]])]))
    return items


def scan_pages(pdf: bytes, seed: int) -> list:
    import pypdfium2 as pdfium
    from PIL import Image, ImageEnhance

    rng = random.Random(seed)
    document = pdfium.PdfDocument(pdf)
    pages = []
    for index in range(len(document)):
        bitmap = document[index].render(scale=200 / 72)
        with bitmap.to_pil() as image:
            page = image.convert("L").convert("RGB")
        # a faint uneven scan background, then grain over the ink as well
        page = ImageEnhance.Brightness(page).enhance(0.985)
        noise = Image.effect_noise(page.size, 9).convert("L")
        noise = noise.point(lambda value: value - 128)  # zero-mean grain
        page = Image.merge("RGB", [Image.eval(channel, lambda value: value) for channel in page.split()])
        page = Image.blend(page, Image.merge("RGB", [noise.point(lambda value: 128 + value * 0.35)] * 3), 0.06)
        page = page.rotate(rng.uniform(-0.35, 0.35), resample=Image.BICUBIC, fillcolor=(250, 250, 248))
        pages.append(page)
    document.close()
    return pages


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=HERE / "cases.json")
    parser.add_argument("--out", type=Path, default=HERE / "worksheet.pdf")
    parser.add_argument("--seed", type=int, default=45)
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text())
    figures = {case["id"]: render(SceneSpec(**case["scene"]), "png") for case in cases}
    items = items_for(cases, figures)

    doc_figures = [item for item in items if isinstance(item, Figure)]
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        paths = {}
        for index, figure in enumerate(doc_figures):
            (root / f"fig_{index}.png").write_bytes(figure.png)
            paths[id(figure)] = f"fig_{index}.png"
        source = typst_source(items, paths)
        pdf = _compile_typst(source, font_paths(), root=root)
    print(f"typeset {len(cases)} problems, {len(doc_figures)} figures, {len(pdf) // 1024} KB")

    pages = scan_pages(pdf, args.seed)
    args.out.write_bytes(b"")  # the PDF writer needs the target to exist first on some platforms
    pages[0].save(args.out, save_all=True, append_images=pages[1:], resolution=200.0, quality=88)
    print(f"{args.out} {args.out.stat().st_size // 1024} KB, {len(pages)} pages at 200 dpi")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
