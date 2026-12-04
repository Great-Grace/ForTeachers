"""Bounded deterministic text extraction and disposable PDF/image processing."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Literal

from server.models import APIError, Problem
from server.office import heic_to_png, is_heic, office_kind, office_to_pdf

_log = logging.getLogger(__name__)

ACCEPTED = "PDF·한글(HWP·HWPX)·Word·사진(JPG·PNG·HEIC)·TXT"


@dataclass(frozen=True, slots=True)
class Upload:
    name: str
    kind: Literal["pdf", "image", "text"]
    mime: str
    original: bytes
    page_count: int
    pages: tuple[bytes, ...]
    problems: tuple[Problem, ...]
    # Why pages of this file wait to be read from their images: no text layer (scan), a text layer of unmapped
    # codes, a text layer that lost its math, or a 한글/Word file drawn to PDF; None when the text layer was used.
    unreadable: Literal["scan", "codes", "math", "office", "layer"] | None = None
    # {"kept": "홀수형", "skipped": "짝수형", "pages": [21, ...]} when the file held the same paper in two forms.
    skipped_form: dict | None = None
    # The upload's id, chosen before it is stored when its problems already carry figures that point at it (a HWPX
    # read from its XML: each figure is a page of this upload). None lets the store choose one.
    source_id: str | None = None


HWP_MATH_PUA: dict[int, str] = {
    0xE000: "A", 0xE001: "B", 0xE002: "R", 0xE012: "S",
    0xE03D: "0",
    0xE044: "(", 0xE045: ")", 0xE046: "-", 0xE047: "=", 0xE048: "+",
    0xE04B: "{", 0xE04C: "}", 0xE04D: "*", 0xE04F: ":", 0xE052: ", ",
    0xE055: "<", 0xE056: ">", 0xE05B: "∫", 0xE06D: "/",
    0xE078: "", 0xE079: "", 0xE07A: "", 0xE07B: "",
    0xE09D: "α", 0xE09E: "β", 0xE0AC: "√", 0xE101: "|",
}
# HWP's equation editor also writes letters and digits to the Private Use Area at a fixed offset from their plain
# forms: (first, last, offset).
HWP_MATH_SHIFTS = ((0xE0C5, 0xE0DE, 0xE084), (0xE0E5, 0xE0FE, 0xE084), (0xE034, 0xE03C, 0xE003))


def hwp_math_glyph(code: int) -> bool:
    """A code point of HWP's equation editor, one plain_math_letters maps back to plain math. HWP's symbol fonts
    (bullets, check marks) use the Private Use Area too and are not math."""
    return code in HWP_MATH_PUA or any(first <= code <= last for first, last, _ in HWP_MATH_SHIFTS)


def plain_math_letters(text: str) -> str:
    """PDF math fonts emit Mathematical Italic letters (U+1D400–U+1D7FF), HWP private-use math glyphs (U+E000–U+E110),
    and the minus sign; models and the grammar expect plain x, y and -."""
    import unicodedata
    out: list[str] = []
    for c in text:
        code = ord(c)
        shift = next((offset for first, last, offset in HWP_MATH_SHIFTS if first <= code <= last), None)
        if 0x1D400 <= code <= 0x1D7FF:
            out.append(unicodedata.normalize("NFKC", c))
        elif shift is not None:
            out.append(chr(code - shift))
        elif code in HWP_MATH_PUA:
            out.append(HWP_MATH_PUA[code])
        elif c == "\u2212":
            out.append("-")
        else:
            out.append(c)
    return "".join(out)


def page_text(page) -> str:
    return "\n".join(text for text, _ in page_lines(page))


UNMAPPED_GLYPH = re.compile(r"\(cid:\d+\)")
# Above this share of unmapped glyphs the text layer is not the worksheet's text: the 2026 수능 PDF re-saved through
# macOS Quartz read 46-81% (cid:N) per page (2026-11-06); a readable worksheet with one odd symbol stays near 0.
UNREADABLE_SHARE = 0.05


def unmapped_share(texts) -> float:
    """Share of glyphs a PDF font could not map to Unicode. pdfplumber writes such a glyph as (cid:N): fonts without
    a ToUnicode map (an HWP export re-saved through macOS Quartz keeps its Korean fonts that way) turn every Hangul
    glyph and digit into codes, and those codes must not become a problem's text."""
    unmapped = other = 0
    for text in texts:
        unmapped += len(UNMAPPED_GLYPH.findall(text))
        other += len(re.sub(r"\s", "", UNMAPPED_GLYPH.sub("", text)))
    return unmapped / (unmapped + other) if unmapped else 0.0


HANGUL = re.compile(r"[가-힣]")
DIGITS_ONLY = re.compile(r"^[\d\s.,]+$")
# A text layer that lost its math. HWP's equation editor writes its glyphs to the Private Use Area (digits
# U+E034-U+E03D, the fraction bar U+E06D; hwp_math_glyph), and flattens two-dimensional math into stray lines: a
# numerator above the line, a denominator below, a sum's limits on their own baseline. Measured on the 120 pages of
# the five pilot 수능 PDFs (2026-11-08): the share of equation glyphs was 4.8-49% per page, so every page routes on
# the share alone, and the stacked count 0-19 (median 7); on 17 clean pages (our exporter's fixture PDFs, Typst
# pages of prose, of sequences whose subscripts sit on lines of their own and of a subscript under a square, a
# Helvetica PDF) the share was 0 and the stacked count 0. A prose page with inline x^2 keeps its superscript on the
# line, and a subscript on a line of its own starts at its letter's edge, so both stay on the text path; a page is
# judged alone because a cover or prose page beside math pages should not cost a paid read, and the screen already
# works per page (unreadPages).
PRIVATE_USE_SHARE = 0.02
STACKED_LINES = 2
SCRIPT_GAP = 0.15  # a subscript or superscript starts within this share of the body size from its base glyph


def math_layer(page) -> tuple[float, int]:
    """(share of the page's glyphs that are HWP equation glyphs, count of stacked math lines). A stacked math line
    has no Hangul and is not digits alone, is no larger than the body text, sits within one body size of the line
    above or below it in its column while being small (an exponent, a limit) or short (a numerator or denominator
    at body size), and stacks: see _stacked. Digit-only lines are left out because our exporter draws choice marks
    as small digits under the choice values."""
    chars = [c for c in page.chars if c.get("text", "").strip()]
    if not chars:
        return 0.0, 0
    sizes: dict[float, int] = {}
    for c in chars:
        sizes[round(c["size"], 1)] = sizes.get(round(c["size"], 1), 0) + 1
    body = max(sizes, key=lambda size: sizes[size])
    share = sum(1 for c in chars if hwp_math_glyph(ord(c["text"][0]))) / len(chars)
    stacked = 0
    for left, right in columns(page):
        part = page.crop((left * page.width, 0, right * page.width, page.height), relative=False, strict=False)
        try:
            lines = part.extract_text_lines(return_chars=True)
        except Exception:  # noqa: BLE001 - no layout: no stacked lines in this column
            lines = []
        lines = sorted((line for line in lines if line["text"].strip()), key=lambda line: line["top"])
        for i, line in enumerate(lines):
            found = [c for c in line["chars"] if c.get("text", "").strip()]
            if not found or HANGUL.search(line["text"]) or DIGITS_ONLY.match(line["text"]):
                continue
            if max(c["size"] for c in found) > body * 1.05:
                continue
            small = all(c["size"] <= 0.8 * body for c in found)
            near = [j for j in (i - 1, i + 1) if 0 <= j < len(lines) and abs(lines[j]["top"] - line["top"]) < body]
            if near and (small or len(found) <= 12) and _stacked(found, lines, i, near, body):
                stacked += 1
    return share, stacked


