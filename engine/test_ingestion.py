"""Generated local fixtures exercise ingestion boundaries without live APIs."""

import hashlib
import json
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock, patch

from contracts import GenerationRequest
from ingestion import (
    MAX_FILE_BYTES,
    PROCESS_TIMEOUT_SECONDS,
    IngestionError,
    _pdf,
    _run_worker,
    ingest,
    preflight,
)

CAPABILITIES = preflight()


class IngestionTestCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "private-output"

    def request(self, **kwargs):
        return GenerationRequest("teacher", "domain", **kwargs)

    def assert_error(self, code, request):
        with self.assertRaises(IngestionError) as caught:
            ingest(request, self.output)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), caught.exception.message)
        return caught.exception


class CommonIngestionTests(IngestionTestCase):
    def test_text_hashes_exact_utf8_source_bytes_and_keeps_span(self):
        text = "  x² + 1 = 2\n문제  "
        result = ingest(self.request(text=text), self.output)
        self.assertEqual(result.text, text)
        self.assertEqual(result.source.document_hash, hashlib.sha256(text.encode("utf-8")).hexdigest())
        self.assertEqual(result.source.text_span, [0, len(text)])
        self.assertEqual(result.source.crop, [0, 0, 1, 1])
        self.assertIsNone(result.image_path)
        self.assertFalse(self.output.exists())

    def test_catalog_requires_upstream_resolution(self):
        self.assert_error("catalog_unresolved", self.request(catalog_id="catalog-one"))

    def test_invalid_input_request_is_typed(self):
        self.assert_error("invalid_request", self.request(text="x=1", source={"path": "x.png"}))

    def test_invalid_unicode_text_is_a_typed_request_error(self):
        self.assert_error("invalid_request", self.request(text="\ud800"))

    def test_crops_reject_out_of_bounds_empty_boolean_and_nonfinite(self):
        for crop in ([-0.1, 0, 1, 1], [0, 0, 1.1, 1], [0, 1, 1, 1],
                     [0.5, 0, 0.2, 1], [False, 0, 1, 1], [0, 0, float("nan"), 1], [0, 0, 10 ** 400, 1], [0, 0, 1]):
            with self.subTest(crop=crop):
                self.assert_error("invalid_crop", self.request(source={"path": "local.png", "crop": crop}))

    def test_pdf_requires_explicit_one_based_page(self):
        self.assert_error("page_required", self.request(source={"path": "local.pdf"}))
        for page in (0, -1, True, "1", 1.5):
            with self.subTest(page=page):
                self.assert_error("invalid_page", self.request(source={"path": "local.pdf", "page": page}))

    def test_image_rejects_a_second_page(self):
        self.assert_error("invalid_page", self.request(source={"path": "local.png", "page": 2}))

    def test_unsupported_format_remote_path_and_extra_fields_rejected(self):
        self.assert_error("unsupported_format", self.request(source={"path": "local.svg"}))
        self.assert_error("invalid_source", self.request(source={"path": "https://host/local.png"}))
        self.assert_error("invalid_source", self.request(source={"path": "local.png", "other": "secret"}))

    def test_directory_and_oversized_file_rejected_before_parsing(self):
        directory = self.root / "directory.png"
        directory.mkdir()
        self.assert_error("invalid_source", self.request(source={"path": str(directory)}))
        source = self.root / "large.png"
        with source.open("wb") as stream:
            stream.seek(MAX_FILE_BYTES)
            stream.write(b"x")
        self.assert_error("file_too_large", self.request(source={"path": str(source)}))

    def test_missing_dependency_is_typed_and_does_not_create_artifacts(self):
        source = self.root / "source.png"
        source.write_bytes(b"source")
        with patch("ingestion.preflight", return_value={"pillow": False}):
            self.assert_error("dependency_missing", self.request(source={"path": str(source)}))
        self.assertFalse(self.output.exists())

    def test_worker_timeout_kills_the_parser_process_group(self):
        process = Mock(pid=12345)
        process.communicate.side_effect = [subprocess.TimeoutExpired("worker", PROCESS_TIMEOUT_SECONDS), ("", None)]
        with (
            patch("ingestion.subprocess.Popen", return_value=process) as start,
            patch("ingestion.os.killpg") as kill,
            self.assertRaises(IngestionError) as caught,
        ):
            _run_worker({"path": "local"})
        self.assertEqual(caught.exception.code, "processing_timeout")
        self.assertEqual(kill.call_args.args[0], process.pid)
        self.assertTrue(start.call_args.kwargs["start_new_session"])
        self.assertEqual(process.communicate.call_args_list[0].kwargs["timeout"], 30)

    def test_worker_crash_and_unstructured_output_are_typed(self):
        for returncode, output in ((-9, ""), (0, "not JSON"), (0, json.dumps({"text": 1}))):
            process = Mock(returncode=returncode)
            process.communicate.return_value = (output, None)
            with self.subTest(returncode=returncode, output=output), patch("ingestion.subprocess.Popen", return_value=process):
                with self.assertRaises(IngestionError) as caught:
                    _run_worker({})
                self.assertEqual(caught.exception.code, "processing_failed")

    def test_preflight_reports_boolean_capabilities(self):
        result = preflight()
        self.assertEqual(set(result), {"pillow", "pdfplumber", "pypdf", "pdftoppm"})
        self.assertTrue(all(isinstance(value, bool) for value in result.values()))


