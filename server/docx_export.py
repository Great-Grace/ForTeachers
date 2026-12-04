"""Editable Word document (.docx) from the shared export layout, with native Word equations (OMML).

Follows docs/product/TYPESETTING_SPEC.md v3 as far as Word allows (PDF is the reference): one-column header,
two-column body with a column rule, problem heads with a dotted rule, chips as shaded runs, unboxed cautions,
checks with a left accent rule, grey teacher boxes, a right-aligned answer line with a dark 답 icon, and the
quick answer table closing the body in the column flow. Package parts and styles live in docx_parts.py.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from server.docx_parts import (
    ACCENT,
    CONTENT_TYPES,
    DATA_HEADER,
    DATA_RULE,
    GRAY_CHIP,
    HAIR,
    ICON,
    INK,
    PACKAGE_RELS,
    PANEL,
    PIC,
    SETTINGS,
    STATUS_FILL,
    STATUS_TEXT,
    STYLE_OF,
    TEACHER_FILL,
    TINT,
    WP,
    A,
    M,
    R,
    W,
    color,
    core_xml,
    document_rels_xml,
    emu,
    footer_xml,
    mm,
    r,
    section_xml,
    size,
    styles_xml,
    today,
)
from server.docx_parts import L as PITCH
from server.export_document import (
    ANSWERS_PER_ROW,
    CHOICE_MARKS,
    AnswerTable,
    Choices,
    DataTable,
    Edition,
    Figure,
    Item,
    Para,
    Run,
    Section,
    convert_formulas,
    converted,
    plain_formula,
    worksheet_items,
)
from server.export_layout import (
    Callout,
    FigureRow,
    Question,
    choice_columns,
    data_table_widths,
    layout_blocks,
    plain_pieces,
    side_widths,
    split_at_choices,
    split_label,
)
from server.models import Asset, Problem, Worksheet
from server.omml import to_omml
from server.quick_answers import ANSWER_MM, NUMBER_MM, PAD_MM, SLOT_MM, Filler, pack

MEDIUM = "<w:b/>"  # 맑은 고딕 has no Medium; Regular reads like body text, so titles use Bold
EM_SPACE = "\u2003"
CAMBRIA = '<w:rFonts w:ascii="Cambria" w:hAnsi="Cambria" w:cs="Cambria"/>'
TALL = re.compile(r"\\(?:d?frac|int|sum|lim|binom|prod)|\^\{[^}]*\\frac")
P_ORDER = ("pStyle", "keepNext", "keepLines", "pBdr", "shd", "spacing", "ind", "jc", "sectPr")


@dataclass
class P:
    style: str
    runs: str
    props: dict[str, str] = field(default_factory=dict)
    spacing: dict[str, str] = field(default_factory=dict)

    def xml(self) -> str:
        props = {"pStyle": f'<w:pStyle w:val="{self.style}"/>', **self.props}
        if self.spacing:
            props["spacing"] = "<w:spacing " + " ".join(f'w:{k}="{v}"' for k, v in self.spacing.items()) + "/>"
        return f"<w:p><w:pPr>{''.join(props[k] for k in P_ORDER if k in props)}</w:pPr>{self.runs}</w:p>"


def with_math_font(omml: str, half_points: int | None = None) -> str:
    """Equation runs otherwise inherit the Korean body font from docDefaults instead of the math font."""
    props = ('<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math" w:eastAsia="맑은 고딕" '
             f'w:cs="Cambria Math"/>{size(half_points) if half_points else ""}</w:rPr>')
    omml = re.sub(r"<w:rPr>.*?</w:rPr>", "", omml)
    return re.sub(r"<m:r>((?:<m:rPr>.*?</m:rPr>)?)", lambda m: f"<m:r>{m.group(1)}{props}", omml)


def math_xml(run: Run, half_points: int | None = None) -> str:
    omml = converted().get(run.text) or (to_omml(run.math) if run.math is not None else None)
    if omml is None:  # no equation object: keep it an editable equation holding the readable form
        omml = f"<m:oMath><m:r><m:t>{escape(plain_formula(run.text))}</m:t></m:r></m:oMath>"
    return with_math_font(omml, half_points)


def plain_xml(text: str, props: str = "") -> str:
    """Text outside $...$ with the typographic pass of plain_math (minus signs, italic variables, powers): math
    written as plain text is set in Cambria, single letters italic, digits and signs upright."""
    out = []
    for piece in plain_pieces(text):
        if not piece.math:
            out.append(r(piece.text, props) if piece.text else "")
            continue
        lift = '<w:vertAlign w:val="superscript"/>' if piece.sup else ""
        out.append(r(piece.text, f"{CAMBRIA}{'<w:i/>' if piece.italic else ''}{props}{lift}"))
    return "".join(out)


def runs_xml(runs: list[Run], props: str = "", half_points: int | None = None) -> str:
    return "".join(math_xml(run, half_points) if run.formula
                   else plain_xml(run.text, props + ("<w:b/>" if run.bold else "")) for run in runs)


def tall(runs: list[Run]) -> bool:
    return any(run.formula and TALL.search(run.text) for run in runs)


def left_math(body: str) -> str:
    """A paragraph holding only a formula is display math, which Word centres whatever the paragraph says."""
    if body.startswith("<m:oMath>") and body.endswith("</m:oMath>"):
        return f'<m:oMathPara><m:oMathParaPr><m:jc m:val="left"/></m:oMathParaPr>{body}</m:oMathPara>'
    return body


def flowing(style: str, runs: list[Run], props: str = "", half_points: int | None = None) -> P:
    """A paragraph on the 14 pt pitch; a line with a tall inline formula may grow instead of clipping it."""
    para = P(style, runs_xml(runs, props, half_points))
    if tall(runs):
        para.spacing.update(line=str(PITCH), lineRule="atLeast")
    return para


def chip(label: str, gray: bool = False) -> str:
    fill, text = (GRAY_CHIP, INK) if gray else (TINT, ACCENT)
    return r(f" {label} ", f'<w:b/>{color(text)}{size(17)}<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>')


def inline_label(label: str, tint: str = ACCENT) -> str:
    return r(label, f"<w:b/>{color(tint)}") + r(EM_SPACE)


def answer_icon() -> str:
    return r("\u2009답\u2009", f'<w:b/>{color("FFFFFF")}{size(14)}<w:shd w:val="clear" w:color="auto" w:fill="{ICON}"/>')


def callout(paras: list[Para]) -> list[P]:
    """Caution: chip and text, no box. Check: accent rule on the left. Teacher note: grey box with a grey chip."""
    kind = paras[0].kind
    label, rest = split_label(paras[0])
    block = [P("FtChip", chip(label, gray=kind == "teacher")), flowing("FtBody", rest)]
    for para in paras[1:]:  # the wrong example under a caution
        wrong, runs = split_label(para)
        block.append(P("FtBody", inline_label(wrong, INK) + runs_xml(runs)))
    space = str(round((0.5 if kind == "teacher" else 0.25) * PITCH))
    block[0].spacing["before"], block[-1].spacing["after"] = space, space
    for index, para in enumerate(block):
        # A teacher box may continue in the next column (its body is not kept on one page); kept whole, a tall
        # box left its problem for the top of the next column (QA 2026-11-08). The chip keeps with the body's first line.
        if kind != "teacher" or index == 0:
            para.props["keepLines"] = "<w:keepLines/>"
        if index < len(block) - 1:
            para.props["keepNext"] = "<w:keepNext/>"
        if kind == "check":
            para.props["pBdr"] = f'<w:pBdr><w:left w:val="single" w:sz="5" w:space="7" w:color="{ACCENT}"/></w:pBdr>'
            para.props["ind"] = f'<w:ind w:left="{mm(2.5)}"/>'
        elif kind == "teacher":
            edge = '<w:{0} w:val="single" w:sz="4" w:space="{1}" w:color="' + TEACHER_FILL + '"/>'
            sides = "".join(edge.format(side, pad) for side, pad in (("top", 7), ("left", 8), ("bottom", 7),
                                                                     ("right", 8)))
            para.props["pBdr"] = f"<w:pBdr>{sides}</w:pBdr>"
            para.props["shd"] = f'<w:shd w:val="clear" w:color="auto" w:fill="{TEACHER_FILL}"/>'
            para.props["ind"] = f'<w:ind w:left="{mm(3)}" w:right="{mm(3)}"/>'
    return block


HAIR_NONE, CONDITION = "panel", "condition"


def shaded(text: str, fill: str, ink: str) -> str:
    """A small shaded bold run (points chip, preview status)."""
    return r(f" {text} ", f'<w:b/>{color(ink)}{size(14)}<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>')


def panel(para: P, kind: str) -> P:
    """Question panel: every paragraph carries the panel tint; a condition is a white hairline box inside it."""
    def edges(colour: str, sz: int, top_bottom: int, sides: int) -> str:
        edge = '<w:{0} w:val="single" w:sz="' + str(sz) + '" w:space="{1}" w:color="' + colour + '"/>'
        return "<w:pBdr>" + "".join(edge.format(side, pad) for side, pad in (
            ("top", top_bottom), ("left", sides), ("bottom", top_bottom), ("right", sides))) + "</w:pBdr>"

    if kind == CONDITION:
        para.props["pBdr"] = edges(HAIR, 3, 3, 6)
        para.props["shd"] = '<w:shd w:val="clear" w:color="auto" w:fill="FFFFFF"/>'
        para.props["ind"] = f'<w:ind w:left="{mm(5)}" w:right="{mm(5)}"/>'
    else:
        para.props["pBdr"] = edges(PANEL, 4, 3, 6)
        para.props["shd"] = f'<w:shd w:val="clear" w:color="auto" w:fill="{PANEL}"/>'
        para.props["ind"] = f'<w:ind w:left="{mm(2.5)}" w:right="{mm(2.5)}"/>'
    return para


def para_p(para: Para, step: int) -> P:
    match para.style:
        case "title":
            return P("FtTitle", runs_xml([Run(r.text, r.math, False, r.formula) for r in para.runs]))
        case "problem":
            number, *rest = para.runs
            points, *status = rest
            head = r(number.text, f"<w:b/>{color(ACCENT)}{size(26)}")
            if points.text:
                head += r("\u2009") + shaded(points.text, GRAY_CHIP, INK)
            if status:
                head += r("\u2009") + shaded(status[0].text, STATUS_FILL, STATUS_TEXT)
            return P("FtProblem", head)
        case "question":
            return panel(flowing("FtQuestion", para.runs, half_points=19), HAIR_NONE)
        case "question_display":
            out = panel(flowing("FtQuestion", para.runs, half_points=19), HAIR_NONE)
            out.props["jc"] = '<w:jc w:val="center"/>'
            return out
        case "condition":
            return panel(flowing("FtQuestion", para.runs, half_points=19), CONDITION)
        case "step":
            title = [Run(run.text, run.math, False, run.formula) for run in para.runs]
            number = r(f"{step}.", f"<w:b/>{color(ACCENT)}{size(17)}<w:spacing w:val=\"0\"/>")
            return P("FtStep", number + r(" ", '<w:spacing w:val="40"/>') + runs_xml(title, MEDIUM))
        case "display":
            body = "".join(math_xml(run) if run.formula else plain_xml(run.text) for run in para.runs)
            return P("FtDisplay", left_math(body))
        case "answer":  # the first run is the 답 label: drawn as an icon
            return P("FtAnswer", answer_icon() + r(" ") + runs_xml(para.runs[1:]))
    if para.kind == "concept":
        label, rest = split_label(para)
        para_out = flowing("FtBody", rest)
        para_out.runs = inline_label(label) + para_out.runs
        return para_out
    return flowing(STYLE_OF[para.style], para.runs)


def table_xml(table: AnswerTable) -> str:
    """Quick answers in the column: 5 pairs a row, horizontal hairlines only, even rows tinted."""
    number_w, answer_w, slot_w = mm(NUMBER_MM), mm(ANSWER_MM), mm(SLOT_MM)
    rows = pack(table)
    keep = len(table.rows) <= 10  # a short table stays in one piece
    rows_xml = []
    for index, row in enumerate(rows):
        fill = f'<w:shd w:val="clear" w:color="auto" w:fill="{TINT}"/>' if index % 2 else ""
        para_props = "<w:keepNext/>" if keep and index < len(rows) - 1 else ""
        cells = []
        for cell in row:
            if isinstance(cell, Filler):
                cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{cell.slots * slot_w}" w:type="dxa"/><w:gridSpan '
                             f'w:val="{2 * cell.slots}"/>{fill}</w:tcPr><w:p><w:pPr><w:pStyle w:val="FtCell"/>'
                             f'{para_props}</w:pPr></w:p></w:tc>')
                continue
            number = r(cell.number, f"<w:b/>{color(ACCENT)}{size(16)}")
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{number_w}" w:type="dxa"/>{fill}<w:tcMar><w:left w:w="{mm(0.5)}" '
                         'w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tcMar><w:vAlign w:val="center"/></w:tcPr>'
                         f'<w:p><w:pPr><w:pStyle w:val="FtCell"/>{para_props}<w:jc w:val="left"/></w:pPr>{number}'
                         '</w:p></w:tc>')
            span = 2 * cell.slots - 1
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{answer_w + (cell.slots - 1) * slot_w}" w:type="dxa"/>'
                         f'<w:gridSpan w:val="{span}"/>{fill}<w:tcMar><w:left w:w="0" w:type="dxa"/><w:right '
                         f'w:w="{mm(2 * PAD_MM)}" w:type="dxa"/></w:tcMar><w:vAlign w:val="center"/></w:tcPr><w:p><w:pPr>'
                         f'<w:pStyle w:val="FtCell"/>{para_props}</w:pPr>{left_math(runs_xml(cell.runs, size(17), 17))}'
                         '</w:p></w:tc>')
        rows_xml.append(f'<w:tr><w:trPr><w:cantSplit/><w:trHeight w:val="{mm(3.6)}" w:hRule="atLeast"/></w:trPr>'
                        f'{"".join(cells)}</w:tr>')
    line = f'w:val="single" w:sz="3" w:space="0" w:color="{INK}"'
    borders = (f'<w:tblBorders><w:top {line}/><w:left w:val="nil"/><w:bottom {line}/><w:right w:val="nil"/>'
               f'<w:insideH {line}/><w:insideV w:val="nil"/></w:tblBorders>')
    grid = f'<w:gridCol w:w="{number_w}"/><w:gridCol w:w="{answer_w}"/>' * ANSWERS_PER_ROW
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{ANSWERS_PER_ROW * slot_w}" w:type="dxa"/><w:tblInd w:w="0" '
            f'w:type="dxa"/>{borders}<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="{mm(0.6)}" '
            f'w:type="dxa"/><w:left w:w="{mm(PAD_MM)}" w:type="dxa"/><w:bottom w:w="{mm(0.6)}" w:type="dxa"/>'
            f'<w:right w:w="{mm(PAD_MM)}" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>{grid}</w:tblGrid>'
            f'{"".join(rows_xml)}</w:tbl>')


def choices_xml(choices: Choices) -> str:
    """One shaded cell per option: all in a row when each is short, else two columns, else one."""
    options = choices.options
    columns = choice_columns(options)
    total, cell_w = mm(86.5), mm(86.5) // columns
    rows_xml = []
    for start in range(0, len(options), columns):
        cells = []
        for column in range(columns):
            index = start + column
            if index < len(options):
                body = r(f"{CHOICE_MARKS[index]} ", f"{'<w:rFonts w:ascii="Cambria" w:hAnsi="Cambria" w:eastAsia="바탕" w:cs="Batang"/>'}{size(19)}") + runs_xml(options[index], "", 19)
                fill = f'<w:shd w:val="clear" w:color="auto" w:fill="{PANEL}"/>'
            else:
                body, fill = "", ""
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{cell_w}" w:type="dxa"/>{fill}</w:tcPr><w:p><w:pPr>'
                         f'<w:pStyle w:val="FtQuestion"/><w:spacing w:before="20" w:after="20" w:line="{PITCH}" '
                         f'w:lineRule="atLeast"/><w:jc w:val="left"/></w:pPr>{body}</w:p></w:tc>')
        rows_xml.append(f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{"".join(cells)}</w:tr>')
    grid = f'<w:gridCol w:w="{cell_w}"/>' * columns
    none = "".join(f'<w:{side} w:val="nil"/>' for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{total}" w:type="dxa"/><w:tblInd w:w="0" w:type="dxa"/>'
            f'<w:tblBorders>{none}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="0" '
            f'w:type="dxa"/><w:left w:w="{mm(2.5)}" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right '
            f'w:w="{mm(1)}" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>'
            f'{grid}</w:tblGrid>{"".join(rows_xml)}</w:tbl>')


def brand_p() -> P:
    """The top line of the first page: only the date, on the right (no program name on a teacher's handout)."""
    date = r(today(), f'{color("6E6E6E")}{size(15)}')
    return P("FtBrand", "<w:r><w:tab/></w:r>" + date)


def figure_drawing_xml(r_id: str, fig_id: int, width_mm: float, height_mm: float) -> str:
    cx = emu(width_mm)
    cy = emu(height_mm)
    return (
        f'<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        f'<wp:docPr id="{fig_id}" name="Figure {fig_id}"/>'
        f'<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic><pic:nvPicPr>'
        f'<pic:cNvPr id="{fig_id}" name="Figure {fig_id}"/>'
        f'<pic:cNvPicPr/>'
        f'</pic:nvPicPr>'
        f'<pic:blipFill>'
        f'<a:blip r:embed="{r_id}"/>'
        f'<a:stretch><a:fillRect/></a:stretch>'
        f'</pic:blipFill>'
        f'<pic:spPr>'
        f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        f'</pic:spPr>'
        f'</pic:pic></a:graphicData></a:graphic>'
        f'</wp:inline></w:drawing>'
    )


def figure_paragraphs(fig: Figure, figure_map: dict[int, tuple[str, int]]) -> tuple[str, str]:
    """The paragraph holding a figure's drawing and the one holding its caption (empty without a caption)."""
    r_id, fig_id = figure_map.get(id(fig), ("rId5", 1))
    drawing = figure_drawing_xml(r_id, fig_id, fig.width_mm, fig.height_mm)

    drawing_spacing = f'w:before="{round(0.3 * PITCH)}" w:after="{0 if fig.caption else round(0.6 * PITCH)}"'
    drawing_p = (
        f'<w:p><w:pPr><w:keepNext/><w:keepLines/><w:spacing {drawing_spacing} '
        f'w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr>'
        f'<w:r>{drawing}</w:r></w:p>'
    )

    caption_p = ""
    if fig.caption:
        caption_p = (
            f'<w:p><w:pPr><w:keepLines/><w:spacing w:before="40" w:after="{round(0.6 * PITCH)}" '
            f'w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr>'
            f'<w:r><w:rPr><w:color w:val="6E6E6E"/><w:sz w:val="16"/><w:szCs w:val="16"/></w:rPr>'
            f'<w:t>{escape(fig.caption)}</w:t></w:r></w:p>'
        )
    return drawing_p, caption_p


def data_table_xml(table: DataTable, widths_mm: list[float] | None = None, centred: bool = True) -> str:
    """A data table as a real table: first row is the header (light shade), 0.5 pt rules, centred 8.5 pt cells."""
    widths = [mm(w) for w in (widths_mm or data_table_widths(table))]
    line = f'w:val="single" w:sz="4" w:space="0" w:color="{DATA_RULE}"'
    rows_xml = []
    for index, row in enumerate(table.rows):
        fill = f'<w:shd w:val="clear" w:color="auto" w:fill="{DATA_HEADER}"/>' if index == 0 else ""
        cells = []
        for c, width in enumerate(widths):
            runs = row[c] if c < len(row) else []
            para = P("FtCell", runs_xml(runs, "", 17), {"jc": '<w:jc w:val="center"/>'})
            cells.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{fill}<w:vAlign w:val="center"/>'
                         f'</w:tcPr>{para.xml()}</w:tc>')
        rows_xml.append(f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{"".join(cells)}</w:tr>')
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    place = '<w:jc w:val="center"/>' if centred else ""
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>{place}<w:tblBorders><w:top {line}/>'
            f'<w:left {line}/><w:bottom {line}/><w:right {line}/><w:insideH {line}/><w:insideV {line}/>'
            f'</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="{mm(1.1)}" w:type="dxa"/>'
            f'<w:left w:w="{mm(2)}" w:type="dxa"/><w:bottom w:w="{mm(1.1)}" w:type="dxa"/><w:right '
            f'w:w="{mm(2)}" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>{grid}</w:tblGrid>'
            f'{"".join(rows_xml)}</w:tbl>')


