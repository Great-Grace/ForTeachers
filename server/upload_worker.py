"""The upload worker: the child process that opens an uploaded file with the PDF and image parsers.

`python -m server.upload_worker` reads one job as JSON on stdin and prints one JSON answer: the pages and problems
of a new upload, or the bands / regions of a stored PDF's pages. The parent side is server/uploads.py
(`extract_upload`, `source_bands`, `source_regions`); the page layout rules it applies live there too.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import sys

from server.models import APIError
from server.office import FAILED as OFFICE_FAILED
from server.uploads import (
    MARKER,
    UNREADABLE_SHARE,
    _column_layout,
    _numbered,
    _problem_content,
    _regions_from_lines,
    lost_math,
    page_bands,
    page_content,
    page_drawings,
    page_furniture,
    page_regions,
    regions,
    repeated_lines,
    second_form_pages,
    skeleton,
    unmapped_share,
    with_regions,
    without_furniture,
)


def _png(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _dimensions(width: float, height: float) -> None:
    if width <= 0 or height <= 0 or width * height > 20_000_000:
        raise APIError(413, "pixel_limit", "쪽 이미지가 너무 커요(쪽당 2,000만 화소 이하).")


# A 수능 original holds the 홀수형 and 짝수형 papers together: 40 pages, about 92 problems. Measured locally on two
# pilot papers joined (2026-11-08): 40 pages render and read in 6.2 s against the worker's 30 s, their page images
# total 6.5 MB against the 32 MB budget (the biggest page 0.31 MB), so 60 pages stay inside both.
MAX_PAGES = 60


def _process_hwpx(path: str, source_id: str) -> dict:
    """A HWPX file's problems and figures read from its XML (server.hwpx_import), or {"fallback": reason} when the
    XML gave nothing to make problems from and the parent should convert the file with LibreOffice instead."""
    from pathlib import Path

    from server import hwpx_import
    try:
        imported = hwpx_import.read_hwpx(Path(path).read_bytes(), source_id)
    except hwpx_import.Unreadable as error:
        return {"fallback": _reason(error)}
    return {"count": 1, "pages": [base64.b64encode(png).decode() for png in imported.figures],
            "problems": [p.model_dump(mode="json") for p in imported.problems]}


def _blank(image) -> bool:
    """A page with nothing drawn on it: every pixel (near) white."""
    return image.convert("L").getextrema()[0] >= 250


def _process(path: str, mime: str, images: bool = False, text_problems: bool = False):
    """Page images and problems. `images`: the PDF came from a 한글 or Word file, so every page waits to be read
    from its image instead of trusting the converter's text layer. `text_problems`: a text page whose layer kept
    its math makes its problems from that layer (before 2026-11-22; see extract_upload) instead of waiting too."""
    from PIL import Image, ImageOps
    pages, problems = [], []
    unreadable: str | None = None
    skipped_form: dict | None = None
    if mime == "application/pdf":
        import pdfplumber
        import pypdfium2
        from pypdf import PdfReader
        # Lenient: a wrong startxref or a stray object is repaired and reported (the worker collects pypdf's
        # warnings for the server log); what pypdf cannot repair still raises and is refused below.
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            raise APIError(422, "encrypted_pdf", "암호가 걸린 PDF는 올릴 수 없어요. 암호를 푼 뒤 올려 주세요.")
        count = len(reader.pages)
        if not 1 <= count <= MAX_PAGES:
            raise APIError(413, "page_limit", f"문제지는 1~{MAX_PAGES}쪽만 올릴 수 있어요.")
        with pdfplumber.open(path) as pdf:
            renderer = pypdfium2.PdfDocument(path)
            read, blank = [], []
            try:
                for index, page in enumerate(pdf.pages):
                    _dimensions(page.width * 2, page.height * 2)
                    rendered = renderer[index]
                    try:
                        bitmap = rendered.render(scale=2)
                        try:
                            with bitmap.to_pil() as image:
                                pages.append(_png(image))
                                blank.append(_blank(image))
                        finally:
                            bitmap.close()
                    finally:
                        rendered.close()
                    if not images:
                        read.append((*_column_layout(page), lost_math(page), page_drawings(page) if text_problems else []))
                    if sum(map(len, pages)) > 32 * 1024 * 1024:
                        raise APIError(413, "source_limit", "문항이나 쪽이 너무 많아요. 문제지를 나누어 올려 주세요.")
            finally:
                renderer.close()
        if images and all(blank):
            # LibreOffice can exit 0 with a PDF of empty pages when its Hancom filter read nothing of the file:
            # nothing would ever be read from those pages, so the file is refused like a failed conversion.
            raise APIError(422, "office_failed", OFFICE_FAILED)
        if images or unmapped_share(line for lines, *_ in read for line, _ in lines) >= UNREADABLE_SHARE:
            # A converted 한글/Word file, or a text layer of codes rather than text: every page waits to be read
            # from its image, as a scan does.
            problems = [problem for number in range(1, count + 1) for problem in regions("", number)]
            unreadable = "office" if images else "codes"
        else:
            repeated = repeated_lines([lines for lines, *_ in read])
            skipped_form = second_form_pages([[line for line, _ in lines] for lines, *_ in read])
            left_out = set(skipped_form["pages"]) if skipped_form else set()
            subject: str | None = None
            last_number: int | None = None
            for index, (lines, spans, heads, boxes, lost, drawings) in enumerate(read):
                if index + 1 in left_out:
                    continue
                furniture, tag = page_furniture(lines, spans, repeated, heads)
                content = page_content(boxes, spans, furniture, drawings) if text_problems else None
                numbers = [int(found.group(1)) for found in map(MARKER.match, (line for line, _ in lines))
                           if found and found.group(2).strip()]
                if numbers and last_number is not None and numbers[0] < last_number:
                    # Numbering starts over (the next elective, or a second paper in the same file such as the 수능
                    # original's 짝수형 after its 홀수형): the earlier section ends here unless this page names one.
                    subject = None
                last_number = numbers[-1] if numbers else last_number
                subject = tag or subject
                lines, spans, heads = without_furniture(lines, spans, heads, furniture)
                if not any(line.strip() for line, _ in lines):
                    # A page with no text layer (a scanned page, alone or inside a printed PDF) is a placeholder with
                    # no band, so the screen offers to read it from its image like any scan; a page that held only
                    # furniture (a cover) makes nothing.
                    if not furniture:
                        problems.extend(regions("", index + 1))
                        unreadable = unreadable or "scan"
                elif lost and text_problems:
                    # The text layer dropped this page's math: the page waits for its image too, keeping the
                    # section its header names and the problem numbers and choice counts the layer still shows.
                    problems.extend(skeleton(lines, heads, index + 1, subject))
                    unreadable = "math"
                elif count > 1 and len(lines) <= 3 and not any(_numbered(line) or _problem_content(line)
                                                               for line, _ in lines):
                    # A cover page of a multi-page paper: a title or two, no problem number, no question. A page
                    # with choices, a 보기 item or a condition is the end of the previous page's problem.
                    continue
                elif text_problems:
                    # After a problem made from text, what comes before this page's first number ends that problem.
                    carry: list[str] | None = [] if problems and problems[-1].text.strip() else None
                    found = with_regions(_regions_from_lines(lines, heads, index + 1, carry), lines, spans, heads, content)
                    if carry:
                        last = problems[-1]
                        problems[-1] = last.model_copy(update={"text": "\n".join([last.text, *carry])})
                    problems.extend(p.model_copy(update={"subject": subject}) for p in found)
                else:
                    # Every page with text is read from its image (2026-11-22). A text layer cannot be trusted to
                    # hold a problem's words: an HWP export loses its math, a school paper's font maps glyphs to
                    # the wrong letters with no (cid) sign, numbers print as endnote marks, and answer keys and
                    # solutions follow the problems; each rule that tried to tell these apart missed the next file
                    # (내신 QA: 4 of 6 papers broke on the text path, all 31 problem pages read right from their
                    # images). The layer keeps what it shows reliably: the section a header names, the pages of a
                    # second 수능 form, and the printed numbers and choice counts as a hint to the reader
                    # (page_transcription.check_transcription believes the reader when the two disagree).
                    problems.extend(skeleton(lines, heads, index + 1, subject))
                    unreadable = "math" if lost or unreadable == "math" else (unreadable or "layer")
                if len(problems) > 100:
                    raise APIError(413, "source_limit", "문항이나 쪽이 너무 많아요. 문제지를 나누어 올려 주세요.")
    else:
        with Image.open(path) as image:
            expected = "PNG" if mime == "image/png" else "JPEG"
            if image.format != expected or getattr(image, "n_frames", 1) != 1:
                raise APIError(422, "invalid_image", "이미지 파일을 확인해 주세요(PNG·JPG 한 장).")
            _dimensions(*image.size)
            image.load()
            with ImageOps.exif_transpose(image) as oriented, oriented.convert("RGB") as clean:
                clean.info.clear()
                pages.append(_png(clean))
        count = 1
        problems = regions("", 1)
        unreadable = "scan"
    return {"count": count, "pages": [base64.b64encode(p).decode() for p in pages],
            "problems": [p.model_dump(mode="json") for p in problems], "unreadable": unreadable,
            "skipped_form": skipped_form}


MAX_NOTES = 12


def _bands_of(path: str, pages: list[int]) -> dict[str, dict[str, list[float]]]:
    """`page_bands` of the stored PDF's pages, as the worker reports them (JSON keys are strings)."""
    import pdfplumber
    out: dict[str, dict[str, list[float]]] = {}
    with pdfplumber.open(path) as pdf:
        for number in pages:
            if 1 <= number <= len(pdf.pages):
                bands = page_bands(pdf.pages[number - 1])
                if bands:
                    out[str(number)] = {str(problem): list(band) for problem, band in bands.items()}
    return out


