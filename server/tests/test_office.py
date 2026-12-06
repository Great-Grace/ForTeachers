"""한글·Word uploads (server/office.py): recognizing the formats, the sandbox around the renderer, and an upload that
becomes page images waiting to be read. Conversion tests run where LibreOffice and the prepared profile exist
(python -m server.office prepare); detection and the unavailable path run everywhere."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from server import office
from server.models import APIError
from server.uploads import extract_upload


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _ole(*streams: str) -> bytes:
    """A compound-file header followed by directory names, as HWP and DOC files carry them."""
    return office.OLE + b"\x00" * 504 + b"".join(name.encode("utf-16-le") + b"\x00\x00" for name in streams)


class OfficeKindTests(unittest.TestCase):
    def test_each_format_is_recognized_by_its_content(self):
        self.assertEqual(office.office_kind(_ole("FileHeader", "\x05HwpSummaryInformation", "BodyText")), "hwp")
        self.assertEqual(office.office_kind(_ole("WordDocument", "1Table")), "doc")
        self.assertEqual(office.office_kind(_zip({"mimetype": b"application/hwp+zip", "Contents/section0.xml": b"<x/>"})),
                         "hwpx")
        self.assertEqual(office.office_kind(office.minimal_docx(["1. 다음 값을 구하시오."])), "docx")

    def test_other_files_are_not_office_documents(self):
        self.assertIsNone(office.office_kind(b"%PDF-1.7\n"))
        self.assertIsNone(office.office_kind(b"\x89PNG\r\n\x1a\n"))
        self.assertIsNone(office.office_kind(_ole("Workbook")))  # an old Excel file
        self.assertIsNone(office.office_kind(_zip({"mimetype": b"application/epub+zip"})))
        self.assertIsNone(office.office_kind(b"PK\x03\x04 not really a zip"))

    def test_an_iphone_photo_is_heic(self):
        self.assertTrue(office.is_heic(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"))
        self.assertTrue(office.is_heic(b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00"))
        self.assertFalse(office.is_heic(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00"))  # a video
        self.assertFalse(office.is_heic(b"\xff\xd8\xff\xe0"))

    def test_without_the_prepared_profile_an_office_upload_asks_for_a_pdf(self):
        with tempfile.TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"FORTEACHERS_OFFICE_PROFILE": empty}), \
                self.assertRaises(APIError) as raised:
            extract_upload(office.minimal_docx(["1. 문제"]), "application/octet-stream", "학습지.docx")
        self.assertEqual((raised.exception.status, raised.exception.code), (503, "office_unavailable"))
        self.assertIn("PDF로 저장", raised.exception.message)

    def test_an_unknown_file_names_the_formats_the_upload_takes(self):
        with self.assertRaises(APIError) as raised:
            extract_upload(b"GIF89a....", "image/gif", "photo.gif")
        self.assertEqual(raised.exception.code, "unsupported_source")
        self.assertIn("한글(HWP·HWPX)", raised.exception.message)


def _footer_page_number_hwpx() -> bytes:
    """A HWPX whose footer holds python-hwpx's page field plus positioned page control, as ForTeachers' own HWPX
    exports did before 2026-11-07; LibreOffice crashed opening it."""
    from hwpx import HwpxDocument

    document = HwpxDocument.new()
    document.page.set_footer(content=[{"align": "RIGHT", "children": [
        {"type": "run", "text": "ForTeachers"},
        {"type": "page_number", "page_number": "page", "position": "BOTTOM_RIGHT"}]}], page_type="ODD")
    document.add_paragraph("1. 다음 값을 구하시오.")
    return document.to_bytes()


class HeaderFooterPageControlTests(unittest.TestCase):
    def test_a_page_control_in_a_footer_is_dropped_and_everything_else_kept(self):
        # Given
        original = _footer_page_number_hwpx()
        # When
        cleaned = office.without_header_footer_page_controls(original)
        # Then: the footer keeps its text and page field, loses only the positioned control
        before, after = zipfile.ZipFile(io.BytesIO(original)), zipfile.ZipFile(io.BytesIO(cleaned))
        section = after.read("Contents/section0.xml").decode()
        self.assertIn("<hp:pageNum", before.read("Contents/section0.xml").decode())
        self.assertNotIn("<hp:pageNum", section)
        self.assertIn('numType="PAGE"', section)
        self.assertIn("ForTeachers", section)
        # And: the package is the same otherwise, mimetype first and stored as HWPX requires
        self.assertEqual(after.namelist(), before.namelist())
        self.assertEqual(after.infolist()[0].filename, "mimetype")
        self.assertEqual(after.infolist()[0].compress_type, before.infolist()[0].compress_type)
        for name in before.namelist():
            if name != "Contents/section0.xml":
                self.assertEqual(after.read(name), before.read(name), name)
        self.assertEqual(office.office_kind(cleaned), "hwpx")

    def test_a_package_without_one_is_passed_through_unchanged(self):
        package = _zip({"mimetype": b"application/hwp+zip",
                        "Contents/section0.xml": b'<hs:sec><hp:p><hp:run><hp:ctrl><hp:pageNum pos="BOTTOM_CENTER"/>'
                                                 b"</hp:ctrl></hp:run></hp:p></hs:sec>"})
        self.assertIs(office.without_header_footer_page_controls(package), package)  # a body page control stays
        self.assertEqual(office.without_header_footer_page_controls(b"PK\x03\x04 broken"), b"PK\x03\x04 broken")


class BlankConversionTests(unittest.TestCase):
    def test_a_converted_file_whose_pages_are_all_blank_is_refused(self):
        """LibreOffice can exit 0 with empty pages when its Hancom filter read nothing: nothing would be read from
        them, so the upload says the file could not be opened instead of offering blank pages to read."""
        from pypdf import PdfWriter

        from server import upload_worker

        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "blank.pdf"
            with path.open("wb") as out:
                writer.write(out)
            with self.assertRaises(APIError) as raised:
                upload_worker._process(str(path), "application/pdf", images=True)
            # The same PDF uploaded as a PDF (a scan's blank page) is still a page waiting to be read
            self.assertEqual(upload_worker._process(str(path), "application/pdf")["count"], 1)
        self.assertEqual((raised.exception.status, raised.exception.code), (422, "office_failed"))
        self.assertIn("PDF로 저장", raised.exception.message)


@unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file(), "macOS sandbox-exec")
class SandboxTests(unittest.TestCase):
    """The renderer cannot read the users' folders outside its work folder, so a document that links a local file
    (the server's env, the database) cannot pull it into the PDF."""

    def test_the_work_folder_is_readable_and_the_rest_of_home_is_not(self):
        work = Path(tempfile.mkdtemp()).resolve()
        elsewhere = Path(tempfile.mkdtemp(dir=Path.home())).resolve()
        try:
            (work / "inside.txt").write_text("inside")
            (elsewhere / "secret.txt").write_text("secret")

            def cat(path: Path) -> subprocess.CompletedProcess[bytes]:
                return subprocess.run(office._sandboxed(["/bin/cat", str(path)], work), capture_output=True, cwd=work,
                                      check=False)
            self.assertEqual(cat(work / "inside.txt").stdout, b"inside")
            denied = cat(elsewhere / "secret.txt")
            self.assertNotEqual(denied.returncode, 0)
            self.assertNotIn(b"secret", denied.stdout)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(elsewhere, ignore_errors=True)

    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/sips").is_file(), "macOS sips")
    def test_a_work_folder_under_the_home_folder_still_converts(self):
        # An agent or a launchd job may set TMPDIR under /Users; sips stats every folder above its input.
        from PIL import Image
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            png = Path(temporary) / "page.png"
            Image.new("RGB", (40, 30), "white").save(png)
            heic = subprocess.run(["/usr/bin/sips", "-s", "format", "heic", str(png), "--out",
                                   str(Path(temporary) / "page.heic")], capture_output=True, check=False)
            self.assertEqual(heic.returncode, 0)
            original = tempfile.tempdir
            tempfile.tempdir = temporary
            try:
                converted = office.heic_to_png((Path(temporary) / "page.heic").read_bytes())
            finally:
                tempfile.tempdir = original
            self.assertTrue(converted.startswith(b"\x89PNG\r\n\x1a\n"))


@unittest.skipUnless(office.office_ready(), "LibreOffice and the prepared profile (python -m server.office prepare)")
class ConversionTests(unittest.TestCase):
    def test_a_word_worksheet_becomes_pages_waiting_to_be_read_with_its_hangul_drawn(self):
        import pdfplumber

        # Given: a Word worksheet the browser sends without a type
        data = office.minimal_docx(["1. 다음 이차방정식의 두 근의 합을 구하시오.", "2. 다음 함수의 최솟값을 구하시오."])
        # When
        upload = extract_upload(data, "application/octet-stream", "1학기 중간 대비.docx")
        # Then: the kept source is the PDF LibreOffice drew, under the teacher's file name
        self.assertEqual((upload.kind, upload.mime, upload.name), ("pdf", "application/pdf", "1학기 중간 대비.docx"))
        self.assertTrue(upload.original.startswith(b"%PDF-"))
        self.assertEqual(len(upload.pages), upload.page_count)
        self.assertTrue(all(page.startswith(b"\x89PNG") for page in upload.pages))
        # And: every page waits to be read from its image (no text, no band), so the screen offers to read it
        self.assertTrue(upload.problems)
        self.assertTrue(all(p.text == "" and p.crop is None for p in upload.problems))
        # And: the Korean was drawn with a Hangul font (headless LibreOffice once left every Korean letter blank)
        with pdfplumber.open(io.BytesIO(upload.original)) as pdf:
            drawn = pdf.pages[0].extract_text() or ""
            fonts = {char["fontname"].split("+")[-1] for char in pdf.pages[0].chars if "가" <= char["text"] <= "힣"}
        self.assertIn("이차방정식", drawn)
        self.assertTrue(fonts, "no Hangul glyphs in the PDF")

    def test_a_damaged_hancom_file_is_refused_with_a_way_forward(self):
        damaged = _zip({"mimetype": b"application/hwp+zip", "Contents/section0.xml": b"not xml"})
        with self.assertRaises(APIError) as raised:
            extract_upload(damaged, "application/octet-stream", "깨진 파일.hwpx")
        self.assertEqual(raised.exception.status, 422)
        self.assertIn("PDF로 저장", raised.exception.message)

    def test_the_converter_still_draws_a_hwpx_exported_by_forteachers(self):
        """An upload reads our HWPX from its XML (server/test_hwpx_import.py); the converter stays the way back for a
        HWPX the XML reading cannot use, so it must still open our own files."""
        from server.hwpx_export import build_hwpx
        from server.tests.test_docx_export import golden_worksheet

        # Given: today's export, and one exported before its footer page control was dropped
        for name, data in (("해설지-교사용.hwpx", build_hwpx(golden_worksheet(), "teacher")),
                           ("예전 해설지.hwpx", _footer_page_number_hwpx())):
            with self.subTest(name):
                # When
                pdf = office.office_to_pdf(data, "hwpx")
                # Then
                self.assertTrue(pdf.startswith(b"%PDF-"))


def _heic_encoder(png: Path, heic: Path) -> list[str] | None:
    """A command that writes a test HEIC: macOS's sips, or libheif's heif-enc (with its x265 plugin) on Linux."""
    if sys.platform == "darwin" and Path("/usr/bin/sips").is_file():
        return ["/usr/bin/sips", "-s", "format", "heic", str(png), "--out", str(heic)]
    encoder = shutil.which("heif-enc")
    return [encoder, "-o", str(heic), str(png)] if encoder else None


@unittest.skipUnless(_heic_encoder(Path("a.png"), Path("a.heic")) and office.heic_decoder(Path("a"), Path("b")),
                     "a HEIC encoder (sips, heif-enc) and decoder (sips, heif-dec)")
class HeicTests(unittest.TestCase):
    def test_an_iphone_photo_becomes_one_page_waiting_to_be_read(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as temporary:
            png, heic = Path(temporary) / "page.png", Path(temporary) / "page.heic"
            Image.new("RGB", (800, 1000), "white").save(png)
            made = subprocess.run(_heic_encoder(png, heic) or [], capture_output=True, check=False)
            if made.returncode or not heic.is_file():
                self.skipTest("this machine cannot write HEIC")
            upload = extract_upload(heic.read_bytes(), "image/heic", "IMG_0001.HEIC")
        self.assertEqual((upload.kind, upload.page_count), ("image", 1))
        self.assertEqual([(p.page, p.text, p.crop) for p in upload.problems], [(1, "", None)])

if __name__ == "__main__":
    unittest.main()