def _stacked(found: list[dict], lines: list[dict], i: int, near: list[int], body: float) -> bool:
    """Whether a math line stacks: some run of its glyphs sits directly above or below a math glyph of a
    neighbouring line or of the line across that neighbour (a numerator over its denominator, a limit under lim, a
    sum's bound over its sign), and that run does not start at the right edge of a neighbour's glyph, which makes
    it a subscript or superscript hanging off its base (a_n, or the 1 under the square in a_1^2)."""
    def visible(line: dict) -> list[dict]:
        return [c for c in line["chars"] if c.get("text", "").strip()]

    around = [c for j in near for c in visible(lines[j])]
    partners = list(around)
    for j in near:
        k = 2 * j - i
        if 0 <= k < len(lines) and abs(lines[k]["top"] - lines[j]["top"]) < body:
            partners.extend(visible(lines[k]))
    partners = [d for d in partners if not HANGUL.match(d["text"])]
    runs: list[list[dict]] = []
    for c in sorted(found, key=lambda c: c["x0"]):
        if runs and c["x0"] - runs[-1][-1]["x1"] <= 0.25 * body:
            runs[-1].append(c)
        else:
            runs.append([c])
    for run in runs:
        start = run[0]["x0"]
        if any(b["x0"] < start and abs(b["x1"] - start) <= SCRIPT_GAP * body for b in around):
            continue
        for c in run:
            for d in partners:
                overlap = min(c["x1"], d["x1"]) - max(c["x0"], d["x0"])
                if overlap > 0 and overlap >= 0.5 * min(c["x1"] - c["x0"], d["x1"] - d["x0"]):
                    return True
    return False


def lost_math(page) -> bool:
    share, stacked = math_layer(page)
    return share >= PRIVATE_USE_SHARE or stacked >= STACKED_LINES


