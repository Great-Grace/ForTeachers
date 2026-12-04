"""Consistent backups of the server data directory, safe while the server runs.

    python -m server.backup create <dest-dir>      # snapshot into <dest-dir>/forteachers-<UTC time>/
    python -m server.backup restore <snapshot-dir> # only with the server stopped

SQLite files are copied with the online backup API (WAL contents included) and checked with
PRAGMA integrity_check. Other files (harness inputs, rejected outputs) are copied as they are.
"""

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

DATABASES = ("app.sqlite3", "runs.sqlite3", "budget.sqlite3")
MANIFEST = "manifest.json"


def _copy_database(source: Path, target: Path) -> None:
    with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
        verdict = dst.execute("PRAGMA integrity_check").fetchone()[0]
    if verdict != "ok":
        raise RuntimeError(f"{source.name}: integrity check failed ({verdict})")


def create(data: Path, destination: Path) -> Path:
    snapshot = destination / f"forteachers-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    snapshot.mkdir(parents=True, mode=0o700)
    copied = []
    for name in DATABASES:
        if (data / name).exists():
            _copy_database(data / name, snapshot / name)
            copied.append(name)
    for folder in ("inputs", "harness"):
        if (data / folder).is_dir():
            shutil.copytree(data / folder, snapshot / folder)
            copied.append(folder + "/")
    manifest = {"created": datetime.now(UTC).isoformat(), "source": str(data.resolve()), "items": copied}
    (snapshot / MANIFEST).write_text(json.dumps(manifest, indent=2))
    for path in snapshot.rglob("*"):
        path.chmod(0o700 if path.is_dir() else 0o600)
    return snapshot


def restore(snapshot: Path, data: Path) -> list[str]:
    """Replaces the data directory contents listed in the manifest. The server must be stopped."""
    items = json.loads((snapshot / MANIFEST).read_text())["items"]
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    for item in items:
        name = item.rstrip("/")
        target = data / name
        if item.endswith("/"):
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(snapshot / name, target)
        else:
            for suffix in ("", "-wal", "-shm"):
                (data / f"{name}{suffix}").unlink(missing_ok=True)
            _copy_database(snapshot / name, target)
    return items


def main(argv: list[str] | None = None) -> int:
    from server.config import Config
    parser = argparse.ArgumentParser(prog="python -m server.backup")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create").add_argument("destination", type=Path)
    restoring = commands.add_parser("restore")
    restoring.add_argument("snapshot", type=Path)
    restoring.add_argument("--server-stopped", action="store_true", required=True,
                           help="confirm the server is not running; restoring under a live server corrupts state")
    args = parser.parse_args(argv)
    data = Config.from_env().data_path
    if args.command == "create":
        print(create(data, args.destination))
    else:
        print("restored:", ", ".join(restore(args.snapshot, data)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