def beside_xml(left: list[P], side: list[Figure | DataTable], figure_map: dict[int, tuple[str, int]]) -> str:
    """The question text on the left, what the page set beside it stacked on the right: a borderless 1x2 table."""
    total_mm, gutter_mm = 86.5, 3.5
    sizes = side_widths(side)
    right_mm = max(sum(widths) for widths in sizes)
    left_w, right_w = mm(total_mm - right_mm - gutter_mm), mm(right_mm + gutter_mm)
    stacked = []
    for item, widths in zip(side, sizes, strict=True):
        if isinstance(item, DataTable):  # a cell must end in a paragraph, so a table gets a thin one after it
            stacked.append(data_table_xml(item, widths, centred=False) + '<w:p><w:pPr><w:pStyle w:val="FtCell"/>'
                           '<w:spacing w:before="0" w:after="60" w:line="120" w:lineRule="exact"/></w:pPr></w:p>')
        else:
            stacked.extend(figure_paragraphs(item, figure_map))
    shade = f'<w:shd w:val="clear" w:color="auto" w:fill="{PANEL}"/>'
    none = "".join(f'<w:{edge} w:val="nil"/>' for edge in ("top", "left", "bottom", "right", "insideH", "insideV"))
    right = (f'<w:tc><w:tcPr><w:tcW w:w="{right_w}" w:type="dxa"/>{shade}<w:tcMar><w:left w:w="{mm(gutter_mm)}" '
             f'w:type="dxa"/></w:tcMar></w:tcPr>{"".join(stacked)}</w:tc>')
    left_cell = (f'<w:tc><w:tcPr><w:tcW w:w="{left_w}" w:type="dxa"/>{shade}</w:tcPr>'
                 f'{"".join(p.xml() for p in left)}</w:tc>')
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{mm(total_mm)}" w:type="dxa"/><w:tblInd w:w="0" w:type="dxa"/>'
            f'<w:tblBorders>{none}</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="0" '
            f'w:type="dxa"/><w:left w:w="0" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" '
            f'w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid><w:gridCol w:w="{left_w}"/>'
            f'<w:gridCol w:w="{right_w}"/></w:tblGrid><w:tr><w:trPr><w:cantSplit/></w:trPr>{left_cell}{right}'
            f'</w:tr></w:tbl>')