@unittest.skipUnless(CAPABILITIES["pillow"], "Pillow is unavailable")
class ImageIngestionTests(IngestionTestCase):
    def image(self, name="source.png", size=(100, 60)):
        from PIL import Image
        path = self.root / name
        with Image.new("RGB", size, "white") as image:
            image.paste("red", (0, 0, size[0] // 2, size[1]))
            image.save(path)
        return path

    def test_only_selected_normalized_png_is_saved(self):
        from PIL import Image
        source = self.image()
        before = source.read_bytes()
        result = ingest(self.request(source={"path": str(source), "crop": [0, 0, 0.5, 1]}), self.output)
        artifact = Path(result.image_path)
        self.assertEqual([path.resolve() for path in self.output.iterdir()], [artifact])
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o700)
        self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(result.source.document_hash, hashlib.sha256(before).hexdigest())
        self.assertEqual(result.source.image_ref, "sha256:" + hashlib.sha256(artifact.read_bytes()).hexdigest())
        self.assertEqual(result.input_kind, "image")
        self.assertIsNone(result.source.text_span)
        with Image.open(artifact) as image:
            self.assertEqual(image.size, (50, 60))
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.getpixel((20, 20)), (255, 0, 0))
        self.assertEqual(result.transform["pixel_dimensions"], [100, 60])
        self.assertEqual(result.transform["crop_pixels"], [0, 0, 50, 60])

    def test_exif_orientation_is_applied_before_crop(self):
        from PIL import Image
        source = self.root / "oriented.jpg"
        with Image.new("RGB", (100, 60), "blue") as image:
            image.paste("red", (0, 0, 50, 60))
            exif = Image.Exif()
            exif[274] = 6
            exif[270] = "private metadata"
            image.save(source, exif=exif, quality=95)
        before = source.read_bytes()
        result = ingest(self.request(source={"path": str(source), "crop": [0, 0, 1, 0.5]}), self.output)
        self.assertEqual(result.transform["pixel_dimensions"], [60, 100])
        self.assertEqual(result.transform["original_pixel_dimensions"], [100, 60])
        self.assertEqual(result.transform["exif_orientation"], 6)
        with Image.open(result.image_path) as image:
            self.assertEqual(image.size, (60, 50))
            self.assertGreater(image.getpixel((25, 25))[0], 240)
            self.assertLess(image.getpixel((25, 25))[2], 20)
            self.assertFalse(image.getexif())
            self.assertNotIn("private metadata", str(image.info))
        self.assertEqual(source.read_bytes(), before)

    def test_transparent_pixels_are_composited_as_displayed(self):
        from PIL import Image
        source = self.root / "transparent.png"
        with Image.new("RGBA", (10, 10), (0, 0, 0, 0)) as image:
            image.save(source)
        result = ingest(self.request(source={"path": str(source)}), self.output)
        with Image.open(result.image_path) as image:
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))

    def test_crop_without_a_complete_pixel_is_rejected(self):
        source = self.image()
        self.assert_error("invalid_crop", self.request(source={"path": str(source), "crop": [0.001, 0, 0.002, 1]}))
        self.assertFalse(list(self.output.iterdir()))

    def test_dimensions_rejected_from_header_before_decoding(self):
        source = self.root / "huge.png"
        header = struct.pack(">IIBBBBB", 5000, 4001, 8, 2, 0, 0, 0)
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
        source.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IEND", b""))
        self.assert_error("image_too_large", self.request(source={"path": str(source)}))
        self.assertFalse(list(self.output.iterdir()))

    def test_damaged_image_and_disguised_unsupported_image_are_rejected(self):
        from PIL import Image
        source = self.root / "malicious.png"
        source.write_bytes(b"not an image; private-secret-content")
        error = self.assert_error("invalid_image", self.request(source={"path": str(source)}))
        self.assertNotIn("private-secret", error.message)
        self.assertNotIn(str(source), error.message)
        with Image.new("RGB", (10, 10)) as image:
            image.save(source, format="GIF")
        self.assert_error("unsupported_format", self.request(source={"path": str(source)}))


