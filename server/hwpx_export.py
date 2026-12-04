"""Editable Hancom HWPX from the shared export layout, with native Hancom equations (python-hwpx).

Follows docs/product/TYPESETTING_SPEC.md v3 like the Word export: one-column header with a rule, two-column body
with a tinted column line, problem heads over a dotted rule, chips as shaded runs, unboxed cautions, checks with a
left accent border, grey one-cell teacher tables, a right-aligned answer line with a dark 답 run, and the quick
answer table (hairlines, zebra rows) closing the body. Fonts are 함초롬돋움 (gothic) and 함초롬바탕 (problem text).
"""

from __future__ import annotations

import itertools
from collections.abc import Callable

from server.export_document import (
    CHOICE_MARKS,
    MATH_SPAN,
    AnswerTable,
    Choices,
    DataTable,
    Edition,
    Figure,
    Item,
    Para,
    Run,
    Section,
    plain_formula,
    unboxed,
    worksheet_items,
)
from server.export_layout import (
    Callout,
    FigureRow,
    Question,
    choice_columns,
    colours,
    data_table_widths,
    layout_blocks,
    plain_pieces,
    side_widths,
    split_at_choices,
    today,
)
from server.models import Asset, Problem, Worksheet
from server.quick_answers import ANSWER_MM, COLUMN_MM, NUMBER_MM, Filler, pack

MM = 283.465  # HWPUNIT per millimetre (7200 per inch)
# 한글 writes colours as #RRGGBB (server.export_layout.PALETTE).
ACCENT, TINT, RULE_TINT, INK, GRAY_CHIP, TEACHER_FILL, ICON, DOTTED = colours(
    "ACCENT", "TINT", "RULE_TINT", "INK", "GRAY_CHIP", "TEACHER_FILL", "ICON", "DOTTED", prefix="#")
PANEL, HAIR, BRAND, STATUS_FILL, STATUS_TEXT, DATA_RULE, DATA_HEADER = colours(
    "PANEL", "HAIR", "BRAND", "STATUS_FILL", "STATUS_TEXT", "DATA_RULE", "DATA_HEADER", prefix="#")
SERIF, GOTHIC = "함초롬바탕", "함초롬돋움"
BODY_PT = 9
L = 14  # line pitch in pt
PITCH = {9: 155, 9.5: 147}  # Hancom line spacing percent that lands on the 14 pt pitch
EM_SPACE = " "
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
PREVIEW_CHARS = 1024  # 한글 keeps about this much of the opening text in Preview/PrvText.txt


def hwp(mm: float) -> int:
    return round(mm * MM)


def eqedit(latex: str) -> str | None:
    """The 한글 equation script of a formula, None when the converter cannot read it. The editor has no framed box,
    so a \\boxed blank ((가)) is set as its content."""
    from hwpx.equation import latex_to_eqedit
    try:
        return latex_to_eqedit(unboxed(latex).replace("\\ ", " ").replace("\\,", " ").strip())
    except Exception:  # noqa: BLE001 - the converter raises its own and parser errors; any failure means text fallback
        return None


