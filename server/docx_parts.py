"""Word package parts for the answer sheet: styles, settings, footers and fixed package XML.

Design values follow docs/product/TYPESETTING_SPEC.md v3 with Word-available fonts: 맑은 고딕 for the gothic,
바탕 (Latin in Cambria) for problem text and Cambria Math for formulas. 1 L = 14 pt = 280 twips.
"""

from __future__ import annotations

from datetime import UTC, datetime
from xml.sax.saxutils import escape

from server.export_layout import colours, today  # noqa: F401 - today stays importable from here

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"

# Word writes colours as bare hex (server.export_layout.PALETTE).
ACCENT, TINT, RULE_TINT, INK, GRAY_CHIP, TEACHER_FILL, ICON, DOTTED = colours(
    "ACCENT", "TINT", "RULE_TINT", "INK", "GRAY_CHIP", "TEACHER_FILL", "ICON", "DOTTED")
PANEL, HAIR, BRAND, STATUS_FILL, STATUS_TEXT = colours("PANEL", "HAIR", "BRAND", "STATUS_FILL", "STATUS_TEXT")
DATA_RULE, DATA_HEADER = colours("DATA_RULE", "DATA_HEADER")
L = 280  # line pitch in twips


def mm(value: float) -> int:
    """Millimetres to twips."""
    return round(value * 1440 / 25.4)


def emu(mm_value: float) -> int:
    """Millimetres to English Metric Units (1 mm = 36,000 EMUs)."""
    return round(mm_value * 36000)


GOTHIC = '<w:rFonts w:ascii="Malgun Gothic" w:hAnsi="Malgun Gothic" w:eastAsia="맑은 고딕" w:cs="Malgun Gothic"/>'
SERIF = '<w:rFonts w:ascii="Cambria" w:hAnsi="Cambria" w:eastAsia="바탕" w:cs="Batang"/>'
EXACT = f'<w:spacing w:before="0" w:after="0" w:line="{L}" w:lineRule="exact"/>'

# style id -> (name, pPr, rPr)
STYLES: dict[str, tuple[str, str, str]] = {
    "FtBrand": ("브랜드 줄", (f'<w:keepNext/><w:tabs><w:tab w:val="right" w:pos="{round(182 * 1440 / 25.4)}"/></w:tabs>'
                '<w:spacing w:before="0" w:after="100" w:line="240" w:lineRule="auto"/>'), ""),
    "FtTitle": ("해설지 제목", '<w:keepNext/><w:spacing w:after="60" w:line="240" w:lineRule="auto"/>',
                '<w:b/><w:sz w:val="28"/><w:szCs w:val="28"/>'),
    "FtMeta": ("판본 정보",
               (f'<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="11" w:color="{INK}"/></w:pBdr>'
               f'<w:spacing w:after="{L}" w:line="240" w:lineRule="auto"/>'),
               '<w:color w:val="6E6E6E"/><w:sz w:val="15"/><w:szCs w:val="15"/>'),
    "FtProblem": ("문항 머리",
                  (f'<w:keepNext/><w:keepLines/><w:pBdr><w:bottom w:val="dotted" w:sz="3" w:space="3" '
                  f'w:color="{DOTTED}"/></w:pBdr><w:spacing w:before="{round(2.2 * L)}" w:after="0" '
                  'w:line="240" w:lineRule="auto"/>'),
                  '<w:sz w:val="19"/><w:szCs w:val="19"/>'),
    "FtQuestion": ("문제",
                   (f'<w:keepNext/><w:spacing w:before="{mm(2.4)}" w:after="{round(0.6 * L)}" '
                   f'w:line="{L}" w:lineRule="exact"/><w:jc w:val="both"/>'),
                   f'{SERIF}<w:sz w:val="19"/><w:szCs w:val="19"/>'),
    "FtStep": ("단계 제목", (f'<w:keepNext/><w:spacing w:before="{round(0.3 * L)}" w:after="0" '
               f'w:line="{L}" w:lineRule="exact"/><w:jc w:val="left"/>'), ""),
    "FtBody": ("본문", f'{EXACT}<w:jc w:val="both"/>', '<w:spacing w:val="-4"/>'),
    "FtDisplay": ("전시 수식", (f'<w:spacing w:before="{round(0.3 * L)}" '
                  f'w:after="{round(0.3 * L)}" w:line="240" w:lineRule="auto"/><w:jc w:val="left"/>'), ""),
    "FtChip": ("칩", f'<w:keepNext/><w:keepLines/>{EXACT}', ""),
    "FtAnswer": ("답", ('<w:keepLines/><w:spacing w:before="0" w:after="0" w:line="240" '
                 'w:lineRule="auto"/><w:jc w:val="right"/>'), ""),
    "FtTableTitle": ("빠른 정답 제목", (f'<w:keepNext/><w:spacing w:before="{round(2.2 * L)}" '
                     f'w:after="{round(0.2 * L) + 100}" w:line="240" w:lineRule="auto"/>'),
                     '<w:b/><w:sz w:val="20"/><w:szCs w:val="20"/>'),
    "FtCell": ("빠른 정답 칸", ('<w:spacing w:before="0" w:after="0" w:line="240" '
               'w:lineRule="auto"/><w:jc w:val="left"/>'), '<w:sz w:val="17"/><w:szCs w:val="17"/>'),
    "FtFooter": ("꼬리말", '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>', ""),
}
STYLE_OF = {"title": "FtTitle", "meta": "FtMeta", "problem": "FtProblem", "question": "FtQuestion",
            "question_display": "FtQuestion", "condition": "FtQuestion",
            "step": "FtStep", "body": "FtBody", "display": "FtDisplay", "answer": "FtAnswer",
            "table_title": "FtTableTitle"}


