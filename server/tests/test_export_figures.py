"""Figure exports across PDF, DOCX, and HWPX: figure placement, scaling, captions, and backward compatibility."""

import functools
import io
import re
import unittest
import zipfile

from PIL import Image

from server.docx_export import build_docx
from server.export_document import Figure, layout_figure_group, worksheet_items
from server.hwpx_export import build_hwpx
from server.models import Asset, SourceRef, Worksheet
from server.pdf_export import build_pdf
from server.pdf_figures import PRINT_DPI, print_ready
from server.tests.test_docx_export import golden_worksheet

IMAGE_XOBJECT = re.compile(rb"/Subtype\s*/Image")


def make_png(width: int = 120, height: int = 80, color: tuple[int, int, int] = (200, 50, 50)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_scan_png(width: int = 2400, height: int = 1800, mark: int = 0) -> bytes:
    """A scanned crop: grey paper with sensor noise and a dark line, RGBA as a phone scan app saves it. Noise is what
    makes a scan heavy: it defeats PNG's compression. `mark` moves a dark square, so crops differ (Typst stores
    identical images once)."""
    img = _scan_paper(width, height).copy()
    img.paste((20, 20, 20, 255), (60 * mark, 60, 60 * mark + 200, 260))
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=1)  # as big as a scan, without the test waiting on zlib
    return buf.getvalue()


