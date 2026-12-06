"""Local, bounded ingestion of one selected problem region.

Coordinates start at the top left of the displayed page, after PDF rotation or
EXIF orientation. Parsers run in a disposable worker; only its selected PNG is
copied into the private artifact directory.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import uuid
import warnings
from pathlib import Path

from contracts import ContractError, GenerationRequest, IngestedProblem, SourceRef

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_TEXT_CHARACTERS = 20_000
PROCESS_TIMEOUT_SECONDS = 30
PDF_DPI = 200
_FORMATS = {".pdf": "pdf", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}
_UNMAPPED_GLYPH = re.compile(r"\(cid:\d+\)")
# Same rule as server/uploads.py: at 5% (cid:N) glyphs or more the text layer is codes, not the problem's text.
UNREADABLE_SHARE = 0.05


def unmapped_share(text: str) -> float:
    """Share of glyphs pdfplumber could not map to Unicode (written as (cid:N), from fonts without ToUnicode)."""
    unmapped = len(_UNMAPPED_GLYPH.findall(text))
    other = len(re.sub(r"\s", "", _UNMAPPED_GLYPH.sub("", text)))
    return unmapped / (unmapped + other) if unmapped else 0.0


class IngestionError(ValueError):
    """A safe error suitable for returning across the harness boundary."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def preflight() -> dict[str, bool]:
    """Report local capabilities without importing a parser or making calls."""
    available = {}
    for label, module in (("pillow", "PIL"), ("pdfplumber", "pdfplumber"), ("pypdf", "pypdf")):
        try:
            available[label] = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError, AttributeError):
            available[label] = False
    available["pdftoppm"] = shutil.which("pdftoppm") is not None
    return available


def _crop(value: object) -> list[float]:
    if (not isinstance(value, (list, tuple)) or len(value) != 4 or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value)):
        raise IngestionError("invalid_crop", "Crop must be a normalized top-left rectangle within the page.")
    try:
        crop = [float(v) for v in value]
    except OverflowError:
        raise IngestionError("invalid_crop", "Crop must be a normalized top-left rectangle within the page.") from None
    if any(not math.isfinite(v) for v in crop) or not (0 <= crop[0] < crop[2] <= 1 and 0 <= crop[1] < crop[3] <= 1):
        raise IngestionError("invalid_crop", "Crop must be a normalized top-left rectangle within the page.")
    return crop


