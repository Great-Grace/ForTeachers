"""Unit and integration tests for runtime dependency self-checks."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from server.config import Config
from server.selfcheck import (
    DEFAULT_DISK_MIN_MB,
    EXPECTED_FONTS,
    check_disk,
    check_fonts,
    check_layout_model,
    check_pandoc,
    check_typst,
    clear_cache,
    degraded,
    health_checks,
    parse_pandoc_version,
    run_checks,
    startup_lines,
)
from server.testing import RunningServer


class SelfcheckTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_cache()
        self.addCleanup(clear_cache)

    def test_parse_pandoc_version(self) -> None:
        self.assertEqual(parse_pandoc_version("pandoc 3.9.0.2"), "3.9.0.2")
        self.assertEqual(parse_pandoc_version("pandoc 3.1.3"), "3.1.3")
        self.assertEqual(parse_pandoc_version("pandoc.exe 3.9"), "3.9")
        self.assertIsNone(parse_pandoc_version("unrecognized header without version"))

    def test_pandoc_version_ok(self) -> None:
        fake_proc = subprocess.CompletedProcess(
            args=["pandoc", "--version"],
            returncode=0,
            stdout="pandoc 3.9.0.2\nCompiled with pandoc-types 1.30",
        )
        with (
            patch("server.pandoc_math.pandoc", return_value="/usr/bin/pandoc"),
            patch("subprocess.run", return_value=fake_proc),
        ):
            result = check_pandoc()
            self.assertTrue(result["ok"])
            self.assertEqual(result["version"], "3.9.0.2")
            self.assertEqual(result["detail"], "pandoc 3.9.0.2")

    def test_pandoc_version_too_old(self) -> None:
        fake_proc = subprocess.CompletedProcess(
            args=["pandoc", "--version"],
            returncode=0,
            stdout="pandoc 3.1.3\nCompiled with pandoc-types 1.23",
        )
        with (
            patch("server.pandoc_math.pandoc", return_value="/usr/bin/pandoc"),
            patch("subprocess.run", return_value=fake_proc),
        ):
            result = check_pandoc()
            self.assertFalse(result["ok"])
            self.assertEqual(result["version"], "3.1.3")
            self.assertIn("older than required 3.9", result["detail"])

    def test_pandoc_missing(self) -> None:
        with patch("server.pandoc_math.pandoc", return_value=None):
            result = check_pandoc()
            self.assertFalse(result["ok"])
            self.assertIsNone(result["version"])
            self.assertIn("not found", result["detail"])

    def test_pandoc_timeout_or_error(self) -> None:
        with (
            patch("server.pandoc_math.pandoc", return_value="/usr/bin/pandoc"),
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="pandoc", timeout=5)),
        ):
            result = check_pandoc()
            self.assertFalse(result["ok"])
            self.assertIsNone(result["version"])
            self.assertIn("failed", result["detail"])

    def test_check_typst(self) -> None:
        result = check_typst()
        self.assertIsInstance(result["ok"], bool)
        self.assertIsInstance(result["detail"], str)

    def test_check_fonts_with_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            # Empty dir: all fonts missing
            empty_check = check_fonts(temp_path)
            self.assertFalse(empty_check["ok"])
            self.assertEqual(set(empty_check["missing"]), set(EXPECTED_FONTS))

            # Partial fonts
            (temp_path / EXPECTED_FONTS[0]).touch()
            (temp_path / EXPECTED_FONTS[1]).touch()
            (temp_path / EXPECTED_FONTS[2]).touch()
            partial_check = check_fonts(temp_path)
            self.assertFalse(partial_check["ok"])
            self.assertEqual(partial_check["missing"], [EXPECTED_FONTS[3]])

            # All fonts present
            (temp_path / EXPECTED_FONTS[3]).touch()
            full_check = check_fonts(temp_path)
            self.assertTrue(full_check["ok"])
            self.assertEqual(full_check["missing"], [])

    def test_check_layout_model(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = Config(data_path=Path(temp_dir))

            # When paddleocr is not installed
            with patch("importlib.util.find_spec", return_value=None):
                result = check_layout_model(config)
                self.assertFalse(result["ok"])
                self.assertFalse(result["cached"])
                self.assertIn("not found", result["detail"])

            # When paddleocr is installed but weights are not cached
            with patch("importlib.util.find_spec", return_value=MagicMock()):
                result = check_layout_model(config)
                self.assertTrue(result["ok"])
                self.assertFalse(result["cached"])
                self.assertIn("not cached", result["detail"])

                # When weights folder exists
                models_dir = config.data_path / "models"
                (models_dir / "PP-DocLayoutV2_server").mkdir(parents=True)
                cached_result = check_layout_model(config)
                self.assertTrue(cached_result["ok"])
                self.assertTrue(cached_result["cached"])
                self.assertIn("cached", cached_result["detail"])

    def test_layout_weights_under_official_models_count_as_cached(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = Config(data_path=Path(temp_dir))
            (config.data_path / "models" / "official_models" / "PP-DocLayoutV2").mkdir(parents=True)
            with patch("importlib.util.find_spec", return_value=MagicMock()):
                self.assertTrue(check_layout_model(config)["cached"])

    def test_degraded_and_startup_lines(self) -> None:
        failing_checks = {
            "pandoc": {"ok": False, "version": "3.1.3", "detail": "older than required 3.9"},
            "typst": {"ok": True, "detail": "typst package available"},
            "fonts": {"ok": False, "missing": ["Pretendard-Bold.otf"]},
            "layout_model": {"ok": False, "cached": False, "detail": "paddleocr package not found"},
        }
        self.assertEqual(degraded(failing_checks), ["pandoc", "fonts", "layout_model"])
        lines = startup_lines(failing_checks)
        self.assertEqual(len(lines), 3)
        self.assertTrue(any("pandoc 3.9" in line for line in lines))
        self.assertTrue(any("필수 글꼴" in line for line in lines))
        self.assertTrue(any("paddleocr" in line for line in lines))

        passing_checks = {
            "pandoc": {"ok": True, "version": "3.9.0.2", "detail": "pandoc 3.9.0.2"},
            "typst": {"ok": True, "detail": "typst package available"},
            "fonts": {"ok": True, "missing": []},
            "layout_model": {"ok": True, "cached": True, "detail": "paddleocr available (weights cached)"},
        }
        self.assertEqual(degraded(passing_checks), [])
        self.assertEqual(startup_lines(passing_checks), [])

    def test_office_readiness_is_a_cached_check_that_names_its_fix(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = Config(data_path=Path(temp_dir))
            # Given: LibreOffice or its prepared profile is missing
            with patch("server.selfcheck.office_ready", return_value=False):
                checks = run_checks(config)
            # Then: it is a failing check, the startup log says how to fix it
            self.assertFalse(checks["office"]["ok"])
            self.assertIn("office", degraded(checks))
            self.assertTrue(any("Dockerfile" in line for line in startup_lines(checks)))
            # And the public flag reads the same cached check as the other dependencies
            with patch("server.selfcheck.office_ready", return_value=True):
                self.assertFalse(health_checks(config)["office"])
                clear_cache()
                self.assertTrue(health_checks(config)["office"])

    def test_run_checks_caching_and_clear_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = Config(data_path=Path(temp_dir))
            fake_proc_ok = subprocess.CompletedProcess(args=["pandoc", "--version"], returncode=0, stdout="pandoc 3.9.0.2\n")
            with (
                patch("server.pandoc_math.pandoc", return_value="/usr/bin/pandoc"),
                patch("subprocess.run", return_value=fake_proc_ok),
            ):
                first = run_checks(config)
                self.assertTrue(first["pandoc"]["ok"])

            # Even if pandoc() returns None now, cached result should be returned
            with patch("server.pandoc_math.pandoc", return_value=None):
                cached = run_checks(config)
                self.assertTrue(cached["pandoc"]["ok"])

                # After clearing cache, fresh check should observe the None
                clear_cache()
                fresh = run_checks(config)
                self.assertFalse(fresh["pandoc"]["ok"])

    def test_a_nearly_full_disk_is_degraded(self) -> None:
        # Given: the data folder's volume has less than the 1024MB minimum free
        with tempfile.TemporaryDirectory() as temp_dir:
            config = Config(data_path=Path(temp_dir))
            self.assertEqual(config.disk_min_mb, DEFAULT_DISK_MIN_MB)
            tight = SimpleNamespace(total=0, used=0, free=500 * 1024 * 1024)
            with patch("server.selfcheck.shutil.disk_usage", return_value=tight):
                clear_cache()
                checks = run_checks(config)
                # Then: the deploy gate holds (deploy.sh waits for an empty degraded list) and startup says why
                self.assertFalse(checks["disk"]["ok"])
                self.assertIn("disk", degraded(checks))
                self.assertEqual(health_checks(config)["disk_free_mb"], 500)
                lines = startup_lines(checks)
                self.assertTrue(any("여유 공간" in line and "500MB" in line and "1024MB" in line for line in lines), lines)
            # And: exactly at the minimum is enough, one megabyte less is not
            for free_mb, ok in ((1024, True), (1023, False)):
                with patch("server.selfcheck.shutil.disk_usage",
                           return_value=SimpleNamespace(total=0, used=0, free=free_mb * 1024 * 1024)):
                    clear_cache()
                    self.assertEqual(check_disk(config)["ok"], ok, free_mb)
                    self.assertEqual("disk" in degraded(run_checks(config)), not ok, free_mb)

    def test_the_disk_minimum_can_be_lowered_by_the_environment(self) -> None:
        # A smaller pilot machine may run with less headroom; the threshold moves with FORTEACHERS_DISK_MIN_MB.
        with tempfile.TemporaryDirectory() as temp_dir:
            config = Config(data_path=Path(temp_dir), disk_min_mb=256)
            with patch("server.selfcheck.shutil.disk_usage",
                       return_value=SimpleNamespace(total=0, used=0, free=500 * 1024 * 1024)):
                clear_cache()
                self.assertTrue(check_disk(config)["ok"])
                self.assertNotIn("disk", degraded(run_checks(config)))

    def test_health_route_names_degraded_checks_without_details(self) -> None:
        # Given a running server
        running = RunningServer()
        self.addCleanup(running.close)
        # When
        response = running.browser.request("GET", "/api/health")
        # Then: failing check names only; tool versions and paths are not public
        self.assertEqual(response.status, 200)
        self.assertTrue(response.data["ok"])
        self.assertIn("generation", response.data)
        self.assertLessEqual(set(response.data["degraded"]),
                             {"pandoc", "typst", "fonts", "layout_model", "office", "sandbox", "disk"})
        # Readiness flags and a free-space number, never the version or path behind them
        self.assertEqual(set(response.data["checks"]),
                         {"pandoc", "typst", "fonts", "paddle_weights", "office", "sandbox", "disk_free_mb", "db_ok"})
        self.assertNotIn("version", json.dumps(response.data))