def r(text: str, props: str = "") -> str:
    r_pr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def color(value: str) -> str:
    return f'<w:color w:val="{value}"/>'


def size(half_points: int) -> str:
    return f'<w:sz w:val="{half_points}"/><w:szCs w:val="{half_points}"/>'


def styles_xml() -> str:
    defined = "".join(
        f'<w:style w:type="paragraph" w:customStyle="1" w:styleId="{style_id}"><w:name w:val="{name}"/>'
        f'<w:basedOn w:val="Normal"/><w:qFormat/><w:pPr>{p_pr}</w:pPr><w:rPr>{r_pr}</w:rPr></w:style>'
        for style_id, (name, p_pr, r_pr) in STYLES.items())
    # en-US with ko-KR East Asian: a ko-KR default makes Word draw formula letters in the Korean font.
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{W}">'
        f'<w:docDefaults><w:rPrDefault><w:rPr>{GOTHIC}<w:color w:val="{INK}"/><w:sz w:val="18"/>'
        '<w:szCs w:val="18"/><w:lang w:val="en-US" w:eastAsia="ko-KR"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:wordWrap w:val="0"/><w:autoSpaceDE w:val="0"/><w:autoSpaceDN w:val="0"/>'
        f'{EXACT}</w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        f'{defined}</w:styles>'
    )


CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="png" ContentType="image/png"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
<Override PartName="/word/footer2.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

PACKAGE_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""


def document_rels_xml(num_figures: int = 0) -> str:
    rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>',
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>',
        '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer2.xml"/>',
    ]
    for i in range(1, num_figures + 1):
        rels.append(
            f'<Relationship Id="rId{4 + i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            f'Target="media/fig{i}.png"/>'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        + "\n".join(rels)
        + "\n</Relationships>"
    )


DOCUMENT_RELS = document_rels_xml(0)

# evenAndOddHeaders: the page number sits on the outer side (odd pages right, even pages left).
SETTINGS = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings xmlns:w="{W}" xmlns:m="{M}">'
            '<w:evenAndOddHeaders/><w:compat><w:compatSetting w:name="compatibilityMode" '
            'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat><m:mathPr>'
            '<m:mathFont m:val="Cambria Math"/><m:dispDef/><m:wrapIndent m:val="1440"/></m:mathPr></w:settings>')


def footer_xml(title: str, odd: bool) -> str:
    """Page number (9 pt) on the outer side, the title (6.5 pt grey) 3 mm inward from it."""
    number = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE '
              '</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
              '<w:r><w:fldChar w:fldCharType="end"/></w:r>')
    name = f'<w:r><w:rPr><w:color w:val="808080"/><w:sz w:val="13"/></w:rPr><w:t>{escape(title)}</w:t></w:r>'
    gap = '<w:r><w:rPr><w:spacing w:val="150"/><w:sz w:val="13"/></w:rPr><w:t xml:space="preserve"> </w:t></w:r>'
    body = name + gap + number if odd else number + gap + name
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr xmlns:w="{W}"><w:p><w:pPr>'
            f'<w:pStyle w:val="FtFooter"/><w:jc w:val="{"right" if odd else "left"}"/></w:pPr>{body}</w:p></w:ftr>')


def section_xml(columns: int) -> str:
    """A4, margins top 18 / bottom 20 / sides 14 mm; two columns 9 mm apart with a rule between them."""
    cols = f'<w:cols w:num="2" w:space="{mm(9)}" w:sep="1"/>' if columns == 2 else '<w:cols w:num="1"/>'
    return ('<w:sectPr><w:footerReference w:type="default" r:id="rId3"/><w:footerReference w:type="even" '
            'r:id="rId4"/><w:type w:val="continuous"/><w:pgSz w:w="11906" w:h="16838"/>'
            f'<w:pgMar w:top="{mm(18)}" w:right="{mm(14)}" w:bottom="{mm(20)}" w:left="{mm(14)}" w:header="567" '
            f'w:footer="{mm(9)}" w:gutter="0"/>{cols}</w:sectPr>')


def core_xml(title: str) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f'<dc:title>{escape(title)}</dc:title><dc:language>ko-KR</dc:language>'
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created></cp:coreProperties>'
    )
