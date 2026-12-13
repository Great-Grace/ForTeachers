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
        # A worksheet the local lookup did not find: the cause and the next step, not blamed on the server.
        code, out = self.run_desk("open", "0" * 32)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"'{'0' * 32}'에 맞는 해설지가 없어요.",
                                            "다음: ./ft list 로 ID(앞 8글자)나 제목을 확인해 주세요."])
        identifier = json.loads(self.run_desk("new", "빈 해설지")[1])["id"]
        # A real refusal: the server's own sentence, then what to do.
        code, out = self.run_desk("page", identifier, "9")
        self.assertEqual(code, 1, out)
        self.assertRegex(out.splitlines()[0], r"^서버가 받지 않았어요: .+ \(4\d\d\)$")
        self.assertTrue(out.splitlines()[1].startswith("다음: "), out)
        self.assertEqual(self.run_desk("delete", identifier)[0], 5)
        self.assertEqual(self.run_desk("delete", identifier, "--yes")[0], 0)

    def test_the_next_step_follows_the_refusals_code_not_its_status(self):
        identifier, file = self.made()
        # Nothing approved (409): review and the teacher's approval, not the save conflict's step.
        code, out = self.run_desk("export", identifier, "pdf")
        self.assertEqual(code, 1, out)
        self.assertRegex(out.splitlines()[0], r"^서버가 받지 않았어요: 승인한 문항이 없어요.+ \(409\)$")
        self.assertIn(f"./ft save {identifier} --approve", out.splitlines()[1])
        self.assertIn("승인은 선생님이 정해요", out.splitlines()[1])
        self.assertNotIn("다른 곳에서 먼저 저장", out)
        # A save from an old copy (409 too) keeps its own step, with the worksheet's id written in.
        stale = file.read_text()
        worksheet = json.loads(stale)
        worksheet["title"] = "연습 2"
        file.write_text(json.dumps(worksheet, ensure_ascii=False))
        self.assertEqual(self.run_desk("save", identifier)[0], 0)
        file.write_text(stale)
        code, out = self.run_desk("save", identifier)
        self.assertEqual(code, 1, out)
        self.assertEqual(out.splitlines()[1], f"다음: 다른 곳에서 먼저 저장했어요. ./ft open {identifier} 로 새 판을 받아 "
                                              "다시 고친 뒤 저장해 주세요.")

    def test_making_without_an_audience_names_the_option_and_its_values(self):
        identifier = json.loads(self.run_desk("new", "연습", "--text", "x-2=0")[1])["id"]
        code, out = self.run_desk("make", identifier)
        self.assertEqual(code, 1, out)
        self.assertRegex(out.splitlines()[0], r"^서버가 받지 않았어요: 해설 대상.+ \(422\)$")
        step = out.splitlines()[1]
        self.assertIn(f"./ft make {identifier} --audience", step)
        for name in ("m1s1", "h2", "h3=고3·수능"):
            self.assertIn(name, step)
        # A value that is no audience is refused before anything is sent, with the values.
        printed = io.StringIO()
        with contextlib.redirect_stderr(printed), self.assertRaises(SystemExit) as stopped:
            self.run_desk("make", identifier, "--audience", "고3")
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("h3", printed.getvalue())

    def test_the_audiences_are_the_servers_and_the_engines(self):
        from engine.curriculum_levels import AUDIENCES

        from server.models import AUDIENCE_IDS
        self.assertEqual(tuple(desk.AUDIENCES), AUDIENCE_IDS)
        self.assertEqual(desk.AUDIENCES, {entry["id"]: entry["label"] for entry in AUDIENCES})
        self.assertIn("--audience", (AGENT.parent / "ft").read_text())

    def test_an_explained_problem_is_made_again_only_with_again(self):
        # 2026-12-13: six explained problems were made in full and then dropped as "changed"; now the job is refused
        # before any call, and --again removes the explanation first.
        identifier, _file = self.made()
        code, out = self.run_desk("make", identifier)
        self.assertEqual(code, 1, out)
        self.assertRegex(out.splitlines()[0], r"이미 해설이 있는 문항이에요: 1번.+\(409\)$")
        self.assertIn(f"./ft make {identifier} 번호 --again", out.splitlines()[1])
        code, out = self.run_desk("make", identifier, "--again")
        self.assertEqual(code, 0, out)
        code, out = self.run_desk("job", json.loads(out)["job"], "--wait", "60")
        self.assertEqual((code, json.loads(out)["state"]), (0, "completed"), out)

    def test_make_picks_one_electives_problem_by_subject_and_number(self):
        from agent.desk import picked
        calculus, geometry = {"number": "29", "subject": "미적분"}, {"number": "29", "subject": "기하"}
        self.assertTrue(picked(calculus, {"미적분:29"}))
        self.assertFalse(picked(geometry, {"미적분:29"}))
        self.assertTrue(picked(geometry, {"29"}))  # a bare number still takes every subject's 29
        self.assertFalse(picked({"number": "8"}, {"미적분:8"}))

    def test_a_repeated_number_is_told_apart_by_its_subject(self):
        problems = [{"id": f"p{index}", "number": "23", "subject": subject, "text": "문제", "confirmed": True, "solution": None}
                    for index, subject in enumerate(("확률과 통계", "미적분", ""))]
        text = desk.outline({"title": "모의고사", "id": "w", "revision": 1, "frame": "standard", "audience": "h3",
                             "problems": problems})
        self.assertIn("## 확률과 통계 23번  [해설 없음]  problems[].id = p0", text)
        self.assertIn("## 미적분 23번  [해설 없음]  problems[].id = p1", text)
        self.assertIn("\n## 23번  [해설 없음]  problems[].id = p2", text)
        # A job's missed problems carry the same name, not only an id.
        state = {"state": "failed", "kind": "generate", "completed": 3, "total": 3, "message": "", "worksheetId": "w",
                 "missed": [{"problemId": "p1", "reason": "failed", "cause": "unknown", "message": "다시 만들어 주세요."}]}
        answers = {"/api/jobs/j": state, "/api/worksheets/w": {"problems": problems}}
        with mock.patch.object(desk, "call", side_effect=lambda _method, path, *_, **__: answers[path]):
            code, out = self.run_desk("job", "j")
        self.assertEqual(code, 1, out)
        self.assertEqual(json.loads(out)["missed"][0]["problem"], "미적분 23번")

    def test_a_wrong_file_path_leaves_no_empty_worksheet_behind(self):
        code, out = self.run_desk("new", "제목", str(Path(self.folder.name) / "없는 문제지.pdf"))
        self.assertEqual(code, 1, out)
        self.assertIn("파일이 없어요(", out)
        self.assertIn("다음: ", out)
        self.assertEqual(self.run_desk("list")[1], "해설지가 아직 없어요. ./ft new 로 만들 수 있어요.\n")

    def test_an_edited_file_that_is_not_json_is_named_by_line_with_the_next_step(self):
        identifier = json.loads(self.run_desk("new", "연습", "--text", "x-2=0")[1])["id"]
        broken = Path(self.folder.name) / "worksheet.json"
        broken.write_text('{"revision": 1,\n "title": "x"\n "problems": []}')
        code, out = self.run_desk("save", identifier, str(broken))
        self.assertEqual(code, 2, out)
        self.assertIn("JSON이 아니에요(3번째 줄", out)
        self.assertIn(f"다음: ./ft open {identifier}", out)
        self.assertNotIn("Expecting", out)
