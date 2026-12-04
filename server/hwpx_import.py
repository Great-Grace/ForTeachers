"""Problems straight from a HWPX file's XML: its paragraphs, tables, Hancom equations and pictures.

A HWPX is a zip of XML (OWPML). Reading it directly keeps every equation exact (the equation script becomes LaTeX
through python-hwpx's own converter, the inverse of the export's latex_to_eqedit) and needs neither LibreOffice nor
a model reading page images. It also opens files the converter cannot: H2Orestart 0.8.0 and 0.8.1 refuse
ForTeachers' own HWPX exports ("source file could not be loaded", QA 2026-11-24), so a teacher could not upload a
sheet the app had made.

Two readings:
- ForTeachers' own export (server/hwpx_export.py): each problem head (the 13 pt number) starts a problem, the tinted
  panel after it holds the question (paragraphs, condition boxes, the choice grid, and the figures and tables set
  beside the text), the figures and tables right after the panel are the problem's own, and everything after them
  (steps, the answer, notes) is the explanation, which stays out.
- Any other HWPX: the text in reading order, cut into problems at their numbers as a text upload is
  (server.uploads.regions), with each picture going to the problem whose text holds it.

A figure becomes one page of the upload (its PNG) and an asset of its problem cropped to the whole page, so the
figure route serves it like any figure cropped from a page.

The file is untrusted: XML with a document type declaration is refused (no entity is ever expanded, nothing is
fetched), the package and each picture have size limits, and the parent runs this in the upload worker's child
process (server/upload_worker.py). `Unreadable` means "try the LibreOffice conversion instead".
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field

from lxml import etree

from server.models import APIError, Problem
from server.office import FAILED
from server.stage_contracts import Asset, SourceRef, TableBlock

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
HC = "{http://www.hancom.co.kr/hwpml/2011/core}"
OPF = "{http://www.idpf.org/2007/opf/}"

UNPACKED_LIMIT = 200 * 1024 * 1024  # all entries, uncompressed
XML_LIMIT = 50 * 1024 * 1024  # one XML part
ENTRY_LIMIT = 2000
FIGURE_LIMIT = 60  # an asset's page is at most 60 (SourceRef.page)
FIGURES_PER_PROBLEM = 12  # Problem.assets
FIGURE_BYTES = 32 * 1024 * 1024  # all figure PNGs together, as the page images of a PDF upload
FIGURE_PIXELS = 20_000_000
HEAD_HEIGHT = 1300  # the export's problem number: 13 pt (hwpx_export.HwpxWriter.para, style "problem")
CAPTION_LENGTH = 20  # Problem.figureCaptions values
WHOLE = (0.0, 0.0, 1.0, 1.0)
CHOICE = "①②③④⑤⑥⑦⑧⑨⑩"
# A picture's place in the text of a file read in reading order: private-use marks around its index.
FIGURE_MARK = re.compile("(\\d+)")
DTD = re.compile(rb"<!DOCTYPE|<!ENTITY", re.IGNORECASE)
HEAD = re.compile(r"^\s*(?P<number>\S{1,32}?)(?:\s+(?P<points>\d{1,2}(?:\.\d)?)점)?(?:\s+해설\s*없음)?\s*$")
QUICK_ANSWERS = "빠른 정답"


class Unreadable(Exception):
    """The XML reading gave nothing usable; the caller converts the file with LibreOffice instead."""


@dataclass
class Imported:
    problems: list[Problem]
    figures: list[bytes]  # PNG; figure i is page i + 1 of the upload


# -- the package --------------------------------------------------------------------------------------------------

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False,
                          huge_tree=False, remove_comments=True, remove_pis=True)


def _xml(raw: bytes):
    if DTD.search(raw):
        raise APIError(422, "office_failed", FAILED)
    try:
        return etree.fromstring(raw, _PARSER)
    except etree.XMLSyntaxError as error:
        raise Unreadable(f"XML: {error.__class__.__name__}") from None


@dataclass
class Package:
    sections: list = field(default_factory=list)
    char_heights: dict[str, int] = field(default_factory=dict)
    char_scripts: dict[str, str] = field(default_factory=dict)  # charPr id -> "sup" | "sub"
    numbered: dict[str, tuple[str, int]] = field(default_factory=dict)  # paraPr id -> (numbering id, level)
    binaries: dict[str, bytes] = field(default_factory=dict)  # binaryItemIDRef -> file bytes


def read_package(data: bytes) -> Package:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError) as error:
        raise Unreadable(f"zip: {error.__class__.__name__}") from None
    with archive:
        entries = archive.infolist()
        if len(entries) > ENTRY_LIMIT or sum(entry.file_size for entry in entries) > UNPACKED_LIMIT:
            raise APIError(413, "source_limit", "한글 파일이 너무 커요. 파일을 나누어 올려 주세요.")
        names = {entry.filename: entry for entry in entries}

        def read(name: str) -> bytes:
            entry = names[name]
            if name.lower().endswith((".xml", ".hpf")) and entry.file_size > XML_LIMIT:
                raise APIError(413, "source_limit", "한글 파일이 너무 커요. 파일을 나누어 올려 주세요.")
            try:
                return archive.read(entry)
            except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, EOFError) as error:
                raise Unreadable(f"zip entry: {error.__class__.__name__}") from None

        package = Package()
        hrefs: dict[str, str] = {}
        order: list[str] = []
        if "Contents/content.hpf" in names:
            manifest = _xml(read("Contents/content.hpf"))
            for item in manifest.iter(f"{OPF}item"):
                if item.get("id") and item.get("href"):
                    hrefs[item.get("id")] = item.get("href")
            order = [hrefs[ref.get("idref")] for ref in manifest.iter(f"{OPF}itemref")
                     if hrefs.get(ref.get("idref"), "").startswith("Contents/section")]
        sections = [name for name in order if name in names] or sorted(
            (name for name in names if re.fullmatch(r"Contents/section\d+\.xml", name)),
            key=lambda name: int(re.search(r"\d+", name.rsplit("/", 1)[1]).group()))
        if not sections:
            raise Unreadable("no section")
        package.sections = [_xml(read(name)) for name in sections]
        if "Contents/header.xml" in names:
            header = _xml(read("Contents/header.xml"))
            for char in header.iter(f"{HH}charPr"):
                identity = char.get("id", "")
                if (char.get("height") or "").isdigit():
                    package.char_heights[identity] = int(char.get("height"))
                if char.find(f"{HH}supscript") is not None:
                    package.char_scripts[identity] = "sup"
                elif char.find(f"{HH}subscript") is not None:
                    package.char_scripts[identity] = "sub"
            for para in header.iter(f"{HH}paraPr"):
                heading = para.find(f"{HH}heading")
                if heading is not None and heading.get("type") in ("NUMBER", "OUTLINE"):
                    level = int(heading.get("level") or 0) if (heading.get("level") or "0").isdigit() else 0
                    package.numbered[para.get("id", "")] = (f"{heading.get('type')}{heading.get('idRef')}", level)
        for identity, href in hrefs.items():
            if href.startswith("BinData/") and href in names:
                package.binaries[identity] = read(href)
        for name in names:  # a package without a manifest entry for its picture: BinData/<id>.<ext>
            if name.startswith("BinData/"):
                stem = name[len("BinData/"):].rsplit(".", 1)[0]
                if stem not in package.binaries:
                    package.binaries[stem] = read(name)
        return package


# -- paragraphs -----------------------------------------------------------------------------------------------------

def latex_of(script: str) -> str:
    """The LaTeX of a Hancom equation script; the script itself when the converter cannot read it."""
    from hwpx.equation.eqedit import eqedit_to_latex
    script = " ".join(script.split())
    try:
        latex = eqedit_to_latex(script)
    except Exception:  # noqa: BLE001 - the converter raises its own and parser errors; keep the script as text
        return script
    return latex.replace("$", "\\$") if latex else script


def _runs(paragraph):
    return paragraph.findall(f"{HP}run")


def _children(paragraph):
    """(run, child) for the paragraph's inline objects, in order."""
    for run in _runs(paragraph):
        for child in run:
            yield run, child