def _regions_of(path: str, pages: list[int]) -> dict[str, dict]:
    """`page_regions` of the stored PDF's pages, as the worker reports them (JSON keys are strings)."""
    import pdfplumber
    out: dict[str, dict] = {}
    with pdfplumber.open(path) as pdf:
        for number in pages:
            if 1 <= number <= len(pdf.pages):
                text, bands = page_regions(pdf.pages[number - 1])
                out[str(number)] = {"text": text, "bands": {str(problem): list(band) for problem, band in bands.items()}}
    return out


class _Notes(logging.Handler):
    """The parsers' own warnings (pypdf's repairs, pdfminer's complaints), kept for the parent's log."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.lines: list[str] = []
        self.dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        if len(self.lines) >= MAX_NOTES:
            self.dropped += 1
            return
        self.lines.append(f"{record.name}: {record.getMessage()}"[:200])

    def notes(self) -> list[str]:
        return [*self.lines, f"+{self.dropped} more"] if self.dropped else list(self.lines)


def _reason(error: BaseException) -> str:
    """The exception's type and message, with any bytes literal (a slice of the file) blanked out."""
    message = re.sub(r"""b(['"]).*?\1""", "b'…'", str(error).replace("\n", " "))
    return f"{type(error).__name__}: {message}"[:200].rstrip(": ")


