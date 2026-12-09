"""How ./ft writes to a terminal (agent/term.py): colour and tables on a terminal only, plain text for what an agent
reads through a pipe, Hangul counted as two columns."""

import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[2] / "agent"))
import term
import worker


class Terminal(io.StringIO):
    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


class TermTests(unittest.TestCase):
    def test_colour_follows_the_stream_and_the_environment(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(term.enabled(Terminal()))
            self.assertFalse(term.enabled(io.StringIO()))  # a pipe or a file: what an agent reads
        with mock.patch.dict(os.environ, {"NO_COLOR": "1"}, clear=True):
            self.assertFalse(term.enabled(Terminal()))
        with mock.patch.dict(os.environ, {"TERM": "dumb"}, clear=True):
            self.assertFalse(term.enabled(Terminal()))
        with mock.patch.dict(os.environ, {"FORCE_COLOR": "1"}, clear=True):
            self.assertTrue(term.enabled(io.StringIO()))
            self.assertEqual(term.paint("x", "red", stream=io.StringIO()), "\x1b[31mx\x1b[0m")

    def test_hangul_takes_two_columns_and_tables_line_up(self):
        self.assertEqual(term.width("예제 문제지"), 11)
        self.assertEqual(term.fit("예제 문제지", 6), "예제…")
        with mock.patch.dict(os.environ, {}, clear=True):
            lines = term.table(["ID", "제목"], [["ab", "예제"], ["abcd", "x"]], stream=io.StringIO()).splitlines()
        self.assertEqual(lines, ["ID    제목", "ab    예제", "abcd  x"])

    def test_marks_fall_back_to_ascii(self):
        class Latin(io.StringIO):
            encoding = "latin-1"
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(term.mark("ok", Latin()), "v")
            self.assertEqual(term.mark("fail", io.StringIO()), "✗")

    def test_a_logged_request_keeps_its_plain_shape_off_a_terminal(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(worker.stage_line("explore", "답함", 12.4, True), "[explore] 답함 · 12초")
            self.assertEqual(worker.stage_line("narrate", "답함", 3, False), "[narrate] 답함 · 3초 · 서버가 받지 않음")


if __name__ == "__main__":
    unittest.main()