def _text_of_t(element) -> str:
    """An hp:t with its mixed content: tabs and spaces as spaces, a line break as a new line."""
    out = [element.text or ""]
    for child in element:
        tag = etree.QName(child).localname if isinstance(child.tag, str) else ""
        if tag == "lineBreak":
            out.append("\n")
        elif tag in ("tab", "fwSpace", "nbSpace"):
            out.append(" ")
        elif tag == "hyphen":
            out.append("-")
        else:
            out.append("".join(child.itertext()))
        out.append(child.tail or "")
    return "".join(out)


@dataclass
class Context:
    package: Package
    pictures: list[bytes | None] = field(default_factory=list)  # each picture met, its file bytes (None if missing)
    counters: dict[str, list[int]] = field(default_factory=dict)

    def picture(self, pic) -> int:
        image = pic.find(f".//{HC}img")
        reference = image.get("binaryItemIDRef") if image is not None else None
        self.pictures.append(self.package.binaries.get(reference or ""))
        return len(self.pictures) - 1


def _raised(text: str) -> str:
    """A raised run (an exponent the export's plain-math pass set as superscript) as the text it came from: the
    superscript characters plain_math reads (x², 2ˣ), else x^(…)."""
    from server.plain_math import SUPERSCRIPTS
    raised = {plain: sup for sup, plain in SUPERSCRIPTS.items()}
    if all(char in raised for char in text):
        return "".join(raised[char] for char in text)
    return f"^{text}" if len(text) == 1 else f"^({text})"


