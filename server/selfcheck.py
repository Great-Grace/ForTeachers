"""Runtime dependencies and tool environment self-check."""

from __future__ import annotations

import copy
import importlib.util
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from server import pandoc_math, sandbox
from server.config import Config
from server.office import office_ready

EXPECTED_FONTS: tuple[str, ...] = (
    "Pretendard-Regular.otf",
    "Pretendard-Bold.otf",
    "NanumMyeongjo-Regular.ttf",
    "STIXTwoMath-Regular.ttf",
)

_CACHE: dict[Path, tuple[float, dict[str, Any]]] = {}
CACHE_TTL: float = 60.0
# Free space the data folder's volume must keep: below it health is `degraded`, so the teacher hears of a full disk
# before it fills up mid-work; FORTEACHERS_DISK_MIN_MB moves it.
DEFAULT_DISK_MIN_MB: int = 1024


def parse_pandoc_version(first_line: str) -> str | None:
    match = re.search(r"\b(\d+(?:\.\d+)+)\b", first_line)
    return match.group(1) if match else None


def check_pandoc() -> dict[str, Any]:
    binary = pandoc_math.pandoc()
    if binary is None:
        return {"ok": False, "version": None, "detail": "pandoc binary not found in PATH or FORTEACHERS_PANDOC"}
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"ok": False, "version": None, "detail": f"failed to run pandoc: {exc}"}
    if proc.returncode != 0:
        return {"ok": False, "version": None, "detail": f"pandoc --version failed (code {proc.returncode})"}

    lines = (proc.stdout or "").splitlines()
    first_line = lines[0] if lines else ""
    version = parse_pandoc_version(first_line)
    if version is None:
        return {"ok": False, "version": None, "detail": f"could not parse pandoc version from: {first_line}"}

    try:
        parts = tuple(int(p) for p in version.split("."))
    except ValueError:
        return {"ok": False, "version": version, "detail": f"invalid version format: {version}"}

    ok = parts >= (3, 9)
    detail = f"pandoc {version}" if ok else f"pandoc {version} is older than required 3.9"
    return {"ok": ok, "version": version, "detail": detail}


def check_typst() -> dict[str, Any]:
    try:
        import typst  # noqa: F401

        return {"ok": True, "detail": "typst package available"}
    except ImportError as exc:
        return {"ok": False, "detail": f"typst import failed: {exc}"}


def check_fonts(directory: Path | str | None = None) -> dict[str, Any]:
    font_dir = Path(directory) if directory is not None else Path(__file__).parent / "fonts"
    missing = [name for name in EXPECTED_FONTS if not (font_dir / name).is_file()]
    return {
        "ok": len(missing) == 0,
        "missing": missing,
    }


def check_layout_model(config: Config) -> dict[str, Any]:
    spec = importlib.util.find_spec("paddleocr")
    ok = spec is not None
    data_path = getattr(config, "data_path", None)
    models_dir = Path(data_path) / "models" if data_path is not None else None
    cached = False
    if models_dir is not None and models_dir.is_dir():
        try:
            # PaddleX keeps downloads under <cache>/official_models/<model>; older layouts had them at the top
            cached = any(
                "PP-DocLayoutV2" in entry.name and entry.is_dir()
                for folder in (models_dir, models_dir / "official_models")
                if folder.is_dir()
                for entry in folder.iterdir()
            )
        except OSError:
            cached = False
    detail = "paddleocr available" if ok else "paddleocr package not found"
    if ok:
        detail += " (weights cached)" if cached else " (weights not cached)"
    return {
        "ok": ok,
        "cached": cached,
        "detail": detail,
    }


def check_office() -> dict[str, Any]:
    """한글·Word uploads (server/office.py); without LibreOffice and its prepared profile they ask for a PDF instead."""
    ok = office_ready()
    return {"ok": ok, "detail": "LibreOffice profile ready" if ok else "LibreOffice or its prepared profile is missing"}


def data_disk_usage(config: Config) -> tuple[int, int]:
    """Free space under the data folder in MB, and the minimum it must keep there."""
    minimum = max(1, int(getattr(config, "disk_min_mb", DEFAULT_DISK_MIN_MB)))
    try:
        free_mb = shutil.disk_usage(config.data_path).free // (1024 * 1024)
    except OSError:
        free_mb = 0
    return free_mb, minimum


