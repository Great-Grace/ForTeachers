"""Rights-gated local inventory, not a semantic or AI Hub quality assessment."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections import Counter
from pathlib import Path
from typing import Final, Literal, TypeAlias, TypedDict

JSON: TypeAlias = None | bool | int | float | str | list["JSON"] | dict[str, "JSON"]
ObservationKind: TypeAlias = Literal["local_dataset_inventory", "audit_contract_fixture"]
REQUIRED_MANIFEST: Final = ("datasetId", "archiveVersion", "archiveHash", "approvalRef", "purposes", "sourceGroupRule")
MAX_BYTES: Final = 4 * 1024 * 1024
MAX_FILES: Final = 10000
IMAGE_SUFFIXES: Final = frozenset((".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"))
LABELS: Final = {
    "479": ("segments", "type", "box", "equation", "graphic_info"),
    "71859": ("curriculum", "problem", "answer", "explanation"),
    "71716": ("OCR_info", "answer_info", "explanation_info"),
}


class FileInventory(TypedDict):
    path: str
    sha256: str
    records: int
    fields: dict[str, int]
    missing_labels: list[str]
    image_pairs: list[str]
    unknown_fields: list[str]


class Issue(TypedDict):
    path: str
    reason: str


class AuditReport(TypedDict):
    datasetId: str
    availability: str
    reason: str
    inspected: int
    record_count: int
    eligible_for_evaluation: bool
    observation_kind: ObservationKind
    semantic_quality: str
    rights: dict[str, JSON]
    manifest_sha256: str | None
    field_inventory: dict[str, int]
    files: list[FileInventory]
    issues: list[Issue]
    duplicate_candidates: list[list[str]]
    limitations: list[str]


def _read_local(name: str | Path, *, directory_fd: int | None = None) -> bytes:
    """Read only a bounded regular file, without following its final symlink."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise OSError("not_bounded_regular_file")
        data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise OSError("file_grew_past_limit")
        return data


def _objects(value: JSON) -> list[dict[str, JSON]]:
    match value:
        case dict():
            return [value]
        case list():
            return [item for item in value if isinstance(item, dict)]
        case _:
            return []


def _inventory(record: dict[str, JSON], dataset_id: str) -> tuple[dict[str, int], list[str]]:
    fields = dict.fromkeys(LABELS[dataset_id], 0)
    invalid: list[str] = []
    required_labels = list(LABELS[dataset_id])
    match dataset_id:
        case "479":
            required_labels = ["segments"]
            segments = _objects(record.get("segments"))
            fields["segments"] = len(segments)
            for segment in segments:
                for key in ("type", "box", "equation", "graphic_info"):
                    if segment.get(key) not in (None, "", [], {}):
                        fields[key] += 1
                for key in ("type", "box"):
                    if segment.get(key) in (None, "", [], {}):
                        invalid.append("segments." + key)
                required = {"\uc218\uc2dd/\ud14d\uc2a4\ud2b8": "equation", "\ub3c4\ud615": "graphic_info"}.get(
                    str(segment.get("type")))
                if required and segment.get(required) in (None, "", [], {}):
                    invalid.append("segments." + required)
        case "71859":
            raw = _objects(record.get("raw_data_info"))
            source = _objects(record.get("source_data_info"))
            fields["curriculum"] = int(bool(raw and raw[0].get("revision_year") and source
                                           and source[0].get("2022_achievement_standard")))
            for item in _objects(record.get("learning_data_info")):
                name = str(item.get("class_name", ""))
                for prefix, key in (("\ubb38\ud56d", "problem"), ("\uc815\ub2f5", "answer"), ("\ud574\uc124", "explanation")):
                    if name in (prefix + "(\ud14d\uc2a4\ud2b8)", prefix + "(\uc774\ubbf8\uc9c0)"):
                        fields[key] += 1
                        if not _objects(item.get("class_info_list")):
                            invalid.append(key + ".class_info_list")
        case "71716":
            required_labels = ["OCR_info"] + [key for key in ("answer_info", "explanation_info") if key in record]
            if "explanation_info" in record and "answer_info" not in record:
                invalid.append("answer_info")
            for key in fields:
                fields[key] = len(_objects(record.get(key)))
        case _:
            raise KeyError(dataset_id)
    return fields, sorted(set(invalid + [key for key in required_labels if fields[key] == 0]))


def _image_refs(value: JSON) -> list[str]:
    refs: list[str] = []
    for item in _objects(value):
        for key, child in item.items():
            if key in ("image", "image_path", "image_file", "image_filename", "source_data_name",
                       "question_filename", "answer_filename", "explanation_filename"):
                if isinstance(child, str):
                    refs.append(child)
            else:
                refs.extend(_image_refs(child))
    return refs