def inline(paragraph, context: Context, marks: bool = False) -> str:
    """The paragraph's own text: its runs with each equation as $LaTeX$, a raised or lowered run as ^(…)/_(…). With
    `marks`, each picture leaves its mark (FIGURE_MARK) where it stands. Tables and text boxes are not inline."""
    out: list[str] = []
    for run, child in _children(paragraph):
        tag = etree.QName(child).localname if isinstance(child.tag, str) else ""
        if tag == "t":
            text = _text_of_t(child)
            script = context.package.char_scripts.get(run.get("charPrIDRef", ""))
            if script and text.strip():
                text = _raised(text.strip()) if script == "sup" else f"_{text.strip() if len(text.strip()) == 1 else f'({text.strip()})'}"
            # The export's plain-math pass prints a hyphen between terms as a minus sign; the text keeps the hyphen.
            out.append(text.replace("\u2212", "-"))
        elif tag == "equation":
            script = child.findtext(f"{HP}script") or ""
            if script.strip():
                out.append(f"${latex_of(script)}$")
        elif tag == "pic" and marks:
            out.append(f"{context.picture(child)}")
    return "".join(out).replace(" ", " ")


def _tables(paragraph) -> list:
    return [child for _, child in _children(paragraph) if child.tag == f"{HP}tbl"]


def _pictures(paragraph) -> list:
    return [child for _, child in _children(paragraph) if child.tag == f"{HP}pic"]


def _cells(table) -> list[list]:
    """The table's cells as rows of hp:tc, in order."""
    return [row.findall(f"{HP}tc") for row in table.findall(f"{HP}tr")]


def _cell_paragraphs(cell) -> list:
    sub = cell.find(f"{HP}subList")
    return sub.findall(f"{HP}p") if sub is not None else []


def _first_height(paragraph, package: Package) -> int | None:
    for run, child in _children(paragraph):
        if child.tag == f"{HP}t" and _text_of_t(child).strip():
            return package.char_heights.get(run.get("charPrIDRef", ""))
    return None


def _empty(paragraph, context: Context) -> bool:
    return not inline(paragraph, context).strip() and not _tables(paragraph) and not _pictures(paragraph)


# -- ForTeachers' own export ----------------------------------------------------------------------------------------

@dataclass
class Draft:
    """One problem as it is read, before it becomes a Problem."""
    number: str
    points: str = ""
    lines: list[tuple[str, str]] = field(default_factory=list)  # (kind, text): para, condition, display, choices
    figures: list[tuple[int, str, str]] = field(default_factory=list)  # (picture index, "right"/"below", caption)
    tables: list[tuple[list[list[str]], str]] = field(default_factory=list)  # (rows, placement)