def check_disk(config: Config) -> dict[str, Any]:
    """The volume the data folder lives on: uploads, page images and exports all grow here, and a full disk fails
    every job. Below the minimum this is a failing check, so health reports `disk` and a deploy waits."""
    free_mb, minimum = data_disk_usage(config)
    ok = free_mb >= minimum
    detail = f"{free_mb}MB free, {minimum}MB required"
    return {"ok": ok, "free_mb": free_mb, "min_mb": minimum, "detail": detail}


def clear_cache() -> None:
    _CACHE.clear()


def run_checks(config: Config) -> dict[str, Any]:
    key = Path(config.data_path)
    now = time.monotonic()
    if key in _CACHE:
        timestamp, cached = _CACHE[key]
        if now - timestamp < CACHE_TTL:
            return copy.deepcopy(cached)

    result = {
        "pandoc": check_pandoc(),
        "typst": check_typst(),
        "fonts": check_fonts(),
        "layout_model": check_layout_model(config),
        "office": check_office(),
        "sandbox": sandbox.check(),
        "disk": check_disk(config),
    }
    _CACHE[key] = (now, result)
    return copy.deepcopy(result)


def health_checks(config: Config) -> dict[str, Any]:
    """Public health detail: readiness of each dependency, as plain flags and one number (no paths, no versions)."""
    checks = run_checks(config)
    layout = checks.get("layout_model") or {}
    disk_free_mb = int((checks.get("disk") or {}).get("free_mb", 0))
    return {
        "pandoc": bool((checks.get("pandoc") or {}).get("ok")),
        "typst": bool((checks.get("typst") or {}).get("ok")),
        "fonts": bool((checks.get("fonts") or {}).get("ok")),
        "paddle_weights": bool(layout.get("ok") and layout.get("cached")),
        "office": bool((checks.get("office") or {}).get("ok")),
        "sandbox": bool((checks.get("sandbox") or {}).get("ok")),
        "disk_free_mb": disk_free_mb,
    }


def degraded(checks: dict[str, Any]) -> list[str]:
    """Return names of failing checks."""
    return [name for name, info in checks.items() if isinstance(info, dict) and not info.get("ok", False)]


def startup_lines(checks: dict[str, Any]) -> list[str]:
    """Return human-readable warning lines for failing checks at server startup."""
    lines: list[str] = []
    pandoc_info = checks.get("pandoc")
    if isinstance(pandoc_info, dict) and not pandoc_info.get("ok", False):
        lines.append("pandoc 3.9 이상이 필요합니다: 수식 내보내기가 대체 변환기로 떨어집니다")

    typst_info = checks.get("typst")
    if isinstance(typst_info, dict) and not typst_info.get("ok", False):
        lines.append("typst 패키지가 필요합니다: PDF 내보내기를 사용할 수 없습니다")

    fonts_info = checks.get("fonts")
    if isinstance(fonts_info, dict) and not fonts_info.get("ok", False):
        missing = fonts_info.get("missing", [])
        detail = f" ({', '.join(missing)})" if missing else ""
        lines.append(f"필수 글꼴이 누락되었습니다{detail}: PDF 내보내기 품질이 저하될 수 있습니다")

    layout_info = checks.get("layout_model")
    if isinstance(layout_info, dict) and not layout_info.get("ok", False):
        lines.append("paddleocr 패키지가 필요합니다: 레이아웃 모델 및 문제 영역 인식을 사용할 수 없습니다")

    office_info = checks.get("office")
    if isinstance(office_info, dict) and not office_info.get("ok", False):
        lines.append("LibreOffice 변환 프로필이 필요합니다(Docker 이미지가 빌드할 때 준비합니다. Dockerfile 참고): 한글·Word 업로드를 받을 수 없습니다")

    sandbox_info = checks.get("sandbox")
    if isinstance(sandbox_info, dict) and not sandbox_info.get("ok", False):
        lines.append("공개 서버에 렌더러 격리(bubblewrap)가 없습니다: PDF·한글/Word 변환을 거부합니다")

    disk_info = checks.get("disk")
    if isinstance(disk_info, dict) and not disk_info.get("ok", False):
        free_mb, min_mb = disk_info.get("free_mb", 0), disk_info.get("min_mb", DEFAULT_DISK_MIN_MB)
        lines.append(f"데이터 폴더의 여유 공간이 {free_mb}MB입니다({min_mb}MB 이상 필요): 오래된 내보내기·백업을 정리해 주세요")

    for name in degraded(checks):
        if name not in ("pandoc", "typst", "fonts", "layout_model", "office", "sandbox", "disk"):
            info = checks.get(name)
            detail = info.get("detail", "") if isinstance(info, dict) else ""
            lines.append(f"{name} 점검 실패: {detail}" if detail else f"{name} 점검 실패")

    return lines