class HwpxWriter:
    def __init__(self, title: str) -> None:
        from hwpx import HwpxDocument
        self.doc = HwpxDocument.new()
        self.doc.page.set_size(width=hwp(210), height=hwp(297))
        self.doc.page.set_margins(left=hwp(14), right=hwp(14), top=hwp(18), bottom=hwp(20), header=hwp(8),
                                  footer=hwp(8))
        self.footer(title)
        self.first = True
        self.columns = 1
        self.step = 0

    def footer(self, title: str) -> None:
        """Page number (9 pt) on the outer side, the title (6.5 pt grey) 3 mm inward from it."""
        name = {"type": "run", "text": title, "font": GOTHIC, "size": 6.5, "color": "#808080"}
        gap = {"type": "run", "text": "   ", "font": GOTHIC, "size": 6.5}
        for page_type, align, position in (("ODD", "RIGHT", "BOTTOM_RIGHT"), ("EVEN", "LEFT", "BOTTOM_LEFT")):
            number = {"type": "page_number", "page_number": "page", "position": position}
            children = [name, gap, number] if page_type == "ODD" else [number, gap, name]
            footer = self.doc.page.set_footer(content=[{"align": align, "children": children}], page_type=page_type)
            # python-hwpx follows the page field (hp:autoNum) with a positioned page control (hp:pageNum). The
            # Hancom-made samples never put one in a header or footer, and LibreOffice crashes opening a footer that
            # holds one, so a teacher could not upload this file again. The field alone numbers the page.
            for control in list(footer.element.iter(f"{HP}pageNum")):
                run = control.getparent().getparent()
                run.getparent().remove(run)

    # -- paragraphs and runs --------------------------------------------------

    def paragraph(self, container=None):
        """A new paragraph in the body or in a table cell; the template's empty first paragraph is reused."""
        if container is not None:
            existing = container.paragraphs
            if existing and not existing[-1].text and not existing[-1].runs[1:]:
                return existing[-1]
            return container.add_paragraph("")
        if self.first:
            self.first = False
            return self.doc.paragraphs[0]
        return self.doc.add_paragraph("")

    def format(self, paragraph, size: float = BODY_PT, **options) -> None:
        options.setdefault("line_spacing_percent", PITCH.get(size, 150))
        options.setdefault("spacing_before_pt", 0)
        options.setdefault("spacing_after_pt", 0)
        self.doc.styles.apply_paragraph_format(paragraphs=[paragraph], **options)

    def text(self, paragraph, text: str, *, size: float = BODY_PT, font: str = GOTHIC, script: str | None = None,
             **style) -> None:
        if text:
            style_id = self.doc.styles.ensure_run(font=font, size=size, script=script, **style)
            paragraph.add_run(text, char_pr_id_ref=style_id)

    def plain(self, paragraph, text: str, size: float, font: str, **style) -> None:
        """Text outside $...$ with the plain_math pass: minus signs, italic single letters, powers and roots."""
        for piece in plain_pieces(text):
            if piece.math:
                self.text(paragraph, piece.text, size=size, font=SERIF, italic=piece.italic,
                          script="sup" if piece.sup else None, **style)
            else:
                self.text(paragraph, piece.text, size=size, font=font, **style)

    def runs(self, paragraph, runs: list[Run], size: float = BODY_PT, font: str = GOTHIC, **style) -> None:
        for run in runs:
            if run.formula:
                script = eqedit(run.text)
                if script is not None:
                    paragraph.add_equation(script, base_unit=round(size * 100))
                else:
                    self.text(paragraph, plain_formula(run.text), size=size, font=SERIF, italic=True)
                continue
            self.plain(paragraph, run.text, size, font, **({"bold": True} if run.bold else {}), **style)

    def chip(self, paragraph, label: str, gray: bool = False) -> None:
        fill, color = (GRAY_CHIP, INK) if gray else (TINT, ACCENT)
        self.text(paragraph, f" {label} ", size=8.5, bold=True, color=color, highlight=fill)

    def inline_label(self, paragraph, label: str, color: str = ACCENT) -> None:
        self.text(paragraph, label, bold=True, color=color)
        self.text(paragraph, EM_SPACE)

    # -- layout items ---------------------------------------------------------

    def para(self, para: Para, container=None) -> None:
        p = self.paragraph(container)
        match para.style:
            case "title":
                self.text(p, "\t")
                self.text(p, today(), size=7.5, color="#6E6E6E")
                self.format(p, 11, line_spacing_percent=130, spacing_after_pt=4, keep_with_next=True,
                            tab_stops=[{"pos_mm": 182, "type": "RIGHT"}])
                p = self.paragraph()
                self.text(p, "".join(r.text for r in para.runs), size=14, bold=True)
                self.format(p, 14, line_spacing_percent=130, spacing_after_pt=3, keep_with_next=True)
            case "meta":
                self.text(p, "".join(r.text for r in para.runs), size=7.5, color="#6E6E6E")
                self.format(p, 7.5, line_spacing_percent=130, spacing_after_pt=L,
                            border={"sides": ("bottom",), "color": INK, "width": "0.15 mm", "offset_mm": (0, 0, 0, 4)})
            case "problem":
                number, points, *status = para.runs
                self.step = 0
                self.text(p, number.text, size=13, bold=True, color=ACCENT)
                if points.text:
                    self.text(p, " ", size=9.5)
                    self.text(p, f" {points.text} ", size=7, bold=True, color=INK, highlight=GRAY_CHIP)
                if status:
                    self.text(p, " ", size=9.5)
                    self.text(p, f" {status[0].text} ", size=7, bold=True, color=STATUS_TEXT, highlight=STATUS_FILL)
                self.format(p, 9.5, line_spacing_percent=130, spacing_before_pt=2.2 * L, keep_with_next=True,
                            keep_lines=True, border={"sides": ("bottom",), "color": DOTTED, "width": "0.12 mm",
                                                     "type": "DOT", "offset_mm": (0, 0, 0, 1.2)})
            case "question" | "question_display":
                self.runs(p, para.runs, 9.5, SERIF)
                self.format(p, 9.5, alignment="CENTER" if para.style == "question_display" else "JUSTIFY",
                            spacing_before_pt=0.2 * L, spacing_after_pt=0.2 * L, keep_with_next=True)
            case "condition":  # consecutive conditions share the paragraph shape, so Hancom joins them in one box
                self.runs(p, para.runs, 9.5, SERIF)
                self.format(p, 9.5, alignment="JUSTIFY", indent_left_mm=2.5, indent_right_mm=2.5,
                            keep_with_next=True, spacing_before_pt=0.2 * L, spacing_after_pt=0.2 * L,
                            border={"sides": ("left", "right", "top", "bottom"), "color": HAIR, "width": "0.15 mm",
                                    "offset_mm": (1.5, 1.5, 1, 1), "connect": True})
            case "step":
                self.step += 1
                self.text(p, f"{self.step}.", size=8.5, bold=True, color=ACCENT)
                self.text(p, " ")
                self.runs(p, [Run(r.text, r.math, False, r.formula) for r in para.runs], bold=True)
                self.format(p, alignment="LEFT", spacing_before_pt=0.3 * L, keep_with_next=True)
            case "display":
                self.runs(p, para.runs)
                self.format(p, alignment="LEFT", line_spacing_percent=130, spacing_before_pt=0.3 * L,
                            spacing_after_pt=0.3 * L)
            case "answer":  # the first run is the 답 label: a dark shaded run with white text
                self.text(p, " 답 ", size=7, bold=True, color="#FFFFFF", highlight=ICON)
                self.text(p, " ")
                self.runs(p, para.runs[1:])
                self.format(p, alignment="RIGHT", keep_lines=True)
            case "table_title":
                self.text(p, "".join(r.text for r in para.runs), size=10, bold=True)
                self.format(p, 10, line_spacing_percent=130, spacing_before_pt=2.2 * L, spacing_after_pt=0.4 * L,
                            keep_with_next=True)
            case _:
                if para.kind == "concept":
                    label, *rest = para.runs
                    self.inline_label(p, label.text.strip())
                    self.runs(p, rest)
                else:
                    self.runs(p, para.runs)
                self.format(p, alignment="JUSTIFY")

    def panel(self, parts: list[Para | Choices], side: list[Figure | DataTable] | None = None) -> None:
        """The question of one problem as one table cell in the panel tint: its paragraphs, consecutive condition
        lines in a white hairline box, and the choice grid. What the page set beside the text goes to its right in
        a borderless 1x2 table, above the choices."""
        holder = self.paragraph()
        table = holder.add_table(1, 1, width=hwp(COLUMN_MM))
        fill = self.doc.styles.ensure_border_fill(border_color=PANEL, fill_color=PANEL)
        table.set_cell_border_fill(0, 0, fill)
        cell = table.cell(0, 0)
        cell.set_margins(left=hwp(2.5), right=hwp(2.5), top=hwp(2), bottom=hwp(2))
        self.format(holder, spacing_before_pt=0.14 * L, spacing_after_pt=0.6 * L, keep_with_next=True)
        inner = COLUMN_MM - 5
        if not side:
            self.fill_panel(cell, parts, inner)
            return
        text, rest = split_at_choices(parts)
        self.beside(cell, text, side, inner)
        self.fill_panel(cell, rest, inner)

    def fill_panel(self, cell, parts: list[Para | Choices], inner: float) -> None:
        for kind, group in itertools.groupby(parts, key=lambda part: "choices" if isinstance(part, Choices)
                                             else "condition" if part.style == "condition" else "para"):
            if kind == "condition":
                box_holder = self.paragraph(cell)
                box = box_holder.add_table(1, 1, width=hwp(inner))
                box.set_cell_border_fill(0, 0, self.doc.styles.ensure_border_fill(
                    border_color=HAIR, border_width="0.15 mm", fill_color="#FFFFFF"))
                box_cell = box.cell(0, 0)
                box_cell.set_margins(left=hwp(2), right=hwp(2), top=hwp(1.2), bottom=hwp(1.2))
                self.format(box_holder, spacing_before_pt=0.2 * L, spacing_after_pt=0.2 * L)
                for para in group:
                    p = self.paragraph(box_cell) if box_cell.paragraphs[-1].text else box_cell.paragraphs[-1]
                    self.runs(p, para.runs, 9.5, SERIF)
                    self.format(p, 9.5, alignment="JUSTIFY")
            elif kind == "choices":
                for choices in group:
                    self.choices(choices, cell, inner)
            else:
                for para in group:
                    self.para(para, cell)

    def beside(self, cell, text: list[Para | Choices], side: list[Figure | DataTable], inner: float) -> None:
        """A borderless 1x2 table in the panel: the question text on the left, the side items stacked on the right."""
        gutter = 3.5
        sizes = side_widths(side)
        right = max(sum(widths) for widths in sizes) + gutter
        left = inner - right
        holder = self.paragraph(cell)
        none = self.doc.styles.ensure_border_fill(border_color="#FFFFFF", active_borders=())
        grid = holder.add_table(1, 2, width=hwp(inner), border_fill_id_ref=none)
        grid.set_column_widths([hwp(left), hwp(right)])
        self.format(holder, spacing_before_pt=0, spacing_after_pt=0)
        for column in (0, 1):
            grid.set_cell_border_fill(0, column, none)
        left_cell, right_cell = grid.cell(0, 0), grid.cell(0, 1)
        left_cell.set_margins(left=0, right=0, top=0, bottom=0)
        right_cell.set_margins(left=hwp(gutter), right=0, top=0, bottom=0)
        self.fill_panel(left_cell, text, left)
        for item, widths in zip(side, sizes, strict=True):
            if isinstance(item, DataTable):
                self.data_table(item, right_cell, widths)
            else:
                p = self.paragraph(right_cell)
                image = self.doc.media.add_image(item.png, "png")
                p.add_picture(str(image), width=hwp(item.width_mm), height=hwp(item.height_mm), align="CENTER")
                self.format(p, alignment="CENTER", spacing_before_pt=0.3 * L,
                            spacing_after_pt=0 if item.caption else 0.3 * L)
                if item.caption:
                    caption = self.paragraph(right_cell)
                    self.text(caption, item.caption, size=8, color="#6E6E6E")
                    self.format(caption, 8, alignment="CENTER", spacing_after_pt=0.3 * L)

    def data_table(self, table: DataTable, container=None, widths_mm: list[float] | None = None) -> None:
        """A data table as a real table: the first row is the header (light fill), hairline rules, centred cells."""
        widths = widths_mm or data_table_widths(table)
        holder = self.paragraph(container)
        rule = self.doc.styles.ensure_border_fill(border_color=DATA_RULE, border_width="0.12 mm")
        head = self.doc.styles.ensure_border_fill(border_color=DATA_RULE, border_width="0.12 mm",
                                                  fill_color=DATA_HEADER)
        grid = holder.add_table(len(table.rows), len(widths), width=hwp(sum(widths)), border_fill_id_ref=rule)
        grid.set_column_widths([hwp(w) for w in widths])
        self.format(holder, alignment="CENTER" if container is None else "LEFT", spacing_before_pt=0.3 * L,
                    spacing_after_pt=0.3 * L, keep_lines=True)
        for r, row in enumerate(table.rows):
            for c in range(len(widths)):
                grid.set_cell_border_fill(r, c, head if r == 0 else rule)
                cell = grid.cell(r, c)
                cell.set_margins(left=hwp(2), right=hwp(2), top=hwp(1.1), bottom=hwp(1.1))
                p = self.paragraph(cell)
                self.runs(p, row[c] if c < len(row) else [], 8.5)
                self.format(p, 8.5, alignment="CENTER", line_spacing_percent=130)

    def choices(self, choices: Choices, container=None, width_mm: float = COLUMN_MM) -> None:
        """One shaded borderless cell per option: one row when all are short, else two columns, else one."""
        options = choices.options
        columns = choice_columns(options)
        rows = -(-len(options) // columns)
        holder = self.paragraph(container)
        none = self.doc.styles.ensure_border_fill(border_color="#FFFFFF", active_borders=())
        # Inside the panel the options sit on white, outside it on the panel tint.
        tone = "#FFFFFF" if container is not None else PANEL
        shaded = self.doc.styles.ensure_border_fill(border_color=tone, fill_color=tone, active_borders=())
        grid = holder.add_table(rows, columns, width=hwp(width_mm), border_fill_id_ref=none)
        grid.set_column_widths([hwp(width_mm) // columns] * columns)
        self.format(holder, spacing_before_pt=0.3 * L if container is not None else 0,
                    spacing_after_pt=0 if container is not None else 0.6 * L)
        for index in range(rows * columns):
            row, column = divmod(index, columns)
            if index >= len(options):
                continue
            grid.set_cell_border_fill(row, column, shaded)
            cell = grid.cell(row, column)
            cell.set_margins(left=hwp(2.5), right=hwp(1), top=hwp(0.6), bottom=hwp(0.6))
            p = self.paragraph(cell)
            self.text(p, f"{CHOICE_MARKS[index]} ", size=9.5, font=SERIF)
            self.runs(p, options[index], 9.5, SERIF)
            self.format(p, 9.5, alignment="LEFT")

    def callout(self, paras: list[Para]) -> None:
        """Caution: chip and text, no box. Check: left accent border. Teacher note: grey one-cell table."""
        kind = paras[0].kind
        label, *rest = paras[0].runs
        space = (0.5 if kind == "teacher" else 0.25) * L
        if kind == "teacher":
            holder = self.paragraph()
            table = holder.add_table(1, 1, width=hwp(COLUMN_MM))
            fill = self.doc.styles.ensure_border_fill(border_color=TEACHER_FILL, fill_color=TEACHER_FILL)
            table.set_cell_border_fill(0, 0, fill)
            cell = table.cell(0, 0)
            cell.set_margins(left=hwp(3), right=hwp(3), top=hwp(2.5), bottom=hwp(2.5))
            # The table splits by cell (pageBreak="CELL") and nothing in it is kept on one page, so a tall box
            # continues in the next column instead of leaving its problem for the top of it (QA 2026-11-08).
            self.format(holder, spacing_before_pt=space, spacing_after_pt=space, keep_lines=False)
            container = cell
        else:
            container = None
        block = [self.paragraph(container)]
        self.chip(block[0], label.text.strip(), gray=kind == "teacher")
        block.append(self.paragraph(container))
        self.runs(block[1], rest)
        for para in paras[1:]:  # the wrong example under a caution
            wrong, *runs = para.runs
            block.append(self.paragraph(container))
            self.inline_label(block[-1], wrong.text.strip(), INK)
            self.runs(block[-1], runs)
        for index, p in enumerate(block):
            options = {"alignment": "JUSTIFY", "keep_lines": kind != "teacher" or index == 0,
                       "keep_with_next": index < len(block) - 1}
            if kind != "teacher":
                options["spacing_before_pt"] = space if index == 0 else 0
                options["spacing_after_pt"] = space if index == len(block) - 1 else 0
            if kind == "check":
                options["indent_left_mm"] = 2.5
                options["border"] = {"sides": ("left",), "color": ACCENT, "width": "0.2 mm",
                                     "offset_mm": (2.5, 0, 0, 0), "connect": True}
            self.format(p, **options)

    def section(self, section: Section) -> None:
        if section.columns == 2 and self.columns == 1:
            holder = self.paragraph()
            self.doc.page.set_columns(2, same_gap=hwp(9), separator_type="SOLID", separator_width="0.12 mm",
                                 separator_color=RULE_TINT, paragraph=holder)
            self.columns = 2
        # later sections are ignored: the quick answers close the two-column body

    def table(self, table: AnswerTable) -> None:
        """Quick answers in the column: 5 pairs a row, horizontal hairlines only, even rows tinted.

        The grid has only the column boundaries some row starts a cell at: python-hwpx (like Hancom) drops grid
        columns no cell starts at when cells merge, so a 10-column grid would shift under long answers.
        """
        rows = [cell_spans(row) for row in pack(table)]
        starts = sorted({start for row in rows for start, _, _ in row} | {10})
        units = [hwp(NUMBER_MM if unit % 2 == 0 else ANSWER_MM) for unit in range(10)]
        holder = self.paragraph()
        none = self.doc.styles.ensure_border_fill(border_color="#FFFFFF", active_borders=())
        grid = holder.add_table(len(rows), len(starts) - 1, width=hwp(COLUMN_MM), border_fill_id_ref=none)
        grid.set_column_widths([sum(units[a:b]) for a, b in itertools.pairwise(starts)])
        for r, row in enumerate(rows):
            fill = self.doc.styles.ensure_border_fill(border_color=INK, border_width="0.12 mm",
                                               active_borders=("top", "bottom"), fill_color=TINT if r % 2 else None)
            for column in range(len(starts) - 1):
                grid.set_cell_border_fill(r, column, fill)
            for start, end, _ in reversed(row):
                first, last = starts.index(start), starts.index(end) - 1
                if last > first:
                    grid.merge_cells(r, first, r, last)
            for start, _, content in row:
                if content is None:
                    continue
                p = self.paragraph(grid.cell(r, starts.index(start)))
                if isinstance(content, str):
                    self.text(p, content, size=8, bold=True, color=ACCENT)
                    self.format(p, 8, line_spacing_percent=130)
                else:
                    self.runs(p, content, 8.5)
                    self.format(p, 8.5, alignment="LEFT", line_spacing_percent=130)

    def figure(self, figure: Figure) -> None:
        pic = self.doc.add_picture(
            figure.png,
            "png",
            width_mm=figure.width_mm,
            height_mm=figure.height_mm,
            align="CENTER",
        )
        self.format(
            pic.paragraph,
            alignment="CENTER",
            spacing_before_pt=0.3 * L,
            spacing_after_pt=0 if figure.caption else 0.6 * L,
            keep_with_next=True,
        )
        if figure.caption:
            p_cap = self.paragraph()
            self.text(p_cap, figure.caption, size=8, color="#6E6E6E")
            self.format(
                p_cap,
                8,
                alignment="CENTER",
                spacing_before_pt=0,
                spacing_after_pt=0.6 * L,
                keep_with_next=True,
            )

    def question(self, block: Question) -> None:
        self.panel(block.parts, block.side)

    def figures(self, block: FigureRow) -> None:
        for figure in block.figures:  # 한글 prints the figures of a row one under the other
            self.figure(figure)

    def build(self, items: list[Item]) -> bytes:
        write = {Question: self.question, FigureRow: self.figures, Callout: lambda block: self.callout(block.paras),
                 Section: self.section, AnswerTable: self.table, DataTable: self.data_table, Para: self.para}
        for block in layout_blocks(items):
            write[type(block)](block)
        return self.doc.to_bytes()


def cell_spans(row) -> list[tuple[int, int, str | list[Run] | None]]:
    """(start, end, content) in units of the 10 number/answer columns: a number, its answer, or an empty filler."""
    out, column = [], 0
    for cell in row:
        if isinstance(cell, Filler):
            out.append((column, column + 2 * cell.slots, None))
        else:
            out += [(column, column + 1, cell.number), (column + 1, column + 2 * cell.slots, cell.runs)]
        column += 2 * cell.slots
    return out


def preview_text(worksheet: Worksheet) -> str:
    """The plain text 한글 shows for a file it has not opened (Preview/PrvText.txt): the title, then each problem's
    number and text with its formulas as readable Unicode, CRLF lines, cut to the first PREVIEW_CHARS characters."""
    lines = [worksheet.title.strip()]
    for problem in worksheet.problems:
        text = MATH_SPAN.sub(lambda m: plain_formula(m[2]), problem.text)
        text = " ".join(text.split())
        if text:
            lines.append(f"{problem.number}. {text}")
    return "\r\n".join(lines)[:PREVIEW_CHARS] + "\r\n"


def build_hwpx(
    worksheet: Worksheet,
    edition: Edition,
    figures: Callable[[Problem, Asset], bytes | None] | None = None,
) -> bytes:
    writer = HwpxWriter(worksheet.title)
    items = worksheet_items(worksheet, edition, figures=figures)
    # The template's preview is an empty line; 한글's file list and search show this text instead
    writer.doc.package.write("Preview/PrvText.txt", preview_text(worksheet).encode("utf-8"))
    return writer.build(items)