def _read_source(path: Path) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise IngestionError("invalid_source", "Source must be a regular local file.")
            if info.st_size > MAX_FILE_BYTES:
                raise IngestionError("file_too_large", "Source exceeds the 20 MiB file limit.")
        except BaseException:
            os.close(descriptor)
            raise
        with os.fdopen(descriptor, "rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
    except IngestionError:
        raise
    except (OSError, ValueError):
        raise IngestionError("source_unreadable", "The local source file cannot be read.") from None
    if len(data) > MAX_FILE_BYTES:
        raise IngestionError("file_too_large", "Source exceeds the 20 MiB file limit.")
    return data


def _run_worker(job: dict) -> dict:
    # Exclude credentials from the parser's environment. Package resolution
    # still uses the current interpreter (including an activated virtualenv).
    repo_root = str(Path(__file__).resolve().parents[1])
    package_dir = str(Path(__file__).resolve().parent)
    pythonpath = os.environ.get("PYTHONPATH", "")
    full_pythonpath = f"{repo_root}{os.pathsep}{package_dir}" + (f"{os.pathsep}{pythonpath}" if pythonpath else "")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": full_pythonpath,
    }
    try:
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env=env, start_new_session=True,
        )
    except OSError:
        raise IngestionError("dependency_missing", "The local ingestion worker is unavailable.") from None
    try:
        stdout, _ = process.communicate(json.dumps(job), timeout=PROCESS_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise IngestionError("processing_timeout", "Source processing exceeded the 30 second limit.") from None
    if process.returncode != 0:
        raise IngestionError("processing_failed", "Source processing failed or exceeded its resource limit.")
    try:
        result = json.loads(stdout)
        if not isinstance(result, dict):
            raise ValueError  # noqa: TRY004 - caught below in except (ValueError, KeyError, TypeError)
        if "error" in result:
            error = result["error"]
            raise IngestionError(error["code"], error["message"])
        if not isinstance(result["text"], str) or not isinstance(result["transform"], dict):
            raise ValueError  # noqa: TRY004 - caught below in except (ValueError, KeyError, TypeError)
        return result
    except IngestionError:
        raise
    except (ValueError, KeyError, TypeError):
        raise IngestionError("processing_failed", "The ingestion worker returned an invalid result.") from None


def ingest(request: GenerationRequest, output_dir: Path) -> IngestedProblem:
    """Ingest text or a local selected PDF/image; catalog resolution is upstream."""
    try:
        request.validate()
    except (ContractError, AttributeError, TypeError):
        raise IngestionError("invalid_request", "The problem input request is invalid.") from None
    if request.catalog_id is not None:
        raise IngestionError("catalog_unresolved", "Resolve the catalog problem before local ingestion.")
    if request.text is not None:
        try:
            encoded_text = request.text.encode("utf-8")
        except UnicodeError:
            raise IngestionError("invalid_request", "Problem text must be valid UTF-8 text.") from None
        return IngestedProblem(
            text=request.text,
            source=SourceRef(hashlib.sha256(encoded_text).hexdigest(), text_span=[0, len(request.text)]),
            input_kind="text", transform={"text_encoding": "utf-8", "text_span_basis": "source_text"},
        )
    source = request.source
    if not isinstance(source, dict) or set(source) - {"path", "page", "crop"}:
        raise IngestionError("invalid_source", "Source must contain a local path, page, and optional crop.")
    raw_path = source.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip() or len(raw_path) > 4096 or "\x00" in raw_path or "://" in raw_path:
        raise IngestionError("invalid_source", "Source must specify a local file path.")
    try:
        path = Path(raw_path).expanduser()
    except (RuntimeError, ValueError):
        raise IngestionError("invalid_source", "Source must specify a resolvable local file path.") from None
    kind = _FORMATS.get(path.suffix.lower())
    if kind is None:
        raise IngestionError("unsupported_format", "Only PDF, PNG, and JPEG sources are supported.")
    crop = _crop(source.get("crop", [0, 0, 1, 1]))
    if kind == "pdf" and "page" not in source:
        raise IngestionError("page_required", "A PDF source requires an explicit one-based page.")
    page = source.get("page", 1)
    if isinstance(page, bool) or not isinstance(page, int) or page < 1 or kind != "pdf" and page != 1:
        raise IngestionError("invalid_page", "The selected one-based page is invalid.")
    data = _read_source(path)
    capabilities = preflight()
    needed = ["pillow"] + (["pypdf", "pdfplumber", "pdftoppm"] if kind == "pdf" else [])
    if any(not capabilities[name] for name in needed):
        raise IngestionError("dependency_missing", "Required local PDF/image dependencies are unavailable.")
    document_hash = hashlib.sha256(data).hexdigest()
    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        if not output_dir.is_dir() or output_dir.is_symlink():
            raise OSError
        output_dir.chmod(0o700)
        with tempfile.TemporaryDirectory(prefix="problem-ingest-") as temp:
            work = Path(temp)
            snapshot = work / ("source" + path.suffix.lower())
            snapshot.write_bytes(data)
            snapshot.chmod(0o600)
            selected = work / "selected.png"
            result = _run_worker({"path": str(snapshot), "kind": kind, "page": page,
                                  "crop": crop, "selected": str(selected)})
            image_hash = hashlib.sha256(selected.read_bytes()).hexdigest()
            artifact = output_dir / f"selected-{uuid.uuid4().hex}.png"
            try:
                with artifact.open("xb") as destination, selected.open("rb") as origin:
                    artifact.chmod(0o600)
                    shutil.copyfileobj(origin, destination)
            except OSError:
                artifact.unlink(missing_ok=True)
                raise
    except IngestionError:
        raise
    except OSError:
        raise IngestionError("artifact_unwritable", "The private selected-image artifact cannot be saved.") from None
    text = result["text"]
    return IngestedProblem(
        text=text, source=SourceRef(document_hash, page, crop,
                                    [0, len(text)] if text else None, "sha256:" + image_hash),
        image_path=str(artifact.resolve()), input_kind="pdf" if kind == "pdf" else "image",
        transform=result["transform"],
    )


def _resource_limits() -> None:
    import resource
    for name, limit in (("RLIMIT_CPU", PROCESS_TIMEOUT_SECONDS), ("RLIMIT_AS", 1024 * 1024 * 1024),
                        ("RLIMIT_FSIZE", 128 * 1024 * 1024), ("RLIMIT_NOFILE", 64)):
        if hasattr(resource, name):
            try:
                resource.setrlimit(getattr(resource, name), (limit, limit))
            except (OSError, ValueError):
                # Darwin exposes RLIMIT_AS but does not support setting it.
                # CPU, file-size, timeout, and decoded-dimension limits remain.
                if name != "RLIMIT_AS":
                    raise


def _dimensions(width: float, height: float) -> None:
    if not math.isfinite(width) or not math.isfinite(height) or width <= 0 or height <= 0:
        raise IngestionError("invalid_dimensions", "Source dimensions are invalid.")
    if math.ceil(width) * math.ceil(height) > MAX_IMAGE_PIXELS:
        raise IngestionError("image_too_large", "Decoded source exceeds the 20 megapixel limit.")


def _pixel_box(crop: list[float], width: int, height: int) -> tuple[int, int, int, int]:
    box = (math.ceil(crop[0] * width), math.ceil(crop[1] * height),
           math.floor(crop[2] * width), math.floor(crop[3] * height))
    if box[2] <= box[0] or box[3] <= box[1]:
        raise IngestionError("invalid_crop", "The selected crop contains no complete image pixels.")
    return box


def _save_crop(image, crop: list[float], selected: Path) -> tuple[list[int], list[int]]:
    from PIL import Image
    box = _pixel_box(crop, *image.size)
    with image.crop(box) as region:
        # Strip EXIF, comments, text chunks, and color-profile metadata.
        clean = Image.new("RGB", region.size, "white")
        with region.convert("RGBA") as rgba:
            clean.paste(rgba, mask=rgba.getchannel("A"))
        clean.info.clear()
        clean.save(selected, format="PNG")
        size = list(clean.size)
        clean.close()
    selected.chmod(0o600)
    return list(box), size


def _image(job: dict) -> dict:
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(job["path"]) as original:
                if original.format != job["kind"].upper():
                    raise IngestionError("unsupported_format", "The source contents do not match a supported image format.")
                _dimensions(*original.size)
                original_size = list(original.size)
                orientation = original.getexif().get(274, 1)
                original.load()
                with ImageOps.exif_transpose(original) as displayed:
                    _dimensions(*displayed.size)
                    box, selected_size = _save_crop(displayed, job["crop"], Path(job["selected"]))
                    displayed_size = list(displayed.size)
        return {"text": "", "transform": {
            "page_size": displayed_size, "page_size_units": "pixels", "pixel_dimensions": displayed_size,
            "original_pixel_dimensions": original_size, "selected_pixel_dimensions": selected_size,
            "crop_normalized": job["crop"], "crop_pixels": box, "exif_orientation": orientation,
            "coordinate_origin": "top-left-after-orientation", "text_span_basis": "selected_text",
        }}
    except IngestionError:
        raise
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise IngestionError("image_too_large", "Decoded source exceeds the 20 megapixel limit.") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise IngestionError("invalid_image", "The source image is damaged or cannot be decoded.") from None


def _pdf(job: dict) -> dict:
    import pdfplumber
    from PIL import Image
    from pypdf import PdfReader
    path = Path(job["path"])
    try:
        if not path.read_bytes().startswith(b"%PDF-"):
            raise IngestionError("invalid_pdf", "The PDF source is damaged or cannot be decoded.")
        reader = PdfReader(path, strict=True)
        if reader.is_encrypted:
            raise IngestionError("encrypted_pdf", "Encrypted PDFs are not supported.")
        if job["page"] > len(reader.pages):
            raise IngestionError("invalid_page", "The selected page is outside this PDF.")
        rotation = reader.pages[job["page"] - 1].rotation
        if rotation % 90:
            raise IngestionError("invalid_pdf", "The PDF page has invalid rotation.")
        with pdfplumber.open(path) as pdf:
            page = pdf.pages[job["page"] - 1]
            width, height = page.width, page.height
            _dimensions(width * PDF_DPI / 72, height * PDF_DPI / 72)
            origin_x, origin_y = page.bbox[:2]
            crop = job["crop"]
            bbox = (origin_x + crop[0] * width, origin_y + crop[1] * height,
                    origin_x + crop[2] * width, origin_y + crop[3] * height)
            # within_bbox is pdfplumber's strict crop: partially intersecting
            # glyphs are excluded so surrounding text cannot leak into input.
            text = page.within_bbox(bbox, strict=True).extract_text() or ""
            if len(text) > MAX_TEXT_CHARACTERS:
                raise IngestionError("text_too_large", "Selected PDF text exceeds the input limit.")
            if unmapped_share(text) >= UNREADABLE_SHARE:
                raise IngestionError("unreadable_pdf_text",
                                     "The PDF's fonts have no Unicode map, so its text layer is glyph codes; "
                                     "transcribe the page image instead.")
        rendered = path.parent / "rendered"
        executable = shutil.which("pdftoppm")
        if executable is None:
            raise IngestionError("dependency_missing", "The local PDF renderer is unavailable.")
        try:
            completed = subprocess.run(
                [executable, "-f", str(job["page"]), "-l", str(job["page"]), "-r", str(PDF_DPI),
                 "-singlefile", "-png", str(path), str(rendered)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=PROCESS_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise IngestionError("processing_timeout", "PDF rendering exceeded the 30 second limit.") from None
        except OSError:
            raise IngestionError("dependency_missing", "The local PDF renderer is unavailable.") from None
        if completed.returncode != 0:
            raise IngestionError("invalid_pdf", "The PDF source cannot be rendered.")
        rendered_png = rendered.with_suffix(".png")
        try:
            with Image.open(rendered_png) as image:
                _dimensions(*image.size)
                pixel_dimensions = list(image.size)
                box, selected_size = _save_crop(image, job["crop"], Path(job["selected"]))
        finally:
            rendered_png.unlink(missing_ok=True)
        return {"text": text, "transform": {
            "page_size": [width, height], "page_size_units": "points", "pixel_dimensions": pixel_dimensions,
            "selected_pixel_dimensions": selected_size, "crop_normalized": crop, "crop_page": list(bbox),
            "crop_pixels": box, "pdf_rotation": rotation % 360, "render_dpi": PDF_DPI,
            "coordinate_origin": "top-left-after-orientation", "text_span_basis": "selected_text",
        }}
    except IngestionError:
        raise
    except Exception:  # noqa: BLE001 - pdf decoders raise library-specific exceptions on damaged PDFs
        raise IngestionError("invalid_pdf", "The PDF source is damaged or cannot be decoded.") from None


def _worker() -> None:
    try:
        _resource_limits()
        job = json.load(sys.stdin)
        result = _pdf(job) if job["kind"] == "pdf" else _image(job)
    except ImportError:
        result = {"error": {"code": "dependency_missing", "message": "Required local PDF/image dependencies are unavailable."}}
    except IngestionError as error:
        result = {"error": {"code": error.code, "message": error.message}}
    except (MemoryError, OSError):
        result = {"error": {"code": "processing_failed", "message": "Source processing failed or exceeded its resource limit."}}
    except Exception:  # noqa: BLE001 - subprocess boundary catching unexpected worker exceptions
        result = {"error": {"code": "processing_failed", "message": "Source processing failed safely."}}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    _worker()