@functools.cache
def _scan_paper(width: int, height: int) -> Image.Image:
    noise = Image.effect_noise((width, height), 12).point(lambda v: min(255, v + 110))
    img = Image.merge("RGB", (noise, noise, noise))
    img.paste((20, 20, 20), (0, height // 3, width, height // 3 + 8))
    return img.convert("RGBA")


def scanned_sheet(count: int) -> Worksheet:
    """`count` problems, each with one crop of the uploaded page (golden problems repeated)."""
    base = golden_worksheet("standard", count)
    problems = []
    for index in range(count):
        problem = base.problems[index % len(base.problems)]
        asset = Asset(id=f"ast_{index}", problemId=f"p{index}", contentHash="sha256:" + "1" * 64,
                      mediaType="image/png", source=SourceRef(sourceId="up_1", documentHash="sha256:" + "0" * 64,
                                                              page=1 + index // 4, crop=(0.1, 0.1, 0.9, 0.5)))
        problems.append(problem.model_copy(update={"id": f"p{index}", "number": str(index + 1), "assets": [asset],
                                                   "figureLayout": {asset.id: "right"} if index % 2 else {}}))
    return base.model_copy(update={"problems": problems})


def worksheet_with_assets(assets: list[Asset]) -> Worksheet:
    worksheet = golden_worksheet("standard", 1)
    problem = worksheet.problems[0]
    fixed = problem.model_copy(update={"assets": [a.model_copy(update={"problemId": problem.id}) for a in assets]})
    return worksheet.model_copy(update={"problems": [fixed]})


class ScannedFiguresTests(unittest.TestCase):
    def test_pdf_of_23_scanned_crops_is_print_sized(self):
        """QA 2026-11-24: a scanned sheet of 23 problems failed its PDF three times out of three while HWPX, DOCX and
        MD worked. Its crops went into Typst at scan size (205 MB of PDF, a 1.6 GB compile child for 2400 x 1800
        crops); they now go in at print resolution."""
        scans = {f"ast_{index}": make_scan_png(mark=index) for index in range(23)}
        pdf_bytes = build_pdf(scanned_sheet(23), "teacher", figures=lambda problem, asset: scans[asset.id])
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertEqual(len(IMAGE_XOBJECT.findall(pdf_bytes)), 23)
        self.assertEqual(len(re.findall(rb"/DCTDecode", pdf_bytes)), 23)  # passed through as JPEG
        self.assertLess(len(pdf_bytes), 8 * 1024 * 1024)

    def test_print_ready_scales_to_print_size_and_flattens(self):
        data, extension = print_ready(make_scan_png(), 38.0, 28.5)
        self.assertEqual(extension, "jpg")
        with Image.open(io.BytesIO(data)) as img:
            self.assertEqual(img.mode, "L")  # no colour in it: greyscale
            self.assertLessEqual(img.width, round(38.0 / 25.4 * PRINT_DPI))
            self.assertLessEqual(img.height, round(28.5 / 25.4 * PRINT_DPI))

    def test_print_ready_keeps_colour_and_never_enlarges(self):
        data, _ = print_ready(make_png(120, 80, (200, 50, 50)), 86.5, 57.7)
        with Image.open(io.BytesIO(data)) as img:
            self.assertEqual((img.size, img.mode), ((120, 80), "RGB"))

    def test_print_ready_keeps_clean_line_art_as_png(self):
        img = Image.new("RGBA", (1200, 800), (0, 0, 0, 0))
        img.paste((0, 0, 0, 255), (100, 400, 1100, 406))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data, extension = print_ready(buf.getvalue(), 60.0, 40.0)
        self.assertEqual(extension, "png")
        with Image.open(io.BytesIO(data)) as out:
            self.assertEqual(out.getpixel((0, 0)), 255)  # transparency went onto white

    def test_only_page_crops_are_normalized(self):
        """Figures we draw (300 ppi line art) reach Typst untouched; crops of the page are marked for print_ready."""
        worksheet = worksheet_with_assets([Asset(
            id="ast_1", problemId="p", contentHash="sha256:" + "1" * 64, mediaType="image/png",
            source=SourceRef(sourceId="up_1", documentHash="sha256:" + "0" * 64, page=1, crop=(0.1, 0.1, 0.5, 0.5)))])
        items = worksheet_items(worksheet, "teacher", figures=lambda problem, asset: make_png())
        figures = [item for item in items if isinstance(item, Figure)]
        self.assertTrue(figures)
        self.assertTrue(all(figure.from_page for figure in figures))
        self.assertFalse(Figure(png=b"", width_mm=1, height_mm=1).from_page)


class ExportFiguresTests(unittest.TestCase):
    def setUp(self):
        self.png_data = make_png(120, 80)
        self.asset1 = Asset(
            id="ast_1",
            problemId="prob_fig_1",
            contentHash="sha256:" + "1" * 64,
            mediaType="image/png",
            source=SourceRef(sourceId="up_1", documentHash="sha256:" + "0" * 64, page=1, crop=(0.1, 0.1, 0.5, 0.5)),
        )
        self.asset2 = Asset(
            id="ast_2",
            problemId="prob_fig_1",
            contentHash="sha256:" + "1" * 64,
            mediaType="image/png",
            source=SourceRef(sourceId="up_1", documentHash="sha256:" + "0" * 64, page=1, crop=(0.5, 0.5, 0.9, 0.9)),
        )
        self.loader = lambda problem, asset: self.png_data

    def test_pdf_export_contains_image_xobject(self):
        worksheet = worksheet_with_assets([self.asset1])
        pdf_bytes = build_pdf(worksheet, "teacher", figures=self.loader)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))
        self.assertRegex(pdf_bytes, IMAGE_XOBJECT)

    def test_pdf_preview_contains_image_xobject(self):
        worksheet = worksheet_with_assets([self.asset1])
        preview_bytes = build_pdf(worksheet, "teacher", preview=True, figures=self.loader)
        self.assertTrue(preview_bytes.startswith(b"%PDF"))
        self.assertRegex(preview_bytes, IMAGE_XOBJECT)

    def test_docx_export_contains_media_and_drawing(self):
        worksheet = worksheet_with_assets([self.asset1])
        docx_bytes = build_docx(worksheet, "teacher", figures=self.loader)
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as pkg:
            names = pkg.namelist()
            self.assertIn("word/media/fig1.png", names)
            self.assertEqual(pkg.read("word/media/fig1.png"), self.png_data)
            doc_xml = pkg.read("word/document.xml").decode("utf-8")
            self.assertIn("<w:drawing>", doc_xml)
            rels_xml = pkg.read("word/_rels/document.xml.rels").decode("utf-8")
            self.assertIn('Target="media/fig1.png"', rels_xml)
            content_types = pkg.read("[Content_Types].xml").decode("utf-8")
            self.assertIn('Extension="png"', content_types)

    def test_hwpx_export_contains_picture(self):
        worksheet = worksheet_with_assets([self.asset1])
        hwpx_bytes = build_hwpx(worksheet, "teacher", figures=self.loader)
        self.assertTrue(hwpx_bytes.startswith(b"PK"))
        with zipfile.ZipFile(io.BytesIO(hwpx_bytes)) as pkg:
            sec_xml = pkg.read("Contents/section0.xml").decode("utf-8")
            has_pic = "<hp:pic" in sec_xml
            has_fallback = "(그림" in sec_xml
            self.assertTrue(has_pic or has_fallback)

    def test_without_loader_output_has_no_figure(self):
        worksheet = worksheet_with_assets([self.asset1])
        # PDF without loader
        pdf_bytes = build_pdf(worksheet, "teacher", figures=None)
        self.assertNotRegex(pdf_bytes, IMAGE_XOBJECT)

        # DOCX without loader
        docx_bytes = build_docx(worksheet, "teacher", figures=None)
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as pkg:
            media_files = [n for n in pkg.namelist() if n.startswith("word/media/")]
            self.assertEqual(media_files, [])
            doc_xml = pkg.read("word/document.xml").decode("utf-8")
            self.assertNotIn("<w:drawing>", doc_xml)

        # HWPX without loader
        hwpx_bytes = build_hwpx(worksheet, "teacher", figures=None)
        with zipfile.ZipFile(io.BytesIO(hwpx_bytes)) as pkg:
            sec_xml = pkg.read("Contents/section0.xml").decode("utf-8")
            self.assertNotIn("<hp:pic", sec_xml)

    def test_caption_rules_single_vs_multiple_figures(self):
        # Single figure: no caption
        ws_single = worksheet_with_assets([self.asset1])
        items_single = worksheet_items(ws_single, "teacher", figures=self.loader)
        figs_single = [it for it in items_single if isinstance(it, Figure)]
        self.assertEqual(len(figs_single), 1)
        self.assertEqual(figs_single[0].caption, "")

        # Multiple figures: "그림 1", "그림 2", ...
        ws_multi = worksheet_with_assets([self.asset1, self.asset2])
        items_multi = worksheet_items(ws_multi, "teacher", figures=self.loader)
        figs_multi = [it for it in items_multi if isinstance(it, Figure)]
        self.assertEqual(len(figs_multi), 2)
        self.assertEqual(figs_multi[0].caption, "그림 1")
        self.assertEqual(figs_multi[1].caption, "그림 2")

    def test_loader_returning_none_emits_nothing(self):
        worksheet = worksheet_with_assets([self.asset1])
        nil_loader = lambda problem, asset: None
        items = worksheet_items(worksheet, "teacher", figures=nil_loader)
        figs = [it for it in items if isinstance(it, Figure)]
        self.assertEqual(len(figs), 0)

    def test_layout_figure_group_scaling_and_captions(self):
        # 1 figure untouched
        fig1 = Figure(png=self.png_data, width_mm=20.0, height_mm=15.0, caption="사용자캡션")
        res1 = layout_figure_group([fig1])
        self.assertEqual(len(res1), 1)
        self.assertEqual(res1[0].width_mm, 20.0)
        self.assertEqual(res1[0].height_mm, 15.0)
        self.assertEqual(res1[0].caption, "사용자캡션")  # a given caption (e.g. a choice ①) is kept
        self.assertEqual(layout_figure_group([Figure(png=self.png_data, width_mm=20.0, height_mm=15.0, caption="")])[0].caption, "")

        # 4 figures -> each <= (86.5 - 9) / 3 mm wide, captions "그림 1".."그림 4"
        max_allowed_w = (86.5 - 9.0) / 3.0
        figs4 = [Figure(png=self.png_data, width_mm=40.0, height_mm=30.0) for _ in range(4)]
        res4 = layout_figure_group(figs4)
        self.assertEqual(len(res4), 4)
        for i, fig in enumerate(res4, 1):
            self.assertLessEqual(fig.width_mm, max_allowed_w + 1e-4)
            self.assertEqual(fig.caption, f"그림 {i}")

    def test_docx_export_six_figures_one_problem_has_table_with_drawings(self):
        assets = [
            Asset(
                id=f"ast_{i}",
                problemId="prob_fig_1",
                contentHash="sha256:" + str(i) * 64,
                mediaType="image/png",
                source=SourceRef(sourceId="up_1", documentHash="sha256:" + "0" * 64, page=1, crop=(0.1, 0.1, 0.5, 0.5)),
            )
            for i in range(1, 7)
        ]
        worksheet = worksheet_with_assets(assets)
        docx_bytes = build_docx(worksheet, "teacher", figures=self.loader)
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as pkg:
            doc_xml = pkg.read("word/document.xml").decode("utf-8")
            import xml.etree.ElementTree as ET

            root = ET.fromstring(doc_xml)
            W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            tbls = root.findall(f".//{{{W_NS}}}tbl")
            fig_tables = [t for t in tbls if len(t.findall(f".//{{{W_NS}}}drawing")) == 6]
            self.assertEqual(len(fig_tables), 1)
            tbl = fig_tables[0]
            rows = tbl.findall(f"./{{{W_NS}}}tr")
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertEqual(len(row.findall(f".//{{{W_NS}}}drawing")), 3)
