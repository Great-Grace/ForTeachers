"""Figure and table regions of a page, as the reading model locates them (engine page_figures), and what is made
from them: the page with each region outlined and named for the reader, and the crops."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)

FIGURE_LABELS: frozenset[str] = frozenset({"image", "chart"})
TABLE_LABELS: frozenset[str] = frozenset({"table"})
FONT_PATH: Path = Path(__file__).parent / "fonts" / "Pretendard-Bold.otf"
# A crop keeps this much of the page around its box: enough for anti-aliased edges, not the rule above a figure.
# The reading model, like the layout model before it, sometimes cuts a label at a figure's edge (FIGURE_BOXES_EVAL,
# 2026-12-07: 1 and 2 of 20 figures); a wider margin would take in that rule.
CROP_MARGIN = 0.004


@dataclass(frozen=True)
class FigureBox:
    label: str
    score: float
    crop: tuple[float, float, float, float]
    placement: str = "below"  # "right" when the problem's text runs beside the region on the page (F7)
    problem: str = ""  # the problem number the reader says the region belongs to; "" when it could not tell

    @property
    def is_table(self) -> bool:
        return self.label in TABLE_LABELS


def labelled_boxes(boxes: Sequence[FigureBox]) -> list[tuple[str, FigureBox]]:
    """Each region with the name the reader sees on the page, in reading order: 그림1, 그림2, ... for figures and
    표1, ... for tables."""
    named, counts = [], {"그림": 0, "표": 0}
    for box in sorted(boxes, key=_reading_order_key):
        kind = "표" if box.is_table else "그림"
        counts[kind] += 1
        named.append((f"{kind}{counts[kind]}", box))
    return named


def box_labels(boxes: Sequence[FigureBox]) -> list[str]:
    return [name for name, _ in labelled_boxes(boxes)]


def merge_neighbours(boxes: Sequence[FigureBox], gap: float = 0.03) -> list[FigureBox]:
    """Picture boxes of one row (sharing over half of the shorter one's height, under `gap` of the page width apart)
    as one box: a row of cards or dice that the layout model reads as one small box per item is one figure
    (QA 2026-11-08, sheet 2 확률과 통계 28). Tables are left alone."""
    merged = list(boxes)
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(merged):
            for j in range(i + 1, len(merged)):
                b = merged[j]
                if a.is_table or b.is_table:
                    continue
                overlap = min(a.crop[3], b.crop[3]) - max(a.crop[1], b.crop[1])
                if overlap <= min(a.crop[3] - a.crop[1], b.crop[3] - b.crop[1]) / 2:
                    continue
                if max(a.crop[0], b.crop[0]) - min(a.crop[2], b.crop[2]) > gap:
                    continue
                union = (min(a.crop[0], b.crop[0]), min(a.crop[1], b.crop[1]),
                         max(a.crop[2], b.crop[2]), max(a.crop[3], b.crop[3]))
                merged[i] = FigureBox(a.label, max(a.score, b.score), union,
                                      a.placement if a.placement == b.placement else "below", a.problem or b.problem)
                del merged[j]
                changed = True
                break
            if changed:
                break
    return sorted(merged, key=_reading_order_key)


def _reading_order_key(box: FigureBox) -> tuple[int, float, float]:
    cx = (box.crop[0] + box.crop[2]) / 2.0
    col = 0 if cx < 0.5 else 1
    return (col, box.crop[1], box.crop[0])


def boxes_from_regions(regions: Sequence[dict]) -> list[FigureBox]:
    """The reader's regions ({kind, crop, problem, placement}, engine page_figures.check_regions) as boxes in
    reading order."""
    boxes = []
    for region in regions:
        crop = tuple(float(v) for v in region.get("crop") or ())
        if len(crop) != 4 or crop[0] >= crop[2] or crop[1] >= crop[3]:
            continue
        boxes.append(FigureBox("table" if region.get("kind") == "table" else "image", 1.0, crop,  # type: ignore[arg-type]
                               "right" if region.get("placement") == "right" else "below",
                               str(region.get("problem") or "")))
    return sorted(boxes, key=_reading_order_key)


Locate = Callable[[int, bytes], list[dict]]


def detect_figures(pages: list[bytes], locate: Locate | None = None, progress: Callable[[int], None] | None = None,
                   on_page: Callable[[int, list[FigureBox]], None] | None = None,
                   workers: int = 1) -> list[list[FigureBox]]:
    """Each page's regions, located by `locate(index, png)` (the reading model; none without it), several pages at a
    time. `progress` hears how many pages are done and `on_page` each page's boxes as it is done. An error out of
    `locate` (an absent agent, a spent quota) ends the whole search."""
    if not pages or locate is None:
        return [[] for _ in pages]
    found: dict[int, list[FigureBox]] = {}

    def one(index: int) -> None:
        boxes = boxes_from_regions(locate(index, pages[index]))
        found[index] = boxes
        if on_page is not None:
            on_page(index, boxes)
        if progress is not None:
            progress(len(found))

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(pages))), thread_name_prefix="locate") as pool:
        list(pool.map(one, range(len(pages))))
    return [found.get(index, []) for index in range(len(pages))]


def label_page(png: bytes, boxes: list[FigureBox]) -> bytes:
    """Draw red outline and region names (그림1, 표1, ...) on the image, returning a PNG of the same size."""
    with Image.open(io.BytesIO(png)) as original:
        img_mode = original.mode
        image = original.copy()
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGB")
        w, h = image.size

    draw = ImageDraw.Draw(image)
    font_size = 14
    try:
        font = ImageFont.truetype(str(FONT_PATH), font_size)
    except OSError:
        font = ImageFont.load_default()

    for label_text, box in labelled_boxes(boxes):
        x0 = round(box.crop[0] * w)
        y0 = round(box.crop[1] * h)
        x1 = round(box.crop[2] * w)
        y1 = round(box.crop[3] * h)

        # 3px red outline
        draw.rectangle([x0, y0, x1, y1], outline=(255, 0, 0), width=3)

        bbox = draw.textbbox((0, 0), label_text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]

        pad_x, pad_y = 4, 2
        bx0 = x0
        by0 = y0
        bx1 = x0 + tw + pad_x * 2
        by1 = y0 + th + pad_y * 2

        # White filled background rectangle
        draw.rectangle([bx0, by0, bx1, by1], fill=(255, 255, 255))
        # Text inside rectangle
        draw.text((bx0 + pad_x - bbox[0], by0 + pad_y - bbox[1]), label_text, fill=(255, 0, 0), font=font)

    if img_mode == "RGB" and image.mode != "RGB":
        image = image.convert("RGB")

    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def crop_many(png: bytes, crops: Sequence[tuple[float, float, float, float] | FigureBox]) -> list[bytes]:
    """Crop multiple regions from a single page PNG, decoding the page only once."""
    if not crops:
        return []
    margin = CROP_MARGIN
    results: list[bytes] = []
    with Image.open(io.BytesIO(png)) as image:
        w, h = image.size
        for crop in crops:
            raw_crop = crop.crop if isinstance(crop, FigureBox) else crop
            x0, y0, x1, y1 = raw_crop
            cx0 = max(0.0, x0 - margin)
            cy0 = max(0.0, y0 - margin)
            cx1 = min(1.0, x1 + margin)
            cy1 = min(1.0, y1 + margin)

            left = max(0, min(w - 1, round(cx0 * w)))
            top = max(0, min(h - 1, round(cy0 * h)))
            right = max(left + 1, min(w, round(cx1 * w)))
            bottom = max(top + 1, min(h, round(cy1 * h)))

            cropped = image.crop((left, top, right, bottom))
            output = io.BytesIO()
            cropped.save(output, format="PNG")
            results.append(output.getvalue())
    return results


def crop_png(png: bytes, crop: tuple[float, float, float, float] | FigureBox) -> bytes:
    """Crop region with a 0.4% margin (enough for anti-aliased edges, not the rule above a figure), as PNG."""
    return crop_many(png, [crop])[0]
