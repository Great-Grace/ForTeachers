"""Scoring figure boxes against the true figure positions (pure: PIL only, no model, no layout model).

Boxes are normalized (x0, y0, x1, y1) in [0, 1] of the page, origin top-left. A truth figure carries `ink`, the
tight box around the drawing's own ink, and the printed problem number and placement; a prediction carries `box` and,
when its source knows them, `problem` and `placement`.
"""

from __future__ import annotations

import colorsys
from collections.abc import Sequence

from PIL import Image, ImageChops

Box = tuple[float, float, float, float]

CROP_MARGIN = 0.004  # server/figures.crop_many pads every crop by this much of the page
MIN_IOU = 0.1        # a prediction this far off is not the same figure
FULL_KEEP = 0.99     # a crop that keeps this much of the figure's ink loses nothing a reader would miss


def area(box: Box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def intersection(a: Box, b: Box) -> float:
    return area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def iou(a: Box, b: Box) -> float:
    shared = intersection(a, b)
    union = area(a) + area(b) - shared
    return shared / union if union > 0 else 0.0


def kept(ink: Box, crop: Box, margin: float = CROP_MARGIN) -> float:
    """The share of the figure's ink inside the crop the product would cut from this box."""
    padded = (crop[0] - margin, crop[1] - margin, crop[2] + margin, crop[3] + margin)
    return intersection(ink, padded) / area(ink) if area(ink) > 0 else 0.0


def normalized(box: Sequence[float], width: float, height: float) -> Box | None:
    """A box given in a width x height frame as a clamped, ordered page box; None when it has no area."""
    if len(box) != 4 or width <= 0 or height <= 0:
        return None
    x0, x1 = sorted((float(box[0]) / width, float(box[2]) / width))
    y0, y1 = sorted((float(box[1]) / height, float(box[3]) / height))
    clamped = (min(max(x0, 0.0), 1.0), min(max(y0, 0.0), 1.0), min(max(x1, 0.0), 1.0), min(max(y1, 0.0), 1.0))
    return clamped if area(clamped) > 0 else None


def match(truth: Sequence[Box], predicted: Sequence[Box]) -> list[tuple[int, int]]:
    """(truth index, prediction index) pairs, best overlap first, each side used once."""
    pairs = sorted(((iou(t, p), i, j) for i, t in enumerate(truth) for j, p in enumerate(predicted)), reverse=True)
    used_t, used_p, out = set(), set(), []
    for overlap, i, j in pairs:
        if overlap < MIN_IOU or i in used_t or j in used_p:
            continue
        used_t.add(i)
        used_p.add(j)
        out.append((i, j))
    return sorted(out)


def score(truth_pages: list[dict], predicted_pages: list[dict]) -> dict:
    """Per-figure rows and totals for one source. Pages are matched by their `page` index."""
    by_page = {page["page"]: page.get("figures") or [] for page in predicted_pages}
    rows, extra = [], 0
    for page in truth_pages:
        truth, predicted = page["figures"], by_page.get(page["page"], [])
        pairs = dict(match([tuple(t["ink"]) for t in truth], [tuple(p["box"]) for p in predicted]))
        extra += len(predicted) - len(pairs)
        for i, figure in enumerate(truth):
            row = {"page": page["page"], "id": figure["id"], "problem": figure["problem"],
                   "placement": figure["placement"], "found": i in pairs}
            if i in pairs:
                guess = predicted[pairs[i]]
                ink, box = tuple(figure["ink"]), tuple(guess["box"])
                row.update(iou=round(iou(ink, box), 3), kept=round(kept(ink, box), 3),
                           excess=round(area(box) / area(ink) - 1, 3) if area(ink) else None,
                           problem_ok=None if guess.get("problem") is None else str(guess["problem"]) == figure["problem"],
                           placement_ok=None if guess.get("placement") is None else guess["placement"] == figure["placement"])
            rows.append(row)
    return {"rows": rows, "totals": totals(rows, extra)}


def totals(rows: list[dict], extra: int) -> dict:
    found = [row for row in rows if row["found"]]

    def share(key: str) -> float | None:
        judged = [row[key] for row in found if row.get(key) is not None]
        return round(sum(judged) / len(judged), 3) if judged else None

    return {"figures": len(rows), "found": len(found), "missed": [row["id"] for row in rows if not row["found"]],
            "extra": extra,
            "mean_iou": round(sum(row["iou"] for row in found) / len(found), 3) if found else None,
            "min_iou": min((row["iou"] for row in found), default=None),
            "full_keep": sum(row["kept"] >= FULL_KEEP for row in found),
            "mean_kept": round(sum(row["kept"] for row in found) / len(found), 3) if found else None,
            "problem_ok": share("problem_ok"), "placement_ok": share("placement_ok")}


def mask_colors(count: int) -> list[tuple[int, int, int]]:
    """`count` fully saturated colours far enough apart to tell apart after rendering; never grey, so text is never
    mistaken for a figure."""
    return [tuple(round(channel * 255) for channel in colorsys.hsv_to_rgb(index / count, 1.0, 1.0))
            for index in range(count)]


def color_rects(mask: Image.Image, colors: Sequence[tuple[int, int, int]], tolerance: int = 40) -> dict[int, Box]:
    """Each colour's bounding box (pixels) on a rendered mask page, by its index in `colors`; absent colours left out."""
    rgb = mask.convert("RGB")
    found = {}
    for index, color in enumerate(colors):
        red, green, blue = ImageChops.difference(rgb, Image.new("RGB", rgb.size, color)).split()
        farthest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        bbox = farthest.point(lambda value: 255 if value <= tolerance else 0).getbbox()
        if bbox:
            found[index] = tuple(float(v) for v in bbox)
    return found


def ink_rect(page: Image.Image, rect: Box, threshold: int = 200) -> Box:
    """The tight box (pixels) around the dark pixels inside `rect` on a clean page; `rect` itself when it is blank."""
    left, top = int(rect[0]), int(rect[1])
    region = page.convert("L").crop((left, top, int(rect[2]), int(rect[3])))
    bbox = region.point(lambda value: 255 if value < threshold else 0).getbbox()
    if not bbox:
        return rect
    return (left + bbox[0], top + bbox[1], left + bbox[2], top + bbox[3])
