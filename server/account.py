"""Everything the teacher made, as one archive they can keep or move."""

from __future__ import annotations

import io
import json
import zipfile
from typing import TYPE_CHECKING

from server.feedback import list_events
from server.models import User

if TYPE_CHECKING:
    from server.database import Database


def _extension(mime: str) -> str:
    match mime:
        case "application/pdf":
            return "pdf"
        case "image/png":
            return "png"
        case "image/jpeg" | "image/jpg":
            return "jpg"
        case "text/plain":
            return "txt"
        case _:
            return "bin"


def export_account(db: Database, user: User) -> bytes:
    # The rows are read in one consistent pass under the lock; compressing them (seconds for a semester of
    # worksheets and page images) happens afterwards, so the dashboard's other requests are not held up.
    with db.lock:
        account = json.dumps({"id": user.id}, indent=2)
        worksheets = db.connection.execute(
            "SELECT id, document FROM worksheets WHERE owner=? ORDER BY id",
            (user.id,),
        ).fetchall()
        entries: list[tuple[str, bytes]] = []
        for ws in worksheets:
            ws_id = ws["id"]
            entries.append((f"worksheets/{ws_id}.json", ws["document"].encode("utf-8")))
            versions = db.connection.execute(
                "SELECT revision, document FROM worksheet_versions WHERE worksheet=? AND owner=? ORDER BY revision",
                (ws_id, user.id),
            ).fetchall()
            for v in versions:
                entries.append((f"worksheets/{ws_id}/versions/{v['revision']}.json", v["document"].encode("utf-8")))
            uploads = db.connection.execute(
                "SELECT id, mime, original FROM uploads WHERE worksheet=? ORDER BY id",
                (ws_id,),
            ).fetchall()
            if len(uploads) == 1:
                ext = _extension(uploads[0]["mime"])
                entries.append((f"worksheets/{ws_id}/source.{ext}", uploads[0]["original"]))
            elif len(uploads) > 1:
                for u in uploads:
                    ext = _extension(u["mime"])
                    entries.append((f"worksheets/{ws_id}/source-{u['id']}.{ext}", u["original"]))
        # What the teacher did with generated explanations (ADR-012) is their data too.
        events = json.dumps(list_events(db.connection, user.id), ensure_ascii=False, indent=2)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("account.json", account.encode("utf-8"))
        for name, data in entries:
            zf.writestr(name, data)
        zf.writestr("feedback_events.json", events.encode("utf-8"))
    return buffer.getvalue()
