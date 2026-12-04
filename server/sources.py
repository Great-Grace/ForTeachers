"""A worksheet's stored source in one place: its upload, its page images and the figures cropped from them.

The lookups take the connection the caller already holds (under the database lock or inside its transaction),
so each caller keeps its own locking."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Sequence

# The module, not its names: tests replace `server.figures.crop_many`, which is looked up at each call.
from server import figures
from server.stage_contracts import Asset, SourceRef


def page_png(connection: sqlite3.Connection, worksheet_id: str, page: int) -> bytes | None:
    """The rendered PNG of one page of the worksheet's current upload, or None when it has no such page."""
    row = connection.execute(
        "SELECT pages.png FROM pages JOIN worksheets ON pages.upload_id=worksheets.upload_id "
        "WHERE worksheets.id=? AND pages.number=?", (worksheet_id, page)).fetchone()
    return row["png"] if row else None


def page_numbers(connection: sqlite3.Connection, worksheet_id: str) -> list[int]:
    """The numbers of the pages the worksheet's current upload was rendered to, in order."""
    rows = connection.execute(
        "SELECT pages.number FROM pages JOIN worksheets ON pages.upload_id=worksheets.upload_id "
        "WHERE worksheets.id=? ORDER BY pages.number", (worksheet_id,)).fetchall()
    return [row["number"] for row in rows]


def upload(connection: sqlite3.Connection, worksheet_id: str) -> sqlite3.Row | None:
    """The worksheet's current upload (id, mime, original), or None when it has none."""
    return connection.execute(
        "SELECT uploads.id, uploads.mime, uploads.original FROM uploads "
        "JOIN worksheets ON uploads.id=worksheets.upload_id WHERE worksheets.id=?", (worksheet_id,)).fetchone()


def fingerprint(content: bytes) -> str:
    """The sha256 name stored for an original file and for a cropped figure."""
    return "sha256:" + hashlib.sha256(content).hexdigest()


def new_assets(png: bytes, problem_id: str, refs: Sequence[SourceRef]) -> list[Asset]:
    """One new image asset of the problem per place on the page, cropped from the page in one pass."""
    crops = figures.crop_many(png, [ref.crop for ref in refs])
    return [Asset(id=uuid.uuid4().hex, problemId=problem_id, mediaType="image/png", source=ref,
                  contentHash=fingerprint(crop)) for ref, crop in zip(refs, crops)]


def crops_by_page(page_of: Callable[[int], bytes | None], refs: Sequence[SourceRef]) -> Iterator[tuple[int, bytes]]:
    """(position in `refs`, cropped PNG) for every place whose page exists. Each page is fetched once and decoded
    once for all its crops; pages come in the order they are first named."""
    by_page: dict[int, list[int]] = {}
    for index, ref in enumerate(refs):
        by_page.setdefault(ref.page, []).append(index)
    for page, indexes in by_page.items():
        png = page_of(page)
        if png is None:
            continue
        yield from zip(indexes, figures.crop_many(png, [refs[index].crop for index in indexes]), strict=True)
