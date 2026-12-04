"""A page reading as stored problems: pure functions from what the reader returned to the API models."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from typing import Literal

from server import sources
from server.export_document import double_dollar_blocks
from server.figures import FigureBox, labelled_boxes
from server.models import GraphChoice, GraphChoiceShape, Problem, Worksheet
from server.stage_contracts import Asset, SourceRef, TableBlock

CIRCLED = "①②③④⑤"


def _graph_choice(raw: object) -> GraphChoice | None:
    """Transcription's checked graph_choice (engine keys) as the API model; unread or malformed means none."""
    if not isinstance(raw, dict):
        return None
    try:
        return GraphChoice(variable=raw["var"], rangeStart=raw["from"], rangeEnd=raw["to"], choices=[
            GraphChoiceShape(label=c["label"], start=c["start"], endVsStart=c["end_vs_start"], monotonic=c["monotonic"],
                             concavity=list(c["concavity"])) for c in raw["choices"]])
    except (KeyError, TypeError, ValueError):
        return None


def _label_number(label: str) -> int:
    m = re.search(r"\d+", label)
    return int(m.group(0)) if m else 0


def page_anchors(worksheet: Worksheet | None, page: int) -> list[dict] | None:
    """The numbers and choice counts the upload's text layer showed for the page (its placeholders), or None when
    the page has none: a scan, or a page whose layer had no readable number run."""
    waiting = [p for p in (worksheet.problems if worksheet else []) if p.page == page]
    if not waiting or any(p.expectedChoices is None or p.text.strip() for p in waiting):
        return None
    return [{"number": p.number, "choices": p.expectedChoices} for p in waiting]


def inline_math(text: str) -> str:
    """The page reader sometimes writes `$$x$$`; the stored text uses `$x$` throughout. Only the delimiters change
    (and line breaks inside the block, so the question still splits into its printed lines): a formula inside a
    sentence stays inside it, one alone on its line stays on its line. Which `$$` marks make a block is
    `double_dollar_blocks`: flush inline formulas and a block holding a `$` are left as written."""
    out, at = [], 0
    for start, end in double_dollar_blocks(text):
        out.append(text[at:start] + "$" + re.sub(r"\s*\n\s*", " ", text[start + 2:end - 2].strip()) + "$")
        at = end
    return "".join(out) + text[at:]


def _side(box: FigureBox) -> Literal["right", "below"]:
    return "right" if box.placement == "right" else "below"


def _figure_assets(labels: list, boxes: dict[str, FigureBox], page_png: bytes, problem_id: str,
                   ref: Callable[[FigureBox], SourceRef]) -> dict[str, Asset]:
    """The figures the reader named that the page has a box for, each as an asset cropped from the page, in the
    labels' order (kind, then number)."""
    matched = [label for label in sorted(dict.fromkeys(labels), key=lambda name: (name[0], _label_number(name)))
               if label in boxes]
    if not matched:
        return {}
    return dict(zip(matched, sources.new_assets(page_png, problem_id, [ref(boxes[label]) for label in matched])))


def _table_blocks(tables: list, boxes: dict[str, FigureBox],
                  ref: Callable[[FigureBox], SourceRef]) -> list[tuple[TableBlock, FigureBox]]:
    """The data tables the reader copied whose label the page has a box for, each with that box."""
    found: list[tuple[TableBlock, FigureBox]] = []
    for table in tables:
        box = boxes.get(table.get("label", "")) if isinstance(table, dict) else None
        if box is None:
            continue
        found.append((TableBlock(id=uuid.uuid4().hex, kind="table", rows=table["rows"], sourceRefs=[ref(box)]), box))
    return found


def _choices(choices: list, figure_labels: set, assets: dict[str, Asset]) -> tuple[dict[str, str], list[str]]:
    """(caption per figure that is a choice, the other choices with their markers)."""
    captions: dict[str, str] = {}
    kept: list[str] = []
    for i, choice in enumerate(choices):
        marker = CIRCLED[i] if i < len(CIRCLED) else f"({i + 1})"
        name = str(choice).strip()
        if name in figure_labels or choice in figure_labels:
            asset = assets.get(name) or assets.get(choice)
            if asset:
                captions[asset.id] = marker
        else:
            kept.append(f"{marker} {choice}")
    return captions, kept


def transcribed_problem(raw: dict, index: int, page: int, page_png: bytes, boxes: list[FigureBox],
                        source_id: str | None, document_hash: str | None) -> Problem:
    """One transcribed problem as a Problem: its figures become assets cropped from the page, a choice that is a
    figure becomes that figure's caption (①, ②, ...), the other choices are appended to the text, and a data table
    becomes a table block. Each figure and table keeps where the page set it (F7)."""
    number = raw.get("number")
    number_text = str(number).strip() if number is not None and str(number).strip() else str(index)
    text = raw.get("text", "")
    problem_id = uuid.uuid4().hex
    raw_figures = raw.get("figures") or []
    figure_labels = list(raw_figures) if isinstance(raw_figures, (list, tuple, set)) else []
    label_to_box = dict(labelled_boxes(boxes))

    def ref(box: FigureBox) -> SourceRef:
        return SourceRef(sourceId=source_id, documentHash=document_hash, page=page, crop=box.crop)

    label_to_asset = _figure_assets(figure_labels, label_to_box, page_png, problem_id, ref)
    tables = _table_blocks(raw.get("tables") or [], label_to_box, ref)
    assets = list(label_to_asset.values())
    layout: dict[str, Literal["right", "below"]] = {
        **{asset.id: _side(label_to_box[label]) for label, asset in label_to_asset.items()},
        **{block.id: _side(box) for block, box in tables}}
    refs = [*(asset.source for asset in assets), *(block.sourceRefs[0] for block, _ in tables)]

    captions, kept_choices = _choices(raw.get("choices") or [], set(figure_labels), label_to_asset)
    if kept_choices:
        text = f"{text}\n{'  '.join(kept_choices)}"
    text = inline_math(text)

    raw_facts = raw.get("figure_facts") or []
    return Problem(
        id=problem_id, number=number_text, text=text, page=page,
        needsFigure=bool(raw.get("needs_figure", False)), figureNote=str(raw.get("figure_note", "") or ""),
        figureFacts=[str(f) for f in raw_facts] if isinstance(raw_facts, (list, tuple)) else [],
        figureFactsConfirmed=False, graphChoice=_graph_choice(raw.get("graph_choice")), confirmed=False,
        figureCaptions=captions, assets=assets, sourceRefs=refs, blocks=[block for block, _ in tables],
        figureLayout=layout,
    )