def _worker() -> None:
    import resource
    import warnings
    resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))
    warnings.simplefilter("error")
    notes = _Notes()
    logging.getLogger().addHandler(notes)
    logging.getLogger().setLevel(logging.WARNING)
    try:
        job = json.load(sys.stdin)
        result: dict[str, object]
        if job.get("bands"):
            result = {"bands": _bands_of(job["path"], [int(page) for page in job["bands"]])}
        elif job.get("hwpx"):
            result = _process_hwpx(job["path"], str(job["hwpx"]))
        elif job.get("regions"):
            result = {"regions": _regions_of(job["path"], [int(page) for page in job["regions"]])}
        else:
            result = _process(job["path"], job["mime"], bool(job.get("images")), bool(job.get("text_problems")))
    except APIError as error:
        result = {"status": error.status, "error": error.code, "message": error.message}
    except ImportError as error:
        result = {"status": 503, "error": "extraction_unavailable", "message": "서버에 파일을 읽는 도구가 설치되지 않았어요. 운영자에게 알려 주세요.",
                  "reason": _reason(error)}
    except Exception as error:  # noqa: BLE001
        # Parser boundary deliberately converts all decoder failures to safe errors; the reason travels to the parent's
        # log (stderr is closed), never to the teacher.
        result = {"status": 422, "error": "invalid_source", "message": "파일이 손상됐거나 너무 커서 읽지 못했어요. 다른 파일로 다시 올려 주세요.",
                  "reason": _reason(error)}
    if notes.notes():
        result["notes"] = notes.notes()
    print(json.dumps(result))


if __name__ == "__main__":
    _worker()