def audit_dataset(
    dataset_id: str | int, dataset_root: str | Path | None = None,
    rights_manifest: str | Path | None = None, *, purpose: str = "local_audit",
    observation_kind: ObservationKind = "local_dataset_inventory",
) -> AuditReport:
    """Inventory only caller-authorized local files; never fetch, decode or export."""
    dataset_id = str(dataset_id)
    report: AuditReport = {
        "datasetId": dataset_id, "availability": "unavailable", "reason": "root_missing",
        "inspected": 0, "record_count": 0, "eligible_for_evaluation": False,
        "observation_kind": observation_kind, "semantic_quality": "unassessed", "rights": {},
        "manifest_sha256": None, "field_inventory": {}, "files": [], "issues": [], "duplicate_candidates": [],
        "limitations": ["No semantic, OCR, mathematical, image decoding or AI Hub quality assessment.",
                        "Approval, archive hash and source-group rule are supplied assertions, not independently verified.",
                        "Duplicate label hashes are candidates, not unique problem counts or split validation.",
                        "Unknown fields and variant-specific required labels remain unassessed."],
    }
    if dataset_id not in LABELS:
        report["reason"] = "unsupported_dataset"
        return report
    if dataset_root is None or not str(dataset_root).strip():
        return report
    if rights_manifest is None:
        report.update(availability="rights_unconfirmed", reason="manifest_missing")
        return report
    try:
        raw_manifest = _read_local(rights_manifest)
        manifest: JSON = json.loads(raw_manifest)
    except (OSError, ValueError, UnicodeError, RecursionError):
        report.update(availability="rights_unconfirmed", reason="manifest_unreadable")
        return report
    if not isinstance(manifest, dict) or any(key not in manifest for key in REQUIRED_MANIFEST):
        report.update(availability="rights_unconfirmed", reason="manifest_invalid")
        return report
    purposes = manifest["purposes"]
    strings = ("archiveVersion", "archiveHash", "approvalRef", "sourceGroupRule")
    if (str(manifest["datasetId"]) != dataset_id
            or any(not isinstance(manifest[key], str) or not str(manifest[key]).strip() for key in strings)
            or not re.fullmatch(r"(?:sha256:)?[0-9a-fA-F]{64}", str(manifest["archiveHash"]))
            or not isinstance(purposes, list) or not purposes
            or any(not isinstance(item, str) or not item.strip() for item in purposes)):
        report.update(availability="rights_unconfirmed", reason="manifest_invalid")
        return report
    if purpose not in purposes:
        report.update(availability="rights_unconfirmed", reason="purpose_not_authorized")
        return report
    report["rights"] = {key: manifest[key] for key in REQUIRED_MANIFEST}
    report["manifest_sha256"] = hashlib.sha256(raw_manifest).hexdigest()
    root = Path(dataset_root)
    if root.is_symlink() or not root.is_dir():
        report["reason"] = "root_not_local_directory"
        return report
    images: set[str] = set()
    parsed: list[tuple[str, dict[str, JSON]]] = []
    hashes: dict[str, list[str]] = {}
    total: Counter[str] = Counter()
    try:
        for directory, dirs, names, fd in os.fwalk(
            root, follow_symlinks=False,
            onerror=lambda error: report["issues"].append({"path": ".", "reason": "inventory_incomplete"}),
        ):
            dirs.sort()
            relative = Path(directory).relative_to(root)
            for name in sorted(dirs + names):
                path = (relative / name).as_posix()
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    report["issues"].append({"path": path, "reason": "symlink_rejected"})
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                suffix = Path(name).suffix.lower()
                if suffix in IMAGE_SUFFIXES:
                    images.add(path)
                if suffix != ".json" or (Path(directory) / name).absolute() == Path(rights_manifest).absolute():
                    continue
                if report["inspected"] >= MAX_FILES:
                    raise OSError("inventory_file_limit")
                try:
                    data = _read_local(name, directory_fd=fd)
                    report["inspected"] += 1
                    payload: JSON = json.loads(data)
                    records = _objects(payload)
                    if not records or (isinstance(payload, list) and len(records) != len(payload)):
                        raise ValueError("invalid_record_shape")
                    counts: Counter[str] = Counter()
                    missing: set[str] = set()
                    for record in records:
                        fields, absent = _inventory(record, dataset_id)
                        counts.update(fields)
                        missing.update(absent)
                        parsed.append((path, record))
                    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()
                    hashes.setdefault(hashlib.sha256(canonical).hexdigest(), []).append(path)
                    report["record_count"] += len(records)
                    total.update(counts)
                    report["files"].append({
                        "path": path, "sha256": hashlib.sha256(data).hexdigest(), "records": len(records),
                        "fields": dict(counts), "missing_labels": sorted(missing), "image_pairs": [],
                        "unknown_fields": sorted({key for record in records for key in record
                                                  if key not in (*LABELS[dataset_id], "raw_data_info", "source_data_info",
                                                                 "learning_data_info", "id", "chapter_id", "material_type")}),
                    })
                    if missing:
                        report["issues"].append({"path": path, "reason": "missing_required_labels"})
                except (OSError, ValueError, UnicodeError, RecursionError):
                    report["issues"].append({"path": path, "reason": "unreadable_or_malformed_json"})
    except OSError:
        report["issues"].append({"path": ".", "reason": "inventory_incomplete"})
    for file in report["files"]:
        refs = [ref for path, record in parsed if path == file["path"] for ref in _image_refs(record)]
        candidates = refs or [str(Path(file["path"]).with_suffix(""))]
        for ref in candidates:
            if "://" in ref or "\\" in ref or Path(ref).is_absolute() or ".." in Path(ref).parts:
                report["issues"].append({"path": file["path"], "reason": "external_image_path_rejected"})
                continue
            options = {ref, (Path(file["path"]).parent / ref).as_posix()}
            if not Path(ref).suffix:
                options = {name + suffix for name in options for suffix in IMAGE_SUFFIXES}
            matches = sorted(options & images)
            if len(matches) == 1:
                file["image_pairs"].append(matches[0])
            else:
                report["issues"].append({"path": file["path"], "reason": "image_missing_or_ambiguous"})
    report["field_inventory"] = dict(total)
    report["duplicate_candidates"] = [sorted(paths) for paths in hashes.values() if len(paths) > 1]
    report["availability"] = "rejected" if report["issues"] else "available"
    report["reason"] = "inventory_has_issues" if report["issues"] else "local_inventory_only"
    report["eligible_for_evaluation"] = (not report["issues"] and report["record_count"] > 0
                                         and "evaluation" in purposes and observation_kind != "audit_contract_fixture")
    return report
