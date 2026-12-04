"""Figures cropped from an uploaded page, brought down to print resolution before Typst compiles the PDF.

Typst's PDF writer decodes a PNG to raw pixels and deflates them again, while it passes a JPEG through as it is.
A scanned page keeps every pixel of the scan, so a sheet of 23 problems with scan-sized crops (2400 x 1800 each)
made a 205 MB PDF and a 1.6 GB compile child (measured 2026-11-24), past what the server's limits allow. A figure
prints at most a column wide, so it needs no more pixels than PRINT_DPI over its printed size: larger crops are
scaled down, transparency goes onto white, a crop with no colour in it becomes greyscale, and the result is a JPEG
unless the PNG is not much bigger (a clean crop of a text PDF: flat white and black lines, which JPEG would blur).
"""

from __future__ import annotations

import io

from PIL import Image, ImageChops

PRINT_DPI = 200
JPEG_QUALITY = 80
# A crop counts as grey when no pixel's channels differ by more than this (scanner noise tints a grey page).
GREY_SPREAD = 24
# The PNG stays when it is at most this much bigger than the JPEG: line art keeps its sharp edges.
PNG_ALLOWANCE = 1.4


def _flattened(image: Image.Image) -> Image.Image:
    """The image as RGB or L, transparent parts on white."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        white = Image.new("RGB", rgba.size, (255, 255, 255))
        white.paste(rgba, mask=rgba.getchannel("A"))
        return white
    return image if image.mode in ("RGB", "L") else image.convert("RGB")


def _grey(image: Image.Image) -> bool:
    if image.mode == "L":
        return True
    red, green, blue = image.split()
    return all(ImageChops.difference(a, b).getextrema()[1] <= GREY_SPREAD
               for a, b in ((red, green), (green, blue), (red, blue)))


def print_ready(png: bytes, width_mm: float, height_mm: float) -> tuple[bytes, str]:
    """(image bytes, file extension) for a figure printed at width_mm x height_mm."""
    with Image.open(io.BytesIO(png)) as source:
        source.load()
        image = _flattened(source)
    target = (max(1, round(width_mm / 25.4 * PRINT_DPI)), max(1, round(height_mm / 25.4 * PRINT_DPI)))
    if image.width > target[0] or image.height > target[1]:
        scale = min(target[0] / image.width, target[1] / image.height)
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.Resampling.LANCZOS, reducing_gap=3.0)
    if image.mode != "L" and _grey(image):
        image = image.convert("L")
    as_png, as_jpeg = io.BytesIO(), io.BytesIO()
    image.save(as_png, format="PNG")
    image.save(as_jpeg, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    if as_png.tell() <= as_jpeg.tell() * PNG_ALLOWANCE:
        return as_png.getvalue(), "png"
    return as_jpeg.getvalue(), "jpg"