FIGURE_TABLE_COLS = 3


def figure_table_xml(figures: list[Figure], figure_map: dict[int, tuple[str, int]]) -> str:
    col_width = mm(86.5)
    num_cols = min(FIGURE_TABLE_COLS, len(figures))
    base_w = col_width // num_cols
    rem = col_width % num_cols
    col_widths = [base_w + (1 if i < rem else 0) for i in range(num_cols)]
    grid_xml = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths)

    rows = [figures[i:i + FIGURE_TABLE_COLS] for i in range(0, len(figures), FIGURE_TABLE_COLS)]
    rows_xml = []
    for row_figs in rows:
        cells_xml = []
        for c, fig in enumerate(row_figs):
            span_attr = ""
            if len(row_figs) == 1 and num_cols > 1:
                cell_w = col_width
                span_attr = f'<w:gridSpan w:val="{num_cols}"/>'
            else:
                cell_w = col_widths[c]

            drawing_p, caption_p = figure_paragraphs(fig, figure_map)

            cells_xml.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{cell_w}" w:type="dxa"/>{span_attr}'
                f'<w:vAlign w:val="top"/></w:tcPr>'
                f'{drawing_p}{caption_p}</w:tc>'
            )

        rows_xml.append(f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{"".join(cells_xml)}</w:tr>')

    borders = (
        '<w:tblBorders><w:top w:val="nil"/><w:left w:val="nil"/><w:bottom w:val="nil"/>'
        '<w:right w:val="nil"/><w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders>'
    )
    return (
        f'<w:tbl><w:tblPr><w:tblW w:w="{col_width}" w:type="dxa"/><w:tblInd w:w="0" w:type="dxa"/>'
        f'{borders}<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
        f'<w:left w:w="0" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/>'
        f'</w:tblCellMar></w:tblPr><w:tblGrid>{grid_xml}</w:tblGrid>{"".join(rows_xml)}</w:tbl>'
    )


class Body:
    """The body of word/document.xml, written block by block: the header section (one column), then the
    two-column body that also holds the quick answers."""

    def __init__(self, figure_map: dict[int, tuple[str, int]]) -> None:
        self.out: list[P | str] = []
        self.step, self.columns = 0, 1
        self.figure_map = figure_map
        self.write = {Question: self.question, FigureRow: self.figures, Callout: self.callout, Section: self.section,
                      AnswerTable: self.answers, DataTable: self.data_table, Para: self.para}

    def keep_with_next(self) -> None:
        """The paragraph written last stays on the page of what follows it (a table or drawing cannot say so)."""
        if self.out and isinstance(self.out[-1], P):
            self.out[-1].props["keepNext"] = "<w:keepNext/>"

    def question(self, block: Question) -> None:
        """One problem's question: with side items, the text beside them in a table and the choices below it."""
        text, rest = split_at_choices(block.parts) if block.side else ([], block.parts)
        if text:
            left = [para_p(part, self.step) for part in text if isinstance(part, Para)]
            self.out.append(beside_xml(left, block.side, self.figure_map))
        self.out.extend(choices_xml(part) if isinstance(part, Choices) else para_p(part, self.step) for part in rest)

    def figures(self, block: FigureRow) -> None:
        self.keep_with_next()
        self.out.append(figure_table_xml(block.figures, self.figure_map))

    def callout(self, block: Callout) -> None:
        self.out.extend(callout(block.paras))

    def section(self, block: Section) -> None:
        if block.columns == 2 and self.columns == 1:  # close the header section on its last paragraph
            last = next(p for p in reversed(self.out) if isinstance(p, P)) if self.out else None
            if last is not None:
                last.props["sectPr"] = section_xml(1)
            self.columns = 2

    def answers(self, block: AnswerTable) -> None:
        self.out.append(table_xml(block))

    def data_table(self, block: DataTable) -> None:
        self.out.append(data_table_xml(block))

    def para(self, entry: Para) -> None:
        self.step = 0 if entry.style == "problem" else self.step + (entry.style == "step")
        if entry.style == "answer":
            self.keep_with_next()  # the answer line never opens a column alone
        if entry.style == "title":
            self.out.append(brand_p())
        para = para_p(entry, self.step)
        if entry.style == "problem" and not any(isinstance(p, P) and p.style == "FtProblem" for p in self.out):
            para.spacing["before"] = "0"  # the header already leaves 1 L under its rule
        self.out.append(para)

    def xml(self) -> str:
        return "".join(part.xml() if isinstance(part, P) else part for part in self.out)


def document_xml(items: list[Item], figure_map: dict[int, tuple[str, int]] | None = None) -> str:
    """Header section (one column), then the two-column body that also holds the quick answers."""
    body = Body(figure_map or {})
    for block in layout_blocks(items):
        body.write[type(block)](block)
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}" xmlns:m="{M}" '
            f'xmlns:r="{R}" xmlns:wp="{WP}" xmlns:a="{A}" xmlns:pic="{PIC}"><w:body>{body.xml()}<w:p><w:pPr><w:pStyle w:val="FtCell"/></w:pPr></w:p>'
            f'{section_xml(body.columns)}</w:body></w:document>')