def _ours(top: list, context: Context) -> bool:
    """Whether the file is a ForTeachers export: its first line is the export date alone (older exports: the
    program's name before it) and it has problem heads."""
    first = next((inline(p, context) for p in top if inline(p, context).strip()), "")
    dated = re.fullmatch(r"\d{4}\. \d{1,2}\. \d{1,2}\.", first.strip()) is not None
    return (dated or "ForTeachers" in first) and any(_first_height(p, context.package) == HEAD_HEIGHT for p in top)


def _choice_table(table, context: Context) -> list[str] | None:
    """The options of a choice grid (every filled cell starts with ①, ②, …), or None."""
    texts = [" ".join(inline(p, context).strip() for p in _cell_paragraphs(cell)).strip()
             for row in _cells(table) for cell in row]
    texts = [text for text in texts if text]
    if texts and all(text[0] in CHOICE for text in texts):
        return texts
    return None


def _table_rows(table, context: Context) -> list[list[str]]:
    rows = [[" ".join(inline(p, context).strip() for p in _cell_paragraphs(cell)).strip() for cell in row]
            for row in _cells(table)]
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) for row in rows if row] if width else []


def _panel(cell, draft: Draft, context: Context, placement: str = "below") -> None:
    """The question inside the export's panel cell (or the left cell beside its figures)."""
    for paragraph in _cell_paragraphs(cell):
        tables = _tables(paragraph)
        text = inline(paragraph, context).strip()
        if text:
            only_formula = re.fullmatch(r"\$[^$]+\$", text) is not None
            draft.lines.append(("display" if only_formula else "para", text))
        for table in tables:
            grid = _cells(table)
            options = _choice_table(table, context)
            if options is not None:
                draft.lines.append(("choices", " ".join(options)))
            elif len(grid) == 1 and len(grid[0]) == 2:  # the question text beside its figures and tables
                _panel(grid[0][0], draft, context)
                _side(grid[0][1], draft, context)
            elif len(grid) == 1 and len(grid[0]) == 1:  # the white box of condition lines
                for line in _cell_paragraphs(grid[0][0]):
                    if inline(line, context).strip():
                        draft.lines.append(("condition", inline(line, context).strip()))
            else:
                rows = _table_rows(table, context)
                if rows:
                    draft.tables.append((rows, placement))
        for pic in _pictures(paragraph):
            draft.figures.append((context.picture(pic), placement, ""))


def _side(cell, draft: Draft, context: Context) -> None:
    """The figures (each with the caption under it) and data tables the export set to the right of the text."""
    for paragraph in _cell_paragraphs(cell):
        pictures = _pictures(paragraph)
        for pic in pictures:
            draft.figures.append((context.picture(pic), "right", ""))
        for table in _tables(paragraph):
            rows = _table_rows(table, context)
            if rows:
                draft.tables.append((rows, "right"))
        text = inline(paragraph, context).strip()
        if text and not pictures and draft.figures and len(text) <= CAPTION_LENGTH:
            index, placement, _ = draft.figures[-1]
            draft.figures[-1] = (index, placement, text)


def _our_problems(top: list, context: Context) -> list[Draft]:
    package = context.package
    heads = [i for i, p in enumerate(top) if _first_height(p, package) == HEAD_HEIGHT]
    drafts: list[Draft] = []
    for position, start in enumerate(heads):
        end = heads[position + 1] if position + 1 < len(heads) else len(top)
        head = HEAD.match(inline(top[start], context).strip())
        if head is None:
            continue
        draft = Draft(number=head["number"].rstrip("."), points=head["points"] or "")
        panel = False
        for paragraph in top[start + 1:end]:
            text = inline(paragraph, context).strip()
            if text == QUICK_ANSWERS:
                break
            tables, pictures = _tables(paragraph), _pictures(paragraph)
            if not panel and not text and len(tables) == 1 and len(_cells(tables[0])) == 1 \
                    and len(_cells(tables[0])[0]) == 1 and _choice_table(tables[0], context) is None:
                _panel(_cells(tables[0])[0][0], draft, context)
                panel = True
                continue
            if not panel and not text and tables and _choice_table(tables[0], context) is not None:
                draft.lines.append(("choices", " ".join(_choice_table(tables[0], context))))
                continue
            if pictures and not text:  # a figure row under the question
                draft.figures += [(context.picture(pic), "below", "") for pic in pictures]
                continue
            if tables and not text and not pictures:  # a data table under the question
                rows = _table_rows(tables[0], context)
                if rows and len(rows) * len(rows[0]) > 1:
                    draft.tables.append((rows, "below"))
                    continue
                break  # a one-cell table here is a teacher note: the explanation has begun
            if text and draft.figures and not tables and not pictures and len(text) <= CAPTION_LENGTH \
                    and _first_height(paragraph, package) == 800 and not draft.figures[-1][2]:
                index, placement, _ = draft.figures[-1]  # the caption under a figure (8 pt)
                draft.figures[-1] = (index, placement, text)
                continue
            if _empty(paragraph, context):
                continue
            break  # the explanation (steps, answer, notes) stays out of the new worksheet
        drafts.append(draft)
    return drafts


