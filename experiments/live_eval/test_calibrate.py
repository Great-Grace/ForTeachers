"""Synthetic-data tests for calibrate.py (no network, no paid calls)."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ITEMS = ("R1", "R2", "R3", "R4", "R5", "R6", "R7")


def _load_calibrate():
    spec = importlib.util.spec_from_file_location("calibrate", HERE / "calibrate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _review(key, scores, verdict):
    return {"key": key} | dict(zip(ITEMS, scores)) | {"verdict": verdict, "note": ""}


def _judged(key, scores, verdict):
    case, frame = key.split("@")
    return {"id": case, "frame": frame} | dict(zip(ITEMS, scores)) | {"overall": verdict}


def _write(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class CalibrateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.module = _load_calibrate()

    def run_cli(self, reviews, judged):
        _write(self.tmp / "reviews.jsonl", reviews)
        _write(self.tmp / "judge.jsonl", judged)
        out = self.tmp / "out" / "calibration.json"
        proc = subprocess.run(
            [sys.executable, str(HERE / "calibrate.py"),
             "--reviews", str(self.tmp / "reviews.jsonl"),
             "--judge", str(self.tmp / "judge.jsonl"), "--out", str(out)],
            capture_output=True, text=True, check=False,
        )
        return proc, out

    def pairs(self, n, *, scores=(3, 3, 3, 3, 3, 3, 3), verdict="B"):
        keys = [f"case{i}@standard" for i in range(n)]
        reviews = [_review(key, scores, verdict) for key in keys]
        judged = [_judged(key, scores, verdict) for key in keys]
        return reviews, judged

    def test_perfect_agreement_scores_one(self):
        reviews, judged = self.pairs(25)
        proc, out = self.run_cli(reviews, judged)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["n_pairs"], 25)
        self.assertEqual(set(report["item_within_one"].values()), {1.0})
        self.assertEqual(report["verdict_agreement"], 1.0)
        self.assertTrue(report["passed"])

    def test_off_by_two_lowers_that_item(self):
        reviews, judged = self.pairs(25)
        judged[0]["R3"] = 1
        proc, out = self.run_cli(reviews, judged)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        items = json.loads(out.read_text(encoding="utf-8"))["item_within_one"]
        self.assertAlmostEqual(items["R3"], 24 / 25, places=4)
        self.assertEqual([item for item, share in items.items() if share < 1.0], ["R3"])

    def test_fewer_than_twenty_pairs_exits_two(self):
        reviews, judged = self.pairs(10)
        proc, out = self.run_cli(reviews, judged)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("at least 20", proc.stderr)
        self.assertFalse(out.exists())

    def test_verdict_confusion_counts_reviewed_rows(self):
        reviews, judged = self.pairs(24)
        judged[0]["overall"] = "C"
        proc, out = self.run_cli(reviews, judged)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertAlmostEqual(report["verdict_agreement"], 23 / 24, places=4)
        self.assertEqual(report["verdict_confusion"]["B"], {"B": 23, "C": 1})

    def test_malformed_rows_are_reported_not_crashed(self):
        _, base_judged = self.pairs(21)
        cases = {
            "missing key": ({"R1": 3, "R2": 3, "R3": 3, "R4": 3, "R5": 3, "R6": 3, "R7": 3,
                             "verdict": "B"}, "key"),
            "bad verdict": (_review("x@standard", [3] * 7, "E"), "verdict"),
            "non-int score": (_review("x@standard", ["3"] + [3] * 6, "B"), "R1"),
        }
        for name, (bad_row, needle) in cases.items():
            with self.subTest(name):
                proc, out = self.run_cli([bad_row], base_judged)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn(needle, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
