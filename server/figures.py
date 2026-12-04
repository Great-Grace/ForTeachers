"""Layout detection and figure labeling using the PP-DocLayoutV2 model."""

from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from server.models import APIError

log = logging.getLogger(__name__)

DETECTION_SEMAPHORE: threading.BoundedSemaphore = threading.BoundedSemaphore(1)

FIGURE_LABELS: frozenset[str] = frozenset({"image", "chart"})
TABLE_LABELS: frozenset[str] = frozenset({"table"})
# Text regions are kept only to place a figure: text beside it (same height, to its left) means the page sets the
# figure to the right of the text, as exam pages do with small tables and diagrams (F7).
TEXT_LABELS: frozenset[str] = frozenset({"text", "display_formula", "inline_formula", "paragraph_title"})
WORKER_LABELS: frozenset[str] = FIGURE_LABELS | TABLE_LABELS | TEXT_LABELS
# A two-column exam page's frame and column rule read as one page-sized table (5 of 18 scanned pages, 2026-10-25);
# a data table is far smaller.
MAX_TABLE_AREA, MAX_TABLE_HEIGHT = 0.2, 0.4
MIN_SCORE: float = 0.5
FONT_PATH: Path = Path(__file__).parent / "fonts" / "Pretendard-Bold.otf"


@dataclass(frozen=True)
class FigureBox:
    label: str
    score: float
    crop: tuple[float, float, float, float]
    placement: str = "below"  # "right" when text sits beside the region on the page (F7)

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


def _placement(region: tuple[float, float, float, float], texts: list[tuple[float, float, float, float]]) -> str:
    """'right' when a text region shares the region's height (over a third of the shorter one) and ends at or before
    its left edge, within the same half of a two-column page; otherwise 'below'."""
    x0, y0, x1, y1 = region
    same_half = (lambda tx0, tx1: (tx0 + tx1) / 2 < 0.5) if (x0 + x1) / 2 < 0.5 else (lambda tx0, tx1: (tx0 + tx1) / 2 >= 0.5)
    for tx0, ty0, tx1, ty1 in texts:
        overlap = min(y1, ty1) - max(y0, ty0)
        if overlap > min(y1 - y0, ty1 - ty0) / 3 and tx1 <= x0 + 0.01 and same_half(tx0, tx1):
            return "right"
    return "below"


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
                                      a.placement if a.placement == b.placement else "below")
                del merged[j]
                changed = True
                break
            if changed:
                break
    return sorted(merged, key=_reading_order_key)


def _worker_command() -> list[str]:
    return [sys.executable, "-m", "server.figure_worker"]


def _reading_order_key(box: FigureBox) -> tuple[int, float, float]:
    cx = (box.crop[0] + box.crop[2]) / 2.0
    col = 0 if cx < 0.5 else 1
    return (col, box.crop[1], box.crop[0])


def boxes_from_worker(payload: Any) -> list[list[FigureBox]]:
    """Parse worker payload, normalize and clamp coordinates, discard degenerate boxes, and sort by reading order."""
    pages_raw: list[Any]
    if isinstance(payload, dict):
        pages_raw = payload.get("pages", [])
    elif isinstance(payload, list):
        pages_raw = payload
    else:
        return []

    result: list[list[FigureBox]] = []
    for page_items in pages_raw:
        if not isinstance(page_items, list):
            result.append([])
            continue
        page_boxes: list[FigureBox] = []
        texts: list[tuple[float, float, float, float]] = []
        for item in page_items:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", ""))
            if label not in WORKER_LABELS:
                continue
            try:
                score = float(item.get("score", 0.0))
            except (TypeError, ValueError):
                continue
            if score < MIN_SCORE:
                continue

            coords = item.get("box") or item.get("coordinate")
            if not coords or not isinstance(coords, (list, tuple)) or len(coords) != 4:
                continue

            try:
                w = float(item.get("width", 1.0))
                h = float(item.get("height", 1.0))
            except (TypeError, ValueError):
                continue
            if w <= 0 or h <= 0:
                continue

            try:
                raw_x0, raw_y0, raw_x1, raw_y1 = (float(c) for c in coords)
            except (TypeError, ValueError):
                continue

            x0 = max(0.0, min(1.0, raw_x0 / w))
            y0 = max(0.0, min(1.0, raw_y0 / h))
            x1 = max(0.0, min(1.0, raw_x1 / w))
            y1 = max(0.0, min(1.0, raw_y1 / h))

            if x0 >= x1 or y0 >= y1:
                # Discard degenerate box
                continue

            if label in TEXT_LABELS:
                texts.append((x0, y0, x1, y1))
            elif label in TABLE_LABELS and ((x1 - x0) * (y1 - y0) > MAX_TABLE_AREA or y1 - y0 > MAX_TABLE_HEIGHT):
                continue
            else:
                page_boxes.append(FigureBox(label=label, score=score, crop=(x0, y0, x1, y1)))

        page_boxes = [FigureBox(box.label, box.score, box.crop, _placement(box.crop, texts)) for box in page_boxes]
        page_boxes.sort(key=_reading_order_key)
        result.append(page_boxes)

    return result