def _draft_text(draft: Draft) -> str:
    """The problem text as the export reads it back (export_document.question_parts): paragraphs apart by a blank
    line, each condition and lone formula on its own line, the choices on the last line, the points as [N점]."""
    out: list[str] = []
    previous = ""
    for kind, text in draft.lines:
        if kind == "choices":
            continue
        if out and kind == "para" and previous == "para":
            out.append("")
        out.append(text)
        previous = kind
    if draft.points:
        if out:
            out[-1] = f"{out[-1]} [{draft.points}점]"
        else:
            out.append(f"[{draft.points}점]")
    out += [text for kind, text in draft.lines if kind == "choices"][-1:]
    return "\n".join(out).strip()


# -- any other HWPX -------------------------------------------------------------------------------------------------

_SKIPPED = {"header", "footer", "footNote", "endNote", "secPr", "colPr", "pageNum", "autoNum", "fieldBegin",
            "fieldEnd", "bookmark", "pageHiding", "newNum", "pageNumCtrl"}


def _reading_order(paragraphs, context: Context, lines: list[str]) -> None:
    """Every paragraph's text in reading order, table cells and text boxes included, one line each. A paragraph
    numbered by its style (문단 번호) gets the number it shows."""
    for paragraph in paragraphs:
        numbered = context.package.numbered.get(paragraph.get("paraPrIDRef", ""))
        text = inline(paragraph, context, marks=True)
        if numbered is not None and text.strip():
            counts = context.counters.setdefault(numbered[0], [0] * 10)
            level = min(numbered[1], 9)
            counts[level] += 1
            counts[level + 1:] = [0] * (9 - level)
            if level == 0:
                text = f"{counts[0]}. {text.lstrip()}"
        if text.strip():
            lines.extend(text.split("\n"))
        for _, child in _children(paragraph):
            tag = etree.QName(child).localname if isinstance(child.tag, str) else ""
            if tag == "tbl":
                for row in _cells(child):
                    cells: list[str] = []
                    for cell in row:
                        inner: list[str] = []
                        _reading_order(_cell_paragraphs(cell), context, inner)
                        cells.append(" ".join(line.strip() for line in inner if line.strip()))
                    cells = [cell for cell in cells if cell]
                    if len(cells) > 1 and all(cell[0] in CHOICE for cell in cells):
                        lines.append(" ".join(cells))  # a choice grid: the options on one line
                    else:
                        lines.extend(cells)
            elif tag not in _SKIPPED and tag not in ("t", "equation", "pic"):
                for sub in child.iter(f"{HP}subList"):  # a text box, a drawn shape with text
                    if sub.getparent() is not None and etree.QName(sub.getparent()).localname not in _SKIPPED:
                        _reading_order(sub.findall(f"{HP}p"), context, lines)


def _joined_choices(text: str) -> str:
    """Options printed one per line at the end of a problem, joined on its last line as the export expects."""
    lines = text.rstrip().split("\n")
    end = len(lines)
    while end > 0 and lines[end - 1].strip()[:1] in CHOICE and lines[end - 1].strip():
        end -= 1
    if len(lines) - end > 1:
        lines = lines[:end] + [" ".join(line.strip() for line in lines[end:])]
    return "\n".join(lines)


# -- problems -------------------------------------------------------------------------------------------------------

