import json
import shutil
import tempfile
import unittest
from pathlib import Path

from load_reviews import load_reviews, selection_keys

GOOD = {"key": "lin-H@standard", "R1": 4, "R2": 3, "R3": 4, "R4": 4, "R5": 2, "R6": 3, "R7": 4,
        "verdict": "B", "note": ""}


class LoadReviewsTest(unittest.TestCase):
    def write(self, *lines: str) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = folder / "reviews.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def assert_rejected(self, row: dict, line_text: str) -> None:
        path = self.write(json.dumps(GOOD), json.dumps(row))
        with self.assertRaises(ValueError) as caught:
            load_reviews(path)
        self.assertIn("line 2", str(caught.exception))
        self.assertIn(line_text, str(caught.exception))

    def test_selection_has_thirty_keys(self) -> None:
        self.assertEqual(len(selection_keys()), 30)

    def test_valid_rows_load_and_blank_lines_are_skipped(self) -> None:
        other = {**GOOD, "key": "cyl-H@standard", "verdict": "D", "note": "해설 없음"}
        rows = load_reviews(self.write(json.dumps(GOOD), "", json.dumps(other, ensure_ascii=False)))
        self.assertEqual([r["key"] for r in rows], ["lin-H@standard", "cyl-H@standard"])
        self.assertEqual(rows[1]["note"], "해설 없음")

    def test_score_out_of_range_is_rejected(self) -> None:
        self.assert_rejected({**GOOD, "key": "quad-H@standard", "R3": 5}, "R3")

    def test_non_integer_score_is_rejected(self) -> None:
        self.assert_rejected({**GOOD, "key": "quad-H@standard", "R1": "4"}, "R1")
        self.assert_rejected({**GOOD, "key": "quad-H@standard", "R2": True}, "R2")

    def test_missing_score_is_rejected(self) -> None:
        row = {k: v for k, v in GOOD.items() if k != "R7"}
        self.assert_rejected({**row, "key": "quad-H@standard"}, "R7")

    def test_bad_verdict_is_rejected(self) -> None:
        self.assert_rejected({**GOOD, "key": "quad-H@standard", "verdict": "E"}, "verdict")

    def test_unknown_key_is_rejected(self) -> None:
        self.assert_rejected({**GOOD, "key": "lin-E@standard"}, "unknown key")
        self.assert_rejected({**GOOD, "key": "lin-H@lesson"}, "unknown key")

    def test_duplicate_key_is_rejected(self) -> None:
        self.assert_rejected(GOOD, "duplicate")

    def test_invalid_json_is_rejected(self) -> None:
        path = self.write(json.dumps(GOOD), "{not json")
        with self.assertRaisesRegex(ValueError, "line 2: invalid JSON"):
            load_reviews(path)


if __name__ == "__main__":
    unittest.main()