def build_docx(
    worksheet: Worksheet,
    edition: Edition,
    figures: Callable[[Problem, Asset], bytes | None] | None = None,
) -> bytes:
    from server.pandoc_math import batch_omml

    items = worksheet_items(worksheet, edition, figures=figures)
    convert_formulas(items, batch_omml)

    doc_figures = [it for it in items if isinstance(it, Figure)]
    figure_map: dict[int, tuple[str, int]] = {}
    for idx, fig in enumerate(doc_figures, 1):
        figure_map[id(fig)] = (f"rId{4 + idx}", idx)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", CONTENT_TYPES)
        package.writestr("_rels/.rels", PACKAGE_RELS)
        package.writestr("word/_rels/document.xml.rels", document_rels_xml(len(doc_figures)))
        package.writestr("word/document.xml", document_xml(items, figure_map))
        package.writestr("word/styles.xml", styles_xml())
        package.writestr("word/settings.xml", SETTINGS)
        package.writestr("word/footer1.xml", footer_xml(worksheet.title, odd=True))
        package.writestr("word/footer2.xml", footer_xml(worksheet.title, odd=False))
        package.writestr("docProps/core.xml", core_xml(worksheet.title))
        for idx, fig in enumerate(doc_figures, 1):
            package.writestr(f"word/media/fig{idx}.png", fig.png)
    return buffer.getvalue()