def _png(raw: bytes | None) -> bytes | None:
    """A picture of the file as a PNG on white, or None when it is not an image the upload takes."""
    if not raw:
        return None
    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ("PNG", "JPEG", "BMP", "GIF") or image.width * image.height > FIGURE_PIXELS:
                return None
            image.load()
            rgba = image.convert("RGBA")
            flat = Image.new("RGB", rgba.size, "white")
            flat.paste(rgba, mask=rgba.getchannel("A"))
            buffer = io.BytesIO()
            flat.save(buffer, format="PNG")
            return buffer.getvalue()
    except Exception:  # noqa: BLE001 - a picture Pillow cannot decode is left out; its problem still asks for it
        return None


def _fingerprint(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def read_hwpx(data: bytes, source_id: str) -> Imported:
    """The file's problems and figures. Raises Unreadable when there is nothing to make problems from."""
    package = read_package(data)
    context = Context(package)
    top = [p for section in package.sections for p in section.findall(f"{HP}p")]
    drafts: list[tuple[str, str, list[tuple[int, str, str]], list[tuple[list[list[str]], str]]]] = []
    if _ours(top, context):
        for draft in _our_problems(top, context):
            drafts.append((draft.number, _draft_text(draft), draft.figures, draft.tables))
    else:
        lines: list[str] = []
        _reading_order(top, context, lines)
        text = "\n".join(line.rstrip() for line in lines)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        from server.uploads import CHOICES, QUESTION, regions
        for found in regions(text, 1):
            marks = [int(index) for index in FIGURE_MARK.findall(found.text)]
            body = _joined_choices(FIGURE_MARK.sub("", found.text)).strip()
            if body or marks:
                drafts.append((found.number, body, [(index, "below", "") for index in marks], []))
        # A file that does not read as a worksheet (no question, no choices) or whose numbers were not found (one
        # long text) is drawn and read from its page images instead, as every 한글 file was before.
        if not any(QUESTION.search(text) or CHOICES.search(text) for _, text, _, _ in drafts):
            raise Unreadable("no question in the text")
        if len(drafts) == 1 and len(drafts[0][1]) > 1500:
            raise Unreadable("no problem numbers in a long text")
    if not any(text.strip() for _, text, _, _ in drafts):
        raise Unreadable("no problem text")
    document_hash = _fingerprint(data)
    figures: list[bytes] = []
    problems: list[Problem] = []
    for number, text, placed, tables in drafts:
        problem_id = uuid.uuid4().hex
        assets: list[Asset] = []
        layout: dict[str, str] = {}
        captions: dict[str, str] = {}
        refs: list[SourceRef] = []
        missing = False
        for index, placement, caption in placed:
            png = _png(context.pictures[index]) if index < len(context.pictures) else None
            if png is None or len(figures) >= FIGURE_LIMIT or len(assets) >= FIGURES_PER_PROBLEM \
                    or sum(map(len, figures)) + len(png) > FIGURE_BYTES:
                missing = True
                continue
            figures.append(png)
            ref = SourceRef(sourceId=source_id, documentHash=document_hash, page=len(figures), crop=WHOLE)
            asset = Asset(id=uuid.uuid4().hex, problemId=problem_id, contentHash=_fingerprint(png),
                          mediaType="image/png", source=ref)
            refs.append(ref)
            assets.append(asset)
            layout[asset.id] = placement
            if caption:
                captions[asset.id] = caption[:CAPTION_LENGTH]
        blocks = []
        for rows, placement in tables:
            block = TableBlock(id=uuid.uuid4().hex, kind="table", rows=rows[:200])
            blocks.append(block)
            layout[block.id] = placement
        problems.append(Problem(
            id=problem_id, number=number[:32] or str(len(problems) + 1), text=text[:20000], page=1, confirmed=False,
            assets=assets, sourceRefs=refs, blocks=blocks, needsFigure=bool(assets) or missing,
            figureLayout=layout, figureCaptions=captions,
            figureNote="한글 파일의 그림 일부를 옮기지 못했어요. 그림의 조건을 적어 주세요." if missing else ""))
    if len(problems) > 100:
        raise APIError(413, "problem_limit", "문항이나 글이 너무 많아요. 문제지를 나누어 올려 주세요.")
    return Imported(problems, figures)
