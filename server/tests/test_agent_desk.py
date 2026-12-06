"""The dashboard's work from a shell (agent/desk.py): an agent makes, edits, approves and exports a worksheet with the
same commands the skill names, and the server applies the rules it applies to the screen."""

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from server.testing import RunningServer
from server.tests.test_agent_flow import Scripted, worker

AGENT = Path(__file__).parents[2] / "agent"
sys.path.insert(0, str(AGENT))
_spec = importlib.util.spec_from_file_location("ft_desk", AGENT / "desk.py")
desk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(desk)


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for patch in (mock.patch.dict(os.environ, {"FORTEACHERS_URL": f"http://127.0.0.1:{self.running.server.server_port}",
                                                   "FORTEACHERS_TOKEN": self.running.app.agent_token}),
                      mock.patch.object(desk, "ROOT", Path(self.folder.name)),
                      mock.patch.object(worker, "POLL_SECONDS", 1), mock.patch.object(worker, "say")):
            patch.start()
            self.addCleanup(patch.stop)
        stop = threading.Event()
        thread = threading.Thread(target=worker._loop, args=(1, Scripted(), stop), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(stop.set)

    def run_desk(self, *argv: str) -> tuple[int, str]:
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = desk.main(list(argv))
        return code, printed.getvalue()

    def made(self) -> tuple[str, Path]:
        """A worksheet with one generated draft, and the file an agent edits."""
        code, out = self.run_desk("new", "연습", "--text", "x-2=0")
        self.assertEqual(code, 0, out)
        identifier = json.loads(out)["id"]
        code, out = self.run_desk("make", identifier, "--audience", "m1s1")
        self.assertEqual(code, 0, out)
        code, out = self.run_desk("job", json.loads(out)["job"], "--wait", "60")
        self.assertEqual((code, json.loads(out)["state"]), (0, "completed"), out)
        code, out = self.run_desk("open", identifier)
        self.assertEqual(code, 0, out)
        self.assertIn("[초안]", out)
        return identifier, Path(self.folder.name) / ".forteachers" / "worksheets" / identifier / "worksheet.json"

    def test_an_agent_makes_edits_approves_and_exports_a_worksheet(self):
        identifier, file = self.made()
        self.assertIn(identifier[:desk.SHORT_ID], self.run_desk("list")[1])
        # A sentence is rewritten: saved as written, still a draft.
        worksheet = json.loads(file.read_text())
        step = next(b for b in worksheet["problems"][0]["solution"]["document"] if b["kind"] == "step")
        step["body"] = "양변에 같은 수를 더해 $x$만 남긴다."
        file.write_text(json.dumps(worksheet, ensure_ascii=False))
        code, out = self.run_desk("save", identifier)
        self.assertEqual(code, 0, out)
        saved = json.loads(file.read_text())
        self.assertEqual(next(b for b in saved["problems"][0]["solution"]["document"] if b["kind"] == "step")["body"],
                         "양변에 같은 수를 더해 $x$만 남긴다.")
        # Approval is the teacher's: refused without the flag, stored with it.
        saved["problems"][0]["solution"]["status"] = "approved"
        file.write_text(json.dumps(saved, ensure_ascii=False))
        code, out = self.run_desk("save", identifier)
        self.assertEqual(code, 5, out)
        code, out = self.run_desk("save", identifier, "--approve")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(file.read_text())["problems"][0]["solution"]["status"], "approved")
        code, out = self.run_desk("export", identifier, "pdf")
        self.assertEqual(code, 0, out)
        self.assertTrue(Path(out.strip()).read_bytes().startswith(b"%PDF"))

    def test_a_worksheet_is_named_by_the_start_of_its_id_or_its_title(self):
        code, out = self.run_desk("new", "중간고사 3반", "--text", "x+1=2")
        identifier = json.loads(out)["id"]
        for name in (identifier[:desk.SHORT_ID], "중간고사 3반", identifier):
            code, out = self.run_desk("open", name)
            self.assertEqual(code, 0, out)
            self.assertIn(f"id {identifier}", out)
        code, out = self.run_desk("open", "없는 해설지")
        self.assertEqual(code, 1, out)
        self.assertIn("맞는 해설지가 없어요", out)
        self.assertRegex(self.run_desk("list")[1], r"\(1문항, \d{4}-\d{2}-\d{2} \d{2}:\d{2}\)")

    def test_a_wrong_formula_written_by_the_agent_is_caught_and_takes_the_approval_off(self):
        identifier, file = self.made()
        worksheet = json.loads(file.read_text())
        worksheet["problems"][0]["solution"]["status"] = "approved"
        file.write_text(json.dumps(worksheet, ensure_ascii=False))
        self.assertEqual(self.run_desk("save", identifier, "--approve")[0], 0)
        worksheet = json.loads(file.read_text())
        solution = worksheet["problems"][0]["solution"]
        step = next(b for b in solution["document"] if b["kind"] == "step")
        step["latex"], step["edited"] = "x = 5", True
        file.write_text(json.dumps(worksheet, ensure_ascii=False))
        code, out = self.run_desk("save", identifier)
        self.assertEqual(code, 0, out)
        after = json.loads(file.read_text())["problems"][0]["solution"]
        self.assertEqual(after["status"], "draft")
        self.assertTrue(any(check["status"] != "pass" for check in after["checks"]), after["checks"])
        self.assertIn("approved → draft", out)

    def test_changing_the_problem_text_drops_its_explanation_and_going_back_restores_it(self):
        identifier, file = self.made()
        worksheet = json.loads(file.read_text())
        revision = worksheet["revision"]
        worksheet["problems"][0]["text"] = "x-3=0"
        file.write_text(json.dumps(worksheet, ensure_ascii=False))
        code, out = self.run_desk("save", identifier)
        self.assertEqual(code, 0, out)
        self.assertIsNone(json.loads(file.read_text())["problems"][0]["solution"])
        self.assertIn(str(revision), self.run_desk("versions", identifier)[1])
        code, out = self.run_desk("restore", identifier, str(revision))
        self.assertEqual(code, 0, out)
        self.assertIsNotNone(json.loads(file.read_text())["problems"][0]["solution"])

    def test_refusals_are_the_servers_own_sentences(self):
        code, out = self.run_desk("open", "0" * 32)
        self.assertEqual(code, 1)
        self.assertIn("서버가 받지 않았어요", out)
        identifier = json.loads(self.run_desk("new", "빈 해설지")[1])["id"]
        self.assertEqual(self.run_desk("delete", identifier)[0], 5)
        self.assertEqual(self.run_desk("delete", identifier, "--yes")[0], 0)