DETECTION_SECONDS = 300.0  # the least a run gets: the worker loads the model once per run
PAGE_SECONDS = 10.0  # a page took 1.2-1.9 s on this Mac's CPU (spec F1); the rest is room for a loaded machine


def detect_figures(pages: list[bytes], cache_dir: Path, timeout: float | None = None,
                   progress: Callable[[int], None] | None = None,
                   on_page: Callable[[int, list[FigureBox]], None] | None = None) -> list[list[FigureBox]]:
    """Detect figure regions in page PNGs using the background worker process. The worker reports each page as it
    is done (one JSON line per page); `progress` gets the number of pages done so far, so a job card can move, and
    `on_page` gets each page's boxes (by its index in `pages`) as soon as it is done, so reading can start on it.
    The whole run's time limit grows with the pages (an upload takes up to 60), never below DETECTION_SECONDS."""
    if not pages:
        return []
    if timeout is None:
        timeout = max(DETECTION_SECONDS, PAGE_SECONDS * len(pages))

    with DETECTION_SEMAPHORE, tempfile.TemporaryDirectory(prefix="forteachers-figures-") as temporary:
        temp_dir = Path(temporary)
        paths: list[str] = []
        for idx, page_bytes in enumerate(pages):
            page_path = temp_dir / f"page_{idx}.png"
            page_path.write_bytes(page_bytes)
            paths.append(str(page_path))

        payload = {"paths": paths, "cache_dir": str(cache_dir)}
        stderr_path = temp_dir / "worker_stderr.log"
        found: dict[int, Any] = {}
        failure: dict | None = None
        timed_out: list[bool] = []

        try:
            with open(stderr_path, "w+t", encoding="utf-8") as stderr_file:
                process = subprocess.Popen(
                    _worker_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr_file, text=True,
                    env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"},
                    cwd=Path(__file__).parent.parent,
                )
        except OSError as exc:
            log.warning("figure detection: worker failed to execute: %s", exc)
            raise APIError(
                503, "figure_detection_unavailable", "그림 찾기를 시작하지 못했어요. 잠시 뒤 다시 시도해 주세요."
            ) from exc

        def expire() -> None:
            timed_out.append(True)
            process.kill()

        timer = threading.Timer(timeout, expire)
        timer.start()
        try:
            assert process.stdin is not None and process.stdout is not None
            try:
                process.stdin.write(json.dumps(payload))
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass  # the worker died early; its exit code and stderr say why below
            for line in process.stdout:
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except ValueError as error:
                    log.warning("figure detection: worker output is not JSON: %s", error)
                    raise APIError(
                        503, "figure_detection_unavailable", "그림 찾기 결과를 읽지 못했어요. 잠시 뒤 다시 시도해 주세요."
                    ) from None
                if not isinstance(item, dict):
                    continue
                if "error" in item:
                    failure = item
                    break
                if "pages" in item:  # a worker answering all pages at once
                    found = dict(enumerate(item.get("pages") or []))
                elif "index" in item:
                    found[int(item["index"])] = item.get("boxes", [])
                    if on_page is not None:
                        on_page(int(item["index"]), boxes_from_worker([found[int(item["index"])]])[0])
                    if progress is not None:
                        progress(len(found))
            process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()

        if timed_out:
            raise APIError(503, "figure_detection_unavailable", "그림 찾기가 시간 안에 끝나지 않았어요.")
        if failure is not None:
            log.warning("figure detection: worker reported %s: %s", failure.get("error"), failure.get("message"))
            raise APIError(503, "figure_detection_unavailable", "그림을 찾지 못했어요. 잠시 뒤 다시 시도해 주세요.")
        if process.returncode != 0:
            tail = ""
            try:
                if stderr_path.exists():
                    with open(stderr_path, "rb") as f:
                        f.seek(0, os.SEEK_END)
                        size = f.tell()
                        f.seek(max(0, size - 2000))
                        tail = f.read().decode("utf-8", errors="replace").strip()
            except OSError:
                tail = ""
            log.warning("figure detection: worker exited with code %s", process.returncode)
            if tail:
                log.warning("figure detection: worker stderr tail: %s", tail)
            raise APIError(
                503, "figure_detection_unavailable", "그림 찾기가 중간에 멈췄어요. 잠시 뒤 다시 시도해 주세요."
            )
        if len(found) < len(pages):
            log.warning("figure detection: worker read %d of %d pages", len(found), len(pages))
            raise APIError(
                503, "figure_detection_unavailable", "그림 찾기가 모든 쪽을 보기 전에 끝났어요. 잠시 뒤 다시 시도해 주세요."
            )

        return boxes_from_worker([found.get(i, []) for i in range(len(pages))])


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
    margin = 0.004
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