@unittest.skipUnless(CAPABILITIES["pdfplumber"] and CAPABILITIES["pypdf"], "Local PDF text dependencies are unavailable")
class UnmappedPDFTextTests(IngestionTestCase):
    def test_pdf_text_of_unmapped_glyph_codes_is_rejected(self):
        # Given: a PDF whose font lost its ToUnicode map, so pdfplumber reads (cid:N) codes instead of text
        import io

        try:
            import typst
        except ImportError:
            self.skipTest("typst is unavailable")
        from pypdf import PdfReader, PdfWriter
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(typst.compile(b"SELECTED x + 1 = 2"))))
        for page in writer.pages:
            for font in page["/Resources"].get_object().get("/Font", {}).values():
                font.get_object().pop("/ToUnicode", None)
        source = self.root / "unmapped.pdf"
        with source.open("wb") as handle:
            writer.write(handle)
        job = {"path": str(source), "kind": "pdf", "page": 1, "crop": [0, 0, 1, 1],
               "selected": str(self.root / "selected.png")}
        # When: the PDF worker reads the page (the renderer is never reached, so it need not be installed)
        with patch("ingestion.subprocess.run") as run, self.assertRaises(IngestionError) as caught:
            _pdf(job)
        # Then: the codes never become problem text
        self.assertEqual(caught.exception.code, "unreadable_pdf_text")
        run.assert_not_called()
        self.assertFalse((self.root / "selected.png").exists())