def columns(page) -> list[tuple[float, float]]:
    """The page's text columns as normalized (left, right) spans: two when a vertical gutter runs down the middle of
    the page with text on both sides at the same height (a two-column exam), else one. Lines read across a gutter
    would interleave both columns.

    A bare whitespace band is not enough: a short single-column sheet leaves its right half empty, and a centred
    figure leaves a gap around the middle. The gutter must therefore separate two sides that both hold text on the
    same rows, and the right side must hold a block of lines beside the left side and reach toward the right
    margin. When this stricter rule finds one column but the base rule found two, a column whose only line is one
    problem is still a column: keep base's split when each side starts with a problem head."""
    chars = [c for c in page.chars if c.get("text", "").strip()]
    if len(chars) < 40:
        return [(0.0, 1.0)]
    bins = 200
    seen: list[set[int]] = [set() for _ in range(bins)]
    rows: set[int] = set()
    for c in chars:
        row = min(49, max(0, int((c["top"] + c["bottom"]) / 2 / page.height * 50)))
        rows.add(row)
        for b in range(max(0, int(c["x0"] / page.width * bins)), min(bins, int(c["x1"] / page.width * bins) + 1)):
            seen[b].add(row)
    cover = [len(found) for found in seen]

    def mid_runs(limit: int) -> list[tuple[float, float]]:
        runs, start = [], None
        low, high = int(bins * 0.35), int(bins * 0.65) + 1
        for b in range(low, high):
            if cover[b] <= limit:
                start = b if start is None else start
                continue
            if start is not None and b - start >= 2:
                runs.append((start / bins, b / bins))
            start = None
        if start is not None and high - start >= 2:
            runs.append((start / bins, high / bins))
        return runs

    def head_parts(gutter: float) -> tuple[bool, bool]:
        edge = gutter * page.width
        try:
            lines = page.extract_text_lines(return_chars=True)
        except Exception:  # noqa: BLE001 - no layout: no head evidence
            return False, False
        sides: tuple[list[list[dict]], list[list[dict]]] = ([], [])
        for line in lines:
            found = [c for c in line.get("chars", []) if c.get("text", "").strip()]
            if not found:
                continue
            for side, part in ((0, [c for c in found if (c["x0"] + c["x1"]) / 2 < edge]),
                               (1, [c for c in found if (c["x0"] + c["x1"]) / 2 >= edge])):
                if part:
                    sides[side].append(part)

        def starts_with_head(parts: list[list[dict]]) -> bool:
            if not parts:
                return False
            left = min(c["x0"] for part in parts for c in part)
            for part in parts:
                if re.match(r"\d{1,4}[.)](?!\d)", "".join(c["text"] for c in part)):
                    return True
                if _exporter_head(part, left):
                    return True
            return False

        return starts_with_head(sides[0]), starts_with_head(sides[1])

    def split(gutter: float, loose: bool = False) -> list[tuple[float, float]] | None:
        edge = gutter * page.width
        left_rows: set[int] = set()
        right_rows: set[int] = set()
        right_spans: dict[int, tuple[float, float]] = {}
        for c in chars:
            row = min(49, max(0, int((c["top"] + c["bottom"]) / 2 / page.height * 50)))
            if (c["x0"] + c["x1"]) / 2 < edge:
                left_rows.add(row)
                continue
            right_rows.add(row)
            low, high = right_spans.get(row, (c["x0"], c["x1"]))
            right_spans[row] = (min(low, c["x0"]), max(high, c["x1"]))
        if len(left_rows) < 1 or len(right_rows) < 1:
            return None
        if loose:
            left_head, right_head = head_parts(gutter)
            return [(0.0, gutter), (gutter, 1.0)] if left_head and right_head else None
        if len(left_rows) < 2 or len(right_rows) < 2:
            return None
        blocks: list[list[int]] = []
        for row in sorted(right_rows):
            if blocks and row - blocks[-1][-1] <= 4:
                blocks[-1].append(row)
            else:
                blocks.append([row])
        for block in blocks:
            shared = any(row in left_rows for row in block)
            wide = any(row in right_spans
                       and right_spans[row][1] - right_spans[row][0] >= 0.2 * page.width
                       and right_spans[row][1] >= edge + 0.25 * page.width for row in block)
            if shared and wide:
                return [(0.0, gutter), (gutter, 1.0)]
        return None

    # A title or rule across the page may cross the gutter, and so may the right column's own few lines: try a truly
    # empty band first, then one crossed by a row or two, and take the candidate closest to the page's middle.
    candidates: dict[float, None] = {}
    for limit in sorted({0, 1, max(2, len(rows) // 20)}):
        for start, end in sorted(mid_runs(limit), key=lambda run: abs(sum(run) / 2 - 0.5)):
            # Symmetric two-column pages split at the page's middle; a narrow or asymmetric band splits at its middle.
            gutter = 0.5 if start < 0.5 < end else (start + end) / 2
            candidates[round(gutter, 6)] = None
            found = split(gutter)
            if found is not None:
                return found
    base = _base_columns(page)
    if len(base) == 2:
        # A one-line column has too few rows for the strict rule, yet each side starting with a problem head is the
        # layout evidence base used: keep base's two columns instead of merging both columns into one.
        for gutter in sorted({*candidates, round(base[0][1], 6)}, key=lambda value: abs(value - 0.5)):
            found = split(gutter, loose=True)
            if found is not None:
                return found
    return [(0.0, 1.0)]


def _base_columns(page) -> list[tuple[float, float]]:
    """The base commit's column rule, kept as the floor for one-line columns."""
    chars = [c for c in page.chars if c.get("text", "").strip()]
    if len(chars) < 40:
        return [(0.0, 1.0)]
    bins = 200
    cover = [0] * bins
    for c in chars:
        for b in range(max(0, int(c["x0"] / page.width * bins)), min(bins, int(c["x1"] / page.width * bins) + 1)):
            cover[b] += 1
    quiet = max(1, len(chars) // 200)
    best: tuple[int, int] | None = None
    start = None
    for b in range(int(bins * 0.35), int(bins * 0.65) + 1):
        if b < bins and cover[b] <= quiet:
            start = b if start is None else start
            continue
        if start is not None and (best is None or b - start > best[1] - best[0]):
            best = (start, b)
        start = None
    if best is None or best[1] - best[0] < 2:
        return [(0.0, 1.0)]
    gutter = (best[0] + best[1]) / 2 / bins
    left = sum(1 for c in chars if c["x1"] / page.width <= gutter)
    if min(left, len(chars) - left) < len(chars) * 0.1:
        return [(0.0, 1.0)]
    return [(0.0, gutter), (gutter, 1.0)]


Box = tuple[float, float, float, float]  # (left, top, right, bottom) as fractions of the page


def _column_layout(page) -> tuple[list[tuple[str, float | None]], list[tuple[float, float, int]], list[bool], list[list[Box]]]:
    """The page's lines in reading order, the (left, right, line count) span each run of lines came from, which
    lines are our exporter's number-only problem heads (lines crossing the gutter first, then the left column, then
    the right), and, per line, the boxes of its characters (`_page_layout`), for the bands' content."""
    found = columns(page)
    if len(found) == 1:
        lines, heads, boxes = _page_layout(page)
        return lines, [(0.0, 1.0, len(lines))], heads, boxes
    gutter = found[0][1] * page.width
    try:
        # Two column lines at the same height read as one line; only a line with text at the gutter crosses it.
        # A line that starts with a problem number is two columns' lines merged at the same height, not a heading.
        near = page.width * 0.01
        across = [(line["top"], line["bottom"]) for line in page.extract_text_lines(return_chars=True)
                  if not MARKER.match(line["text"])
                  and any(c["x0"] - near < gutter < c["x1"] + near for c in line.get("chars", [])
                          if c.get("text", "").strip())]
    except Exception:  # noqa: BLE001 - no layout: no lines across the gutter
        across = []

    def in_band(obj) -> bool:
        top = obj.get("top")
        return top is not None and any(t - 0.5 <= top <= b + 0.5 for t, b in across)

    lines: list[tuple[str, float | None]] = []
    spans: list[tuple[float, float, int]] = []
    heads: list[bool] = []
    boxes: list[list[Box]] = []
    if across:
        heading, heading_heads, heading_boxes = _page_layout(
            page.filter(lambda obj: obj.get("object_type") != "char" or in_band(obj)), page.height)
        lines.extend(heading)
        heads.extend(heading_heads)
        boxes.extend(heading_boxes)
        spans.append((0.0, 1.0, len(heading)))
    body = page.filter(lambda obj: obj.get("object_type") != "char" or not in_band(obj)) if across else page
    for left, right in found:
        part = body.crop((left * page.width, 0, right * page.width, page.height), relative=False, strict=False)
        column, column_heads, column_boxes = _page_layout(part, page.height)
        lines.extend(column)
        heads.extend(column_heads)
        boxes.extend(column_boxes)
        spans.append((left, right, len(column)))
    return lines, spans, heads, boxes


def page_lines(page, height: float | None = None) -> list[tuple[str, float | None]]:
    return _page_lines(page, height)[0]


def _page_lines(page, height: float | None = None) -> tuple[list[tuple[str, float | None]], list[bool]]:
    lines, heads, _ = _page_layout(page, height)
    return lines, heads


def _page_layout(page, height: float | None = None) -> tuple[list[tuple[str, float | None]], list[bool], list[list[Box]]]:
    """A PDF page's lines with their tops (normalized to the page height, or to `height` for a column cropped from
    it), superscripts kept as ^ (x² is drawn as a small raised 2, which plain extraction flattens to x2) and math
    letters made plain, which lines are the exporter's own number-only problem head, and each line's character
    boxes as fractions of the whole page (a column cropped from it keeps the page's coordinates). Falls back to
    plain extraction, without positions, head evidence or boxes, if the layout cannot be read."""
    try:
        lines = page.extract_text_lines(return_chars=True)
    except Exception:  # noqa: BLE001 - any pdfplumber layout failure falls back to plain extraction
        plain = [(plain_math_letters(text), None) for text in (page.extract_text() or "").splitlines()]
        return plain, [False] * len(plain), [[] for _ in plain]
    all_chars = [c for c in page.chars if c.get("text", "").strip()]
    left_edge = min((c["x0"] for c in all_chars), default=0.0)
    root = page.root_page
    out, heads, boxes = [], [], []
    for line in lines:
        chars = [c for c in line.get("chars", []) if c.get("text", "").strip()]
        boxes.append([_box(c, root.width, root.height) for c in chars])
        sizes = sorted(c["size"] for c in chars) or [0]
        body = sizes[len(sizes) // 2]
        baseline = sorted(c["bottom"] for c in chars)[len(chars) // 2] if chars else 0
        text, j, raised = [], 0, False
        for ch in line["text"]:
            if ch.isspace() or j >= len(chars) or chars[j]["text"] != ch:
                text.append(ch)
                if not ch.isspace():
                    raised = False
                continue
            c = chars[j]
            j += 1
            superscript = c["size"] < 0.85 * body and baseline - c["bottom"] > 0.2 * body
            if superscript and not raised:
                text.append("^")
            raised = superscript
            text.append(ch)
        out.append((plain_math_letters("".join(text)), max(0.0, min(1.0, line["top"] / (height or page.height)))))
        heads.append(_exporter_head(chars, left_edge))
    return out, heads, boxes


def _box(obj: dict, width: float, height: float) -> Box:
    return (max(0.0, min(1.0, obj["x0"] / width)), max(0.0, min(1.0, obj["top"] / height)),
            max(0.0, min(1.0, obj["x1"] / width)), max(0.0, min(1.0, obj["bottom"] / height)))


def page_drawings(page) -> list[Box]:
    """The boxes of the page's drawn objects (rectangles, lines, curves: a figure, a 보기 box, a table's rules) and
    its images, as fractions of the whole page. Which of them belong to a problem is decided per band in
    `tight_bands`."""
    root = page.root_page
    return [_box(obj, root.width, root.height)
            for kind in ("rects", "lines", "curves", "images") for obj in getattr(page, kind, [])]


EXPORT_HEAD_SIZE = 12.5  # pdf_template.typ draws a problem number at 13 pt
EXPORT_HEAD_COLOR = (0.12156863, 0.47843137, 0.42745098)  # accent #1F7A6D


def _exporter_head(chars: list[dict], left_edge: float) -> bool:
    """Our exporter's problem head: a bare number alone on a line, at the column's text edge, in the 13 pt bold
    accent style. A table cell or figure digit does not share this signature, so it cannot head a problem."""
    if not chars:
        return False
    first = chars[0]
    color = first.get("non_stroking_color")
    font = first.get("fontname") or ""
    return (abs(first["x0"] - left_edge) <= 1.0
            and (first.get("size") or 0.0) >= EXPORT_HEAD_SIZE
            and "Bold" in font and "Semi" not in font
            and isinstance(color, (tuple, list)) and len(color) == 3
            and all(abs(float(value) - accent) <= 0.02 for value, accent in zip(color, EXPORT_HEAD_COLOR)))


def with_regions(problems: list[Problem], lines: list[tuple[str, float | None]],
                 spans: list[tuple[float, float, int]] | None = None,
                 heads: list[bool] | None = None,
                 content: tuple[list[Box], list[Box]] | None = None) -> list[Problem]:
    """Each problem's band of its column (from its number to the next one in that column, or the column's foot),
    tightened to the problem's own content when the page's `content` (`page_content`) is given, as its crop, so the
    teacher sees the problem itself and figures detected on the page go to the problem they sit in. `spans` gives
    each column's (left, right, line count) in reading order; `heads` marks the exporter's layout heads; without
    them only a number with its separator is a head."""
    spans = spans or [(0.0, 1.0, len(lines))]
    heads = heads if heads is not None else [False] * len(lines)
    found = number_marks(lines, spans, heads)
    if not problems or any(top is None for _, top, _ in found) or len(found) not in (len(problems), len(problems) - 1):
        return problems
    marks: list[tuple[float, int]] = [(top, col) for _, top, col in found]  # type: ignore[misc]
    if len(marks) == len(problems) - 1:
        marks = [(0.0, 0), *marks]
    regions = _bands(marks, spans, lines)
    if content is not None:
        regions = tight_bands(regions, *content)
    return [p.model_copy(update={"crop": crop}) if crop[3] > crop[1] else p for p, crop in zip(problems, regions)]


def number_marks(lines: list[tuple[str, float | None]], spans: list[tuple[float, float, int]],
                 heads: list[bool]) -> list[tuple[int, float | None, int]]:
    """Each line that heads a problem, as (number, top, column), in reading order."""
    column = [i for i, (_, _, count) in enumerate(spans) for _ in range(count)]
    marks: list[tuple[int, float | None, int]] = []
    previous: int | None = None
    for i, (text, top) in enumerate(lines):
        found = MARKER.match(text)
        number = _head_number(found, previous, heads[i], not text[found.end():].strip()) if found else None
        if number is not None:
            marks.append((number, top, column[i]))
            previous = number
    return marks


BAND_PAD = 0.003  # the band starts this share of the page above its first glyphs (about 3 pt), so nothing is shaved
STACK_WINDOW = 0.7  # a fragment stacked above the number's line lies within this share of a text line pitch of it
TEXT_LINE = 15  # a line of at least this many characters is body text, not a stacked math fragment
FALLBACK_PITCH = 0.016  # a text line pitch when the page has too few body lines to measure one (11 pt on A4)


def _text_pitch(lines: list[tuple[str, float | None]], spans: list[tuple[float, float, int]]) -> float:
    """The page's text line pitch: the median gap between consecutive body lines of a column. Math fragments
    (a numerator, an exponent) sit a fraction of a pitch from their line and must not pass for the pitch."""
    column = [i for i, (_, _, count) in enumerate(spans) for _ in range(count)]
    body = [(column[i], top) for i, (text, top) in enumerate(lines) if top is not None and len(text.strip()) >= TEXT_LINE]
    gaps = sorted(b - a for (col_a, a), (col_b, b) in pairwise(body) if col_a == col_b and 0 < b - a < 0.05)
    return max(gaps[len(gaps) // 2] if len(gaps) >= 2 else FALLBACK_PITCH, MIN_PITCH)


def _bands(marks: list[tuple[float, int]], spans: list[tuple[float, float, int]],
           lines: list[tuple[str, float | None]]) -> list[tuple[float, float, float, float]]:
    """Each mark's band: its column's width, from just above its first glyphs to the start of the next band in that
    column or the column's foot. A problem's first line often carries a fraction or an exponent whose upper part
    the text layer puts on a line of its own above the number's line (QA 2026-11-17: a numerator shaved off the
    band, and shown under the problem before); a line within STACK_WINDOW of a pitch above the number is that part."""
    column = [i for i, (_, _, count) in enumerate(spans) for _ in range(count)]
    window = STACK_WINDOW * _text_pitch(lines, spans)
    starts = []
    for top, col in marks:
        # Only a short line (a stacked numerator or exponent) is lifted over: a body line in the window is the end of
        # the problem above set close, and belongs to that problem (review 2026-11-18).
        above = [t for i, (text, t) in enumerate(lines) if column[i] == col and t is not None and top - window < t < top
                 and len(text.strip()) < TEXT_LINE]
        starts.append(max(0.0, min([top, *above]) - BAND_PAD))
    regions = []
    for i, ((_, col), start) in enumerate(zip(marks, starts)):
        bottom = starts[i + 1] if i + 1 < len(marks) and marks[i + 1][1] == col else 1.0
        left, right, _ = spans[col]
        regions.append((left, start, right, bottom))
    return regions


MARGIN_X = 0.015  # a tightened band keeps this share of the page width around its content (about 9 pt on A4)
MARGIN_Y = 0.006  # and this share of the page height above and below it (about 5 pt)
COLUMN_REACH = 0.01  # a drawing within this of a column's edges is in that column; a wider one spans the page
EDGE_RULE = 0.01  # a thin rule this close to a column's edge is the column divider or the page frame
FURNITURE_REACH = 0.01  # a rule drawn around a furniture line (the box around a page number) lies within this of it
TALL = 0.3  # a thin rule at a column's edge this share of the page high is the divider; any object over half the page is the frame


def page_content(boxes: list[list[Box]], spans: list[tuple[float, float, int]], furniture: list[bool],
                 drawings: list[Box]) -> tuple[list[Box], list[Box]]:
    """What a page's bands may be tightened to: the boxes of the characters of every line that is not page furniture
    (`page_furniture`: a head, a foot, a page number, the 확인 사항 block), and the drawings that are not drawn
    around a furniture line (the box around a page number), as (characters, drawings) for `tight_bands`."""
    column = [i for i, (_, _, count) in enumerate(spans) for _ in range(count)]
    chars = [box for i, line in enumerate(boxes) if not furniture[i] for box in line]
    strips = []
    for i, line in enumerate(boxes):
        if furniture[i] and line:
            left, right, _ = spans[column[i]]
            strips.append((left, min(b[1] for b in line) - FURNITURE_REACH, right, max(b[3] for b in line) + FURNITURE_REACH))
    return chars, [box for box in drawings if not any(_overlaps(box, strip) for strip in strips)]


def _overlaps(a: Box, b: Box) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def tight_bands(bands: list[Box], chars: list[Box], drawings: list[Box]) -> list[Box]:
    """Each band tightened to the problem's own content, so the source pane shows the problem rather than its column
    down to the next number (review 2026-11-18: a short problem sat small above its blank solving space): the box
    of the characters and the drawings and images whose centre lies in the band, plus a margin, clamped to the
    band. A drawing counts only when it lies in the band's column and is neither the page frame or a rule across
    the page (wider than the column) nor the column divider (a thin rule at the column's edge most of the page
    high). A band holding no content keeps its box."""
    return [_tight_band(band, chars, drawings) for band in bands]


def _tight_band(band: Box, chars: list[Box], drawings: list[Box]) -> Box:
    left, top, right, bottom = band

    def inside(box: Box) -> bool:
        return left <= (box[0] + box[2]) / 2 < right and top <= (box[1] + box[3]) / 2 < bottom

    def drawn(box: Box) -> bool:
        width, height = box[2] - box[0], box[3] - box[1]
        at_edge = min(abs((box[0] + box[2]) / 2 - left), abs((box[0] + box[2]) / 2 - right)) < EDGE_RULE
        return (box[0] >= left - COLUMN_REACH and box[2] <= right + COLUMN_REACH and height <= 0.5
                and not (width < EDGE_RULE and height > TALL and at_edge))

    found = [box for box in chars if inside(box)] + [box for box in drawings if inside(box) and drawn(box)]
    if not found:
        return band
    return (max(left, min(box[0] for box in found) - MARGIN_X), max(top, min(box[1] for box in found) - MARGIN_Y),
            min(right, max(box[2] for box in found) + MARGIN_X), min(bottom, max(box[3] for box in found) + MARGIN_Y))


def page_bands(page) -> dict[int, tuple[float, float, float, float]]:
    """The band each problem number heads on a page whose text layer kept its numbers (a 한글 export whose math is
    in private glyphs, a LibreOffice drawing of a 한글/Word file): the same band `with_regions` gives a text page,
    keyed by number so problems read from the page image can take theirs by number, not by order. Empty when the
    layer shows no number, a number without its height, or a run that does not increase down the columns (a figure
    digit or an answer line taken for a head): a wrong band would be worse than the whole page."""
    return _number_bands(page, tight=True)[1]


def page_regions(page) -> tuple[bool, dict[int, Box]]:
    """For the figure job: whether the text path makes this page's problems (text left after the furniture and the
    math kept, the upload's own routing; a page without text or whose layer lost its math is read from its image,
    and the reader attaches that page's figures itself), and each number's untightened band of its column. That
    band is the problem's territory on the page: a figure found on the page belongs to the problem whose territory
    holds its centre, exactly as before the band shown to the teacher was tightened to the content."""
    return _number_bands(page, tight=False)


def _number_bands(page, tight: bool) -> tuple[bool, dict[int, Box]]:
    lines, spans, heads, boxes = _column_layout(page)
    furniture, _ = page_furniture(lines, spans, set(), heads)
    content = page_content(boxes, spans, furniture, page_drawings(page))
    lines, spans, heads = without_furniture(lines, spans, heads, furniture)
    text = any(line.strip() for line, _ in lines) and not lost_math(page)
    marks = number_marks(lines, spans, heads)
    numbers = [number for number, _, _ in marks]
    if not marks or any(top is None for _, top, _ in marks) or any(b <= a for a, b in pairwise(numbers)):
        return text, {}
    bands = _bands([(top, col) for _, top, col in marks], spans, lines)  # type: ignore[misc]
    if tight:
        bands = tight_bands(bands, *content)
    return text, {number: band for number, band in zip(numbers, bands) if band[3] > band[1]}


def with_bands(problems: list[Problem], bands_by_page: dict[int, dict[int, tuple[float, float, float, float]]]) -> list[Problem]:
    """The problems read from page images with the band their number heads on their page (`page_bands`), for the
    source pane to show the problem alone. A problem keeps no band when it has one already, has no text, its number
    is not a number the layer shows, or the same number was read twice on the page (which one is it?)."""
    out = []
    for problem in problems:
        bands = bands_by_page.get(problem.page) or {}
        try:
            number = int(problem.number)
        except ValueError:
            number = None
        twice = sum(1 for other in problems if other.page == problem.page and other.number == problem.number) > 1
        band = None if number is None or twice or problem.crop is not None or not problem.text.strip() else bands.get(number)
        out.append(problem.model_copy(update={"crop": band}) if band is not None else problem)
    return out


def source_bands(data: bytes, mime: str, pages: list[int]) -> dict[int, dict[int, tuple[float, float, float, float]]]:
    """`page_bands` of the given pages of a stored source, read in the upload worker (the same parser boundary as
    the upload itself). {} for anything but a PDF, and for a file the worker cannot read in time: bands are an aid,
    never a reason to lose a reading."""
    decoded = _ask_worker(data, mime, {"bands": sorted(set(pages))}) if pages else None
    if decoded is None:
        return {}
    return {int(page): {int(number): tuple(band) for number, band in bands.items()}
            for page, bands in decoded.get("bands", {}).items()}


def source_regions(data: bytes, mime: str, pages: list[int]) -> dict[int, tuple[bool, dict[int, Box]]]:
    """`page_regions` of the given pages of a stored source, read in the upload worker: per page, whether the text
    path made its problems and each number's territory. {} for anything but a PDF, and for a file the worker
    cannot read in time."""
    decoded = _ask_worker(data, mime, {"regions": sorted(set(pages))}) if pages else None
    if decoded is None:
        return {}
    return {int(page): (bool(found["text"]), {int(number): tuple(band) for number, band in found["bands"].items()})
            for page, found in decoded.get("regions", {}).items()}


WORKER_TIMEOUT = 30  # seconds the parser child gets for one file


def _run_worker(job: dict) -> subprocess.CompletedProcess[str]:
    """One question to the upload worker (server.upload_worker): a child process with a bare environment, so a
    parser that misbehaves on a hostile file takes down only itself. Raises subprocess.TimeoutExpired."""
    return subprocess.run(
        [sys.executable, "-m", "server.upload_worker"],
        input=json.dumps(job), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WORKER_TIMEOUT,
        env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"},
        cwd=Path(__file__).parent.parent, check=False,
    )


def _ask_worker(data: bytes, mime: str, job: dict) -> dict | None:
    """The upload worker's answer to a question about a stored PDF (`_bands_of`, `_regions_of`), or None when the
    file is not a PDF or the worker could not answer in time (logged, never raised)."""
    if mime != "application/pdf" or not data.startswith(b"%PDF-"):
        return None
    with tempfile.TemporaryDirectory(prefix="forteachers-bands-") as temporary:
        path = Path(temporary) / "original"
        path.write_bytes(data)
        try:
            result = _run_worker({"path": str(path), "mime": mime, **job})
        except subprocess.TimeoutExpired:
            _log.warning("bands.skipped code=processing_timeout bytes=%d", len(data))
            return None
        if result.returncode or len(result.stdout) > 4 * 1024 * 1024:
            _log.warning("bands.skipped code=processing_failed bytes=%d exit=%d", len(data), result.returncode)
            return None
        try:
            decoded = json.loads(result.stdout)
        except ValueError:
            _log.warning("bands.skipped code=processing_failed bytes=%d reason=unreadable output", len(data))
            return None
        if "error" in decoded:
            _log.warning("bands.skipped code=%s reason=%s", decoded["error"], decoded.get("reason", ""))
            return None
        return decoded


MARKER = re.compile(r"(?m)^[ \t]*(\d{1,3})([.)](?:[ \t]+|[ \t]*$)|[ \t]*$)")  # "1. 보기", "2) 보기", "18." alone, or a head "3"
QUESTION = re.compile(r"시오|[?？]|인가|는가|구하|값은|옳은|것은")


def _head_number(found: re.Match[str], previous: int | None, layout_head: bool = False, alone: bool = False) -> int | None:
    """The problem number a marker line heads. A number with its separator and text after it heads a problem as it
    did at base. A number with its separator alone on a line ("18." whose statement starts with a tall sum, so the
    text layer put the rest on other lines) heads one when it continues the sequence; a bare number heads one only
    when the PDF layout proves it is the exporter's own head and it continues the sequence. The first head on a
    page may be any number (a later page of a multi-page paper, or a worksheet numbered from the middle of an
    exam), every later one must follow. A plain-text bare number or a dotted answer line ("12.") stays in its
    problem."""
    number = int(found.group(1))
    in_sequence = previous is None or number == previous + 1
    if found.group(2).strip():
        return number if not alone or in_sequence else None
    if layout_head and in_sequence:
        return number
    return None


def _problems_from_markers(text: str, markers: list[tuple[int, int, int]], page: int,
                           carry: list[str] | None = None) -> list[Problem]:
    """The page's problems from its number markers. `carry` is given on a page that follows a problem: the text
    before the first number (the whole text when there is none) is the end of that problem running over the page
    break, so it goes into `carry` for the caller to append instead of becoming a problem "1" or being dropped."""
    blocks = []

    def keep(part: str) -> None:
        # A page's own heading left above the continuation (a running head the furniture rules kept) stays out.
        lines = part.split("\n")
        while lines and (not lines[0].strip() or (_heading(lines[0]) and not _problem_content(lines[0]))):
            lines.pop(0)
        if "\n".join(lines).strip():
            carry.append("\n".join(lines).strip())  # type: ignore[union-attr]

    if markers:
        prefix = text[:markers[0][0]].strip()
        if carry is not None:
            if prefix:
                keep(prefix)
        # Text before the first number is usually a page title ("2학기 중간 대비 문제지"); only a question stays.
        elif prefix and QUESTION.search(prefix):
            blocks.append((1, prefix))
        for index, (_, end, number) in enumerate(markers):
            stop = markers[index + 1][0] if index + 1 < len(markers) else len(text)
            blocks.append((max(1, number), text[end:stop].strip()))
    elif carry is not None:
        if text.strip():
            keep(text.strip())
    else:
        blocks.append((1, text.strip()))
    if len(blocks) > 100 or any(len(body) > 20000 for _, body in blocks):
        raise APIError(413, "problem_limit", "문항이나 글이 너무 많아요. 문제지를 나누어 올려 주세요.")
    return [Problem(id=uuid.uuid4().hex, number=str(number), text=body, page=page, confirmed=False)
            for number, body in blocks]


def regions(text: str, page: int) -> list[Problem]:
    if len(text) > 100000:
        raise APIError(413, "text_limit", "문제지의 글이 너무 많아요. 나누어 올려 주세요.")
    markers: list[tuple[int, int, int]] = []
    previous: int | None = None
    for found in MARKER.finditer(text):
        alone = not text[found.end():].split("\n", 1)[0].strip()
        number = _head_number(found, previous, alone=alone)
        if number is not None:
            markers.append((found.start(), found.end(), number))
            previous = number
    return _problems_from_markers(text, markers, page)


def _regions_from_lines(lines: list[tuple[str, float | None]], heads: list[bool], page: int,
                        carry: list[str] | None = None) -> list[Problem]:
    text = "\n".join(line for line, _ in lines)
    markers: list[tuple[int, int, int]] = []
    previous: int | None = None
    offset = 0
    for index, (line, _) in enumerate(lines):
        found = MARKER.match(line)
        number = _head_number(found, previous, heads[index], not line[found.end():].strip()) if found else None
        if number is not None:
            markers.append((offset + found.start(), offset + found.end(), number))
            previous = number
        offset += len(line) + 1
    return _problems_from_markers(text, markers, page, carry)


NOTICE = re.compile(r"^\s*[*※＊]\s*확인\s*사항")
CHOICES = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
# A parenthesized label in a heading ("수학 영역(미적분)", "(홀수형)"); only the electives become a subject.
SECTION_TAG = re.compile(r"\(([^()]{2,20})\)")
ELECTIVES = {"확률과통계": "확률과 통계", "미적분": "미적분", "기하": "기하"}
FURNITURE_GAP = 2.0  # a heading sits this many line pitches away from the column's text (text runs at 1-1.5)
FOOT_BAND = 0.85  # a column foot lies in the page's bottom 15%
MIN_PITCH = 0.012  # about 10 pt on A4: stacked math fragments must not pass for the text's line pitch
# A problem's own text: 보기 items and the 보기 box, its points, a condition, a formula, a finished sentence.
BOGI = re.compile(r"^\s*[ㄱ-ㅎ]\s*[.)]|<\s*보\s*기\s*>")
POINTS = re.compile(r"\[\s*\d+(?:\.\d+)?\s*점\s*\]")
CONDITION = re.compile(r"\(\s*단\s*[,，]")
FORMULA = re.compile(r"[=<>≤≥≠±×÷∫∑√^]|[A-Za-z]\s*\(|[A-Za-z\d]\s*[-+−/]\s*[A-Za-z\d]|[A-Za-z]\d")
SENTENCE_END = re.compile(r"다\s*\.")
# A heading: a date line, or a short title with no lone variable letter that does not end like a clause.
DATE = re.compile(r"^\s*\d{4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*[.일]?\s*$")
VARIABLE = re.compile(r"(?<![A-Za-z])[A-Za-z](?![A-Za-z])")
CLAUSE_END = re.compile(r"(?:[,，]|[을를에의며면여때고다])$")
TITLE_LENGTH = 20  # letters and digits in a short title
# A page's foot: a bare page number ("3", "- 3 -", "3 / 20"), a page marker, a copyright line, our exporter's footer.
FOOT = re.compile(r"^\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*$|^\s*\d{1,3}\s*/\s*\d{1,3}\s*$|\d{1,3}\s*쪽|\bpage\s*\d|\bp\.\s*\d"
                  r"|저작권|무단\s*(?:전재|복제|배포)|copyright|[ⓒ©]|ForTeachers\s*·", re.IGNORECASE)


def _problem_content(text: str) -> bool:
    """A line that carries a problem's own text rather than page furniture: a question, choices, a 보기 item, its
    points, a condition, a formula, or a finished sentence."""
    return any(rule.search(text) for rule in (QUESTION, CHOICES, BOGI, POINTS, CONDITION, FORMULA, SENTENCE_END))


def _heading(text: str) -> bool:
    """A line that reads as a heading: a parenthesized section label, a date, or a short title."""
    compact = re.sub(r"\s", "", text)
    if SECTION_TAG.search(text) or DATE.match(text):
        return True
    return (0 < len(compact) <= TITLE_LENGTH and re.search(r"[가-힣A-Za-z]", compact) is not None
            and not VARIABLE.search(text) and not CLAUSE_END.search(compact))


def _numbered(text: str) -> bool:
    """A line that begins with a problem number and its separator ("3." or "3)")."""
    found = MARKER.match(text)
    return bool(found and found.group(2).strip())


def _line_key(text: str, top: float | None) -> tuple[str, float] | None:
    """A line's identity across pages: its text without digits and spaces (page numbers become one key) at its
    height, in 1% bands of the page."""
    if top is None or _numbered(text) or QUESTION.search(text) or CHOICES.search(text):
        return None
    compact = re.sub(r"[\d\s]", "", text)
    if not compact and 0.12 < top < FOOT_BAND:
        return None  # digits in the body (an answer, a table) are not page numbers
    return compact or "#", round(top, 2)


def repeated_lines(pages: list[list[tuple[str, float | None]]]) -> set[tuple[str, float]]:
    """Lines that recur at the same height on at least two pages and on at least half of them: running heads,
    exam titles, copyright lines, page numbers."""
    if len(pages) < 2:
        return set()
    seen: dict[tuple[str, float], set[int]] = {}
    for index, lines in enumerate(pages):
        for text, top in lines:
            key = _line_key(text, top)
            if key is not None:
                seen.setdefault(key, set()).add(index)
    return {key for key, found in seen.items() if len(found) >= max(2, (len(pages) + 1) // 2)}


def page_furniture(lines: list[tuple[str, float | None]], spans: list[tuple[float, float, int]],
                   repeated: set[tuple[str, float]], heads: list[bool] | None = None) -> tuple[list[bool], str | None]:
    """Which lines are the page's furniture rather than problem text, and the section tag the furniture names.
    Furniture is a line repeated across pages (`repeated`); a column's heading (a heading line among the lines
    before its first problem number that a gap of FURNITURE_GAP line pitches sets apart from it, never a line with
    problem content: the top of the right column often continues the left column's last problem); a column's foot
    (its last lines in the bottom band when they read as a page number, a page marker or a copyright line: a gap
    alone is no evidence, a condition or a formula under a figure sits there too); and the 수능 notice block ("*
    확인 사항" to the end of its column). The tag comes from headings and repeated lines only: the notice names the
    next section, not this page's."""
    furniture = [False] * len(lines)
    tops = [top for _, top in lines if top is not None]
    # The line pitch is the median of the smaller half of the gaps: a sparse exam page has more blank gaps than
    # text gaps, and the pitch must come from the text.
    gaps = sorted(b - a for a, b in pairwise(tops) if 0 < b - a < 0.1)
    pitch = max(gaps[len(gaps) // 4] if len(gaps) >= 3 else 0.02, MIN_PITCH)
    named: list[str] = []
    # Text before the page's first problem number is a title on the first page (dropped unless a question) and the
    # end of the previous problem on later pages (see _problems_from_markers' carry); a section it names counts even
    # when it sits close to the text.
    for text, _ in lines:
        if MARKER.match(text):
            break
        if not QUESTION.search(text):
            named.append(text)
    start = 0
    for _, _, count in spans:
        column = list(range(start, start + count))
        start += count
        if not column:
            continue
        for i in column:
            text, top = lines[i]
            if heads and heads[i]:
                continue  # our exporter's own problem head is never furniture
            if _line_key(text, top) in repeated:
                furniture[i] = True
                named.append(text)
        markers = [i for i in column if MARKER.match(lines[i][0])]
        if markers and markers[0] > column[0]:
            # Leading lines down to the last one that a blank gap separates from what follows (a stray exponent
            # line may sit between the heading and the number itself).
            last = None
            for i in range(column[0], markers[0]):
                top, below = lines[i][1], lines[i + 1][1]
                if top is not None and below is not None and below - top >= FURNITURE_GAP * pitch:
                    last = i
            for i in range(column[0], (last if last is not None else column[0] - 1) + 1):
                if _heading(lines[i][0]) and not _problem_content(lines[i][0]):
                    furniture[i] = True
                    named.append(lines[i][0])
        for i in reversed(column):
            if furniture[i]:
                continue  # a repeated line
            text, top = lines[i]
            if top is None or top <= FOOT_BAND or not FOOT.search(text):
                break
            furniture[i] = True
        for i in column:
            if NOTICE.match(lines[i][0]):
                for j in range(i, column[-1] + 1):
                    furniture[j] = True
                break
    return furniture, section_tag(named)


FORM = re.compile(r"(홀|짝)\s*수\s*형")
CHOICE_MARKS = "①②③④⑤"


def second_form_pages(pages: list[list[str]]) -> dict | None:
    """A 수능 original prints the same paper twice, as 홀수형 then 짝수형 (the same problems, choices in another
    order). When a file's pages name both forms, the pages of the form that comes second are left out: reading
    and explaining them would cost the whole paper again (QA 2026-11-09: 40 pages became 92 problems)."""
    forms: list[str | None] = []
    for lines in pages:
        found = {match.group(1) + "수형" for match in map(FORM.search, lines) if match}
        # A page that names no form (or both, such as a cover) belongs to the form of the page before it.
        forms.append(found.pop() if len(found) == 1 else forms[-1] if forms else None)
    named = [form for form in forms if form]
    if len(set(named)) != 2:
        return None
    kept = named[0]
    skipped = next(form for form in named if form != kept)
    return {"kept": kept, "skipped": skipped, "pages": [i + 1 for i, form in enumerate(forms) if form == skipped]}


def skeleton(lines: list[tuple[str, float | None]], heads: list[bool], page: int, subject: str | None) -> list[Problem]:
    """Placeholders for a page whose text layer lost its math but kept its structure: one per printed problem
    number, with the number of circled choices under it. The text itself is read from the page image; the reading
    must come back with exactly these numbers and choice counts, so where one problem ends is decided by the file,
    not by the reader (QA 2026-11-09: a merged 23·24번, an 18번 read as 1번, 45 or 46 problems run to run). A page
    without a readable number run is one bare placeholder, as before."""
    found = _regions_from_lines(lines, heads, page, [])
    numbers = [int(p.number) for p in found]
    if not found or any(b <= a for a, b in pairwise(numbers)):
        return [p.model_copy(update={"subject": subject}) for p in regions("", page)]
    return [Problem(id=uuid.uuid4().hex, number=p.number, text="", page=page, confirmed=False, subject=subject,
                    expectedChoices=len(set(CHOICES.findall(p.text)) & set(CHOICE_MARKS))) for p in found]


def section_tag(texts: list[str]) -> str | None:
    """The 수능 elective a heading names, as the shared contract spells it ("확률과 통계", "미적분", "기하"), with
    any spacing; None when the headings name none. Any other label (a course "(수학 I)", a paper form "(홀수형)")
    names no section: the screen would call every problem by it ("수학 I 1번")."""
    joined = re.sub(r"\s", "", " ".join(texts))
    for compact, name in ELECTIVES.items():
        if compact in joined:
            return name
    return None


def without_furniture(lines: list[tuple[str, float | None]], spans: list[tuple[float, float, int]], heads: list[bool],
                      furniture: list[bool]):
    """The same lines, spans and heads with the furniture lines left out."""
    kept_lines, kept_heads, kept_spans = [], [], []
    start = 0
    for left, right, count in spans:
        kept = [i for i in range(start, start + count) if not furniture[i]]
        start += count
        kept_lines.extend(lines[i] for i in kept)
        kept_heads.extend(heads[i] for i in kept)
        kept_spans.append((left, right, len(kept)))
    return kept_lines, kept_spans, kept_heads


HWPX_MIME = "application/hwp+zip"


def _hwpx_upload(data: bytes, name: str) -> Upload | None:
    """A HWPX's problems read from its XML in the upload worker (server.hwpx_import), or None when the XML gave
    nothing to make problems from (logged), so the caller converts the file instead. A file the reading refuses
    (a declared DTD, too large) is refused here too."""
    source_id = secrets.token_hex(16)
    with tempfile.TemporaryDirectory(prefix="forteachers-hwpx-") as temporary:
        path = Path(temporary) / "original"
        path.write_bytes(data)
        try:
            result = _run_worker({"path": str(path), "mime": HWPX_MIME, "hwpx": source_id})
        except subprocess.TimeoutExpired:
            _log.warning("upload.hwpx_fallback bytes=%d reason=processing_timeout", len(data))
            return None
    if result.returncode or len(result.stdout) > 48 * 1024 * 1024:
        _log.warning("upload.hwpx_fallback bytes=%d exit=%d output=%d", len(data), result.returncode, len(result.stdout))
        return None
    decoded = json.loads(result.stdout)
    if "error" in decoded:
        _log.warning("upload.rejected code=%s mime=%s bytes=%d reason=%s", decoded["error"], HWPX_MIME, len(data),
                     decoded.get("reason", ""))
        if decoded["error"] in ("invalid_source", "extraction_unavailable"):
            return None  # the XML reader itself failed: the converter may still open the file
        raise APIError(decoded["status"], decoded["error"], decoded["message"])
    if "fallback" in decoded:
        _log.warning("upload.hwpx_fallback bytes=%d reason=%s", len(data), decoded["fallback"])
        return None
    problems = tuple(Problem.model_validate_json(json.dumps(p)) for p in decoded["problems"])
    return Upload(name, "text", HWPX_MIME, data, decoded["count"], tuple(base64.b64decode(p) for p in decoded["pages"]),
                  problems, source_id=source_id)


def extract_upload(data: bytes, content_type: str, name: str, text_problems: bool = False) -> Upload:
    """The upload's pages and problems. `text_problems`: make a text PDF's problems from its text layer (the
    route before 2026-11-22, kept as the way back: Config.text_problems) instead of reading every page."""
    if not data:
        raise APIError(422, "empty_upload", "빈 파일이에요. 내용이 있는 파일을 올려 주세요.")
    if len(data) > 20 * 1024 * 1024:
        raise APIError(413, "upload_limit", "파일은 20MB 이하만 올릴 수 있어요.")
    if not name or len(name) > 255 or any(ord(c) < 32 for c in name) or "/" in name or "\\" in name:
        raise APIError(422, "invalid_filename", "파일 이름을 확인해 주세요.")
    mime = content_type.partition(";")[0].lower().strip()
    if mime == "text/plain":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise APIError(422, "invalid_text", "텍스트 파일은 UTF-8로 저장해 올려 주세요.") from None
        if "\x00" in text:
            raise APIError(422, "invalid_text", f"텍스트 파일이 아니에요. {ACCEPTED} 파일을 올려 주세요.")
        return Upload(name, "text", mime, data, 1, (), tuple(regions(text, 1)))
    # A HWPX is read from its own XML first: its text and equations are exact and no page has to be read. When that
    # gives nothing, it goes the way of the other 한글 and Word files: the PDF LibreOffice draws, read page by page
    # from its images. An iPhone photo becomes a PNG. Recognized by content: browsers often send these files
    # without a type.
    office = office_kind(data)
    if office == "hwpx":
        imported = _hwpx_upload(data, name)
        if imported is not None:
            return imported
    if office is not None:
        data, mime = office_to_pdf(data, office), "application/pdf"
    elif is_heic(data):
        data, mime = heic_to_png(data), "image/png"
    signatures = {"application/pdf": b"%PDF-", "image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
    if mime not in signatures or not data.startswith(signatures[mime]):
        raise APIError(415, "unsupported_source", f"지원하지 않는 파일이에요. {ACCEPTED} 파일을 올려 주세요.")
    with tempfile.TemporaryDirectory(prefix="forteachers-upload-") as temporary:
        path = Path(temporary) / "original"
        path.write_bytes(data)
        try:
            result = _run_worker({"path": str(path), "mime": mime, "images": office is not None,
                                  "text_problems": text_problems})
        except subprocess.TimeoutExpired:
            _log.warning("upload.rejected code=processing_timeout mime=%s bytes=%d", mime, len(data))
            raise APIError(422, "processing_timeout", "문제지를 처리하는 데 시간이 너무 오래 걸려요. 쪽 수를 줄여 다시 올려 주세요.") from None
        if result.returncode or len(result.stdout) > 48 * 1024 * 1024:
            _log.warning("upload.rejected code=processing_failed mime=%s bytes=%d exit=%d output=%d",
                         mime, len(data), result.returncode, len(result.stdout))
            raise APIError(422, "processing_failed", "문제지를 처리하지 못했어요. 파일이 손상되지 않았는지 확인해 주세요.")
        decoded = json.loads(result.stdout)
        # The worker's diagnosis for the operator's log: structural parser messages and the exception's type, never
        # the file name, its text or an image. The teacher's message stays the same.
        notes = " | ".join(decoded.get("notes") or [])
        if "error" in decoded:
            _log.warning("upload.rejected code=%s mime=%s bytes=%d reason=%s notes=%s",
                         decoded["error"], mime, len(data), decoded.get("reason", ""), notes)
            raise APIError(decoded["status"], decoded["error"], decoded["message"])
        if notes:
            _log.warning("upload.repaired mime=%s bytes=%d notes=%s", mime, len(data), notes)
        problems = tuple(Problem.model_validate_json(json.dumps(p)) for p in decoded["problems"])
        return Upload(name, "pdf" if mime == "application/pdf" else "image", mime, data,
                      decoded["count"], tuple(base64.b64decode(p) for p in decoded["pages"]), problems,
                      decoded.get("unreadable"), decoded.get("skipped_form"))