@unittest.skipUnless(all(CAPABILITIES.values()), "Local PDF dependencies are unavailable")
class PDFIngestionTests(IngestionTestCase):
    def pdf(self, name="source.pdf", pages=1, size=(400, 300)):
        from reportlab.pdfgen import canvas
        path = self.root / name
        document = canvas.Canvas(str(path), pagesize=size)
        for index in range(pages):
            document.drawString(30, size[1] - 50, f"SELECTED_PAGE_{index + 1} x + 1 = 2")
            document.drawString(size[0] * 0.65, size[1] - 50, f"OUTSIDE_SECRET_{index + 1}")
            document.showPage()
        document.save()
        return path

    def test_pdf_crop_text_cannot_leak_surrounding_problem(self):
        from PIL import Image
        source = self.pdf(pages=2)
        before = source.read_bytes()
        result = ingest(self.request(source={"path": str(source), "page": 2, "crop": [0, 0, 0.5, 1]}), self.output)
        self.assertIn("SELECTED_PAGE_2", result.text)
        self.assertNotIn("OUTSIDE", result.text)
        self.assertNotIn("SELECTED_PAGE_1", result.text)
        self.assertEqual(result.source.page, 2)
        self.assertEqual(result.source.text_span, [0, len(result.text)])
        self.assertEqual(result.source.document_hash, hashlib.sha256(before).hexdigest())
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(result.transform["page_size"], [400, 300])
        self.assertEqual(result.transform["crop_page"], [0, 0, 200, 300])
        self.assertEqual(result.transform["render_dpi"], 200)
        with Image.open(result.image_path) as image:
            self.assertEqual(image.size, tuple(result.transform["selected_pixel_dimensions"]))
            self.assertLess(image.width, result.transform["pixel_dimensions"][0])
        self.assertEqual(len(list(self.output.iterdir())), 1)

    def test_pdf_out_of_range_page_and_huge_render_dimensions_rejected(self):
        source = self.pdf()
        self.assert_error("invalid_page", self.request(source={"path": str(source), "page": 2}))
        huge = self.pdf("huge.pdf", size=(2000, 2000))
        self.assert_error("image_too_large", self.request(source={"path": str(huge), "page": 1}))
        self.assertFalse(list(self.output.iterdir()))

    def test_encrypted_and_damaged_pdfs_are_rejected(self):
        from pypdf import PdfReader, PdfWriter
        source = self.pdf()
        encrypted = self.root / "encrypted.pdf"
        writer = PdfWriter()
        writer.append_pages_from_reader(PdfReader(source))
        writer.encrypt("password")
        writer.write(encrypted)
        self.assert_error("encrypted_pdf", self.request(source={"path": str(encrypted), "page": 1}))
        source.write_bytes(b"%PDF-1.7\nprivate-secret-damaged-data\n%%EOF")
        error = self.assert_error("invalid_pdf", self.request(source={"path": str(source), "page": 1}))
        self.assertNotIn("private-secret", error.message)
        self.assertNotIn(str(source), error.message)

    def test_pdf_rotation_coordinates_match_displayed_page(self):
        from pypdf import PdfReader, PdfWriter
        source = self.pdf()
        writer = PdfWriter()
        writer.add_page(PdfReader(source).pages[0].rotate(90))
        rotated = self.root / "rotated.pdf"
        writer.write(rotated)
        result = ingest(self.request(source={"path": str(rotated), "page": 1, "crop": [0, 0, 1, 0.5]}), self.output)
        self.assertEqual(result.transform["page_size"], [300, 400])
        self.assertEqual(result.transform["pdf_rotation"], 90)
        self.assertIn("SELECTED_PAGE", result.text)
        self.assertNotIn("OUTSIDE", result.text)

    def test_scanned_pdf_keeps_readable_selected_image_with_no_fake_text(self):
        from PIL import Image, ImageDraw, ImageFont
        from reportlab.pdfgen import canvas
        scan = self.root / "scan.png"
        with Image.new("RGB", (640, 320), "white") as image:
            ImageDraw.Draw(image).text((40, 80), "SCANNED: x + 1 = 2", fill="black", font=ImageFont.load_default(size=36))
            image.save(scan)
        source = self.root / "scanned.pdf"
        document = canvas.Canvas(str(source), pagesize=(320, 160))
        document.drawImage(str(scan), 0, 0, width=320, height=160)
        document.save()
        result = ingest(self.request(source={"path": str(source), "page": 1}), self.output)
        self.assertEqual(result.text, "")
        self.assertIsNone(result.source.text_span)
        with Image.open(result.image_path) as image:
            self.assertGreater(image.width, 800)
            self.assertLessEqual(image.width * image.height, 20_000_000)
            self.assertEqual(image.getextrema()[0], (0, 255))

    def test_renderer_selects_only_one_page_and_handles_failure(self):
        source = self.pdf(pages=3)
        job = {"path": str(source), "kind": "pdf", "page": 2, "crop": [0, 0, 1, 1],
               "selected": str(self.root / "selected.png")}
        with (
            patch("ingestion.subprocess.run", return_value=Mock(returncode=1)) as run,
            self.assertRaises(IngestionError) as caught,
        ):
            _pdf(job)
        self.assertEqual(caught.exception.code, "invalid_pdf")
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("-f") + 1], "2")
        self.assertEqual(command[command.index("-l") + 1], "2")
        self.assertEqual(command[command.index("-r") + 1], "200")
        self.assertEqual(run.call_args.kwargs["timeout"], 30)

    def test_unavailable_renderer_is_a_typed_dependency_error(self):
        source = self.pdf()
        job = {"path": str(source), "kind": "pdf", "page": 1, "crop": [0, 0, 1, 1],
               "selected": str(self.root / "selected.png")}
        with patch("ingestion.shutil.which", return_value=None), self.assertRaises(IngestionError) as caught:
            _pdf(job)
        self.assertEqual(caught.exception.code, "dependency_missing")


if __name__ == "__main__":
    unittest.main()
