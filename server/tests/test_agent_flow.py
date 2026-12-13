"""One problem made end to end the way a local installation makes it: the server asks, a worker on the same
machine answers over the agent routes with the worker script's own client code, and the pipeline checks."""

import importlib.util
import json
import os
import threading
import unittest
from pathlib import Path
from unittest import mock

from server.testing import RunningServer, terminal
from server.tests.test_harness import Remote

_spec = importlib.util.spec_from_file_location("ft_worker", Path(__file__).parents[2] / "agent" / "worker.py")
worker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(worker)


class _Request:
    def __init__(self, request: dict):
        self.full_url = "agent"
        self.data = json.dumps({"model": "scripted", "text": {"format": {"name": request["stage"] + "_response"}},
                                "input": [{}, {"content": [{"text": request["input"]}]}]}).encode()


class Scripted:
    """Answers each stage like test_harness.Remote does for `x-2=0`, through the worker's backend interface."""

    name = "scripted"

    def __init__(self, bad_narrations: int = 0):
        self.remote = Remote(bad_narrations=bad_narrations)
        self.stages: list[str] = []
        self.repairs: list[str] = []
        self.lock = threading.Lock()

    def answer(self, request: dict, _image) -> dict:
        with self.lock:
            self.stages.append(request["stage"])
            if "repair_feedback" in request["input"]:
                self.repairs.append(request["stage"])
            body = json.loads(self.remote(_Request(request), None).read(1 << 20))
        return {"output": json.loads(body["output"][0]["content"][0]["text"]), "model": "scripted",
                "usage": {"input_tokens": 100, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 40}}}


class AgentFlowTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        environment = mock.patch.dict(os.environ, {"FORTEACHERS_URL": f"http://127.0.0.1:{self.running.server.server_port}",
                                                   "FORTEACHERS_TOKEN": self.running.app.agent_token})
        environment.start()
        self.addCleanup(environment.stop)
        poll = mock.patch.object(worker, "POLL_SECONDS", 1)
        poll.start()
        self.addCleanup(poll.stop)

    def start_worker(self, engine) -> None:
        stop = threading.Event()
        thread = threading.Thread(target=worker._loop, args=(1, engine, stop), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(stop.set)

    def generate(self) -> tuple[list[dict], dict]:
        browser = self.running.browser
        worksheet = browser.source(browser.worksheet(), b"x-2=0")
        worksheet["problems"][0]["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        result = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                 {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        self.assertEqual(result.status, 202, result.data)
        stream = browser.events(result.data["jobId"])
        try:
            notifications = terminal(stream)
        finally:
            stream.close()
        return notifications, browser.request("GET", f"/api/worksheets/{worksheet['id']}").data

    def test_a_worker_answers_every_stage_and_the_checked_draft_is_stored(self):
        engine = Scripted()
        with mock.patch.object(worker, "say"):
            self.start_worker(engine)
            notifications, worksheet = self.generate()
        self.assertEqual(notifications[-1]["state"], "completed", notifications)
        solution = worksheet["problems"][0]["solution"]
        self.assertEqual((solution["finalAnswer"], solution["status"]), ("$x = 2$", "draft"))
        self.assertTrue(any(check["status"] == "pass" for check in solution["checks"]))
        self.assertLessEqual({"extract", "explore", "narrate"}, set(engine.stages))
        status = self.running.browser.request("GET", "/api/agent/status").data
        self.assertEqual((status["provider"], status["connected"], status["waiting"], status["answering"]),
                         ("agent", True, 0, 0))

    def test_a_rejected_answer_comes_back_to_the_worker_as_a_repair_request(self):
        import tempfile
        engine = Scripted(bad_narrations=1)
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "usage.jsonl"
            with mock.patch.object(worker, "say"), mock.patch.object(worker, "LOG", log):
                self.start_worker(engine)
                notifications, worksheet = self.generate()
            self.assertEqual(notifications[-1]["state"], "completed", notifications)
            self.assertEqual(worksheet["problems"][0]["solution"]["status"], "draft")
            self.assertIn("narrate", engine.repairs)
            # Every answered request is one usage line, and the lines add up to one problem with its repair.
            self.assertNotIn("x-2=0", log.read_text())
            summary = worker.summarize(worker.read_lines(log))
        self.assertEqual(summary["total"]["calls"], len(engine.stages))
        self.assertEqual(len(summary["problems"]), 1)
        self.assertTrue(next(iter(summary["problems"].values()))["narrated"])
        self.assertEqual(summary["stages"]["narrate"]["repairs"], len([s for s in engine.repairs if s == "narrate"]))
        self.assertEqual((summary["total"]["input"], summary["total"]["cached"]),
                         (100 * len(engine.stages), 40 * len(engine.stages)))
        self.assertEqual(summary["stages"]["extract"]["models"], {"scripted": 1})

    def test_the_request_files_and_the_answer_command_make_the_same_exchange_by_hand(self):
        import contextlib
        import io
        import tempfile
        engine = Scripted()
        done = threading.Event()
        results: list = []

        def run_job() -> None:
            results.append(self.generate())
            done.set()

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(worker, "ROOT", Path(folder)):
            job = threading.Thread(target=run_job, daemon=True)
            job.start()
            while not done.is_set():
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    code = worker.main(["next", "--wait", "1"])
                if code != 0:
                    continue
                laid_out = json.loads(printed.getvalue())
                request = {"stage": laid_out["stage"], "input": Path(laid_out["input"]).read_text()}
                self.assertTrue(Path(laid_out["instructions"]).read_text().strip())
                self.assertEqual(json.loads(Path(laid_out["schema"]).read_text())["type"], "object")
                Path(laid_out["write_answer_to"]).write_text(json.dumps(engine.answer(request, None)["output"]))
                self.assertEqual(laid_out["then_run"], f"./ft answer {laid_out['id']} {laid_out['write_answer_to']}")
                sent = Path(laid_out["write_answer_to"]).read_text()
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    self.assertEqual(worker.main(["answer", laid_out["id"], laid_out["write_answer_to"]]), 0)
                # An answered request leaves the open ones and is kept, with its answer, where the output says.
                self.assertFalse(Path(laid_out["input"]).exists())
                answered = Path(folder) / ".forteachers" / "requests" / "answered" / laid_out["id"]
                self.assertEqual((answered / "input.json").read_text(), request["input"])
                self.assertEqual((answered / "answer.json").read_text(), sent)
                self.assertTrue(said.getvalue().startswith("보냈어요. "), said.getvalue())
                self.assertIn(f"보낸 요청과 답은 {answered} 에 남아 있어요", said.getvalue())
            job.join(10)
            # The hand exchange is measured too: each answer is a usage line, without token counts or the problem.
            log = Path(folder) / ".forteachers" / "usage.jsonl"
            self.assertNotIn("x-2=0", log.read_text())
            lines = worker.read_lines(log)
            self.assertEqual({line["backend"] for line in lines}, {"skill"})
            self.assertTrue(all(line["input_tokens"] is None and line["input_chars"] > 0 for line in lines))
            self.assertLessEqual({"extract", "explore", "narrate"}, {line["stage"] for line in lines})
        notifications, worksheet = results[0]
        self.assertEqual(notifications[-1]["state"], "completed", notifications)
        self.assertEqual(worksheet["problems"][0]["solution"]["finalAnswer"], "$x = 2$")


REQUEST = {"id": "r1", "stage": "narrate", "instructions": "do", "input": "{}", "schema": {"type": "object"},
           "request_key": "w:p1:narrate:initial"}


class HandExchangeTests(unittest.TestCase):
    """`./ft next` and `./ft answer` against a scripted server: the worker's name, the verdict, the kept folders."""

    def setUp(self):
        import tempfile
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.calls: list[tuple[str, str]] = []
        self.request, self.said = dict(REQUEST), b"{}"
        for patch in (mock.patch.object(worker, "ROOT", self.root), mock.patch.object(worker, "call", self.call),
                      mock.patch.object(worker, "LOG", None)):
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, method: str, path: str, _body=None, **_):
        self.calls.append((method, path))
        if method == "GET":
            return 200, json.dumps(self.request).encode(), "application/json"
        return 200, self.said, "application/json"

    def run_worker(self, *argv: str) -> tuple[int, str]:
        import contextlib
        import io
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = worker.main([*argv, *(("--log", "off") if argv[0] == "answer" else ())])
        return code, printed.getvalue()

    def exchange(self, *worker_name: str, output: dict | None = None) -> str:
        code, out = self.run_worker("next", "--wait", "0", *worker_name)
        self.assertEqual(code, 0, out)
        laid_out = json.loads(out)
        Path(laid_out["write_answer_to"]).write_text(json.dumps(output or {"ok": True}))
        code, out = self.run_worker(*laid_out["then_run"].split()[1:])
        self.assertEqual(code, 0, out)
        return out

    def test_the_command_to_answer_with_carries_the_workers_name(self):
        self.exchange("--worker", "skill-2")
        self.assertEqual([path.split("worker=")[1].split("&")[0] for _, path in self.calls], ["skill-2", "skill-2"])
        out = self.run_worker("next", "--wait", "0")[1]
        self.assertNotIn("--worker", json.loads(out)["then_run"])  # the default name needs no option

    def test_the_servers_verdict_is_said_when_it_gives_one(self):
        for said, expected in ((b"{}", "서버가 검사하고, 고칠 것이 있으면 다음 요청(repair)으로 돌아와요"),
                               (b"", "서버가 검사하고"),
                               (b'{"verdict": "pending"}', "서버가 검사하고"),
                               (b'{"verdict": "accepted"}', "통과했어요"),
                               ('{"verdict": "rejected", "reason": "2단계의 식이 답과 달라요"}'.encode(),
                                "반려됐어요: 2단계의 식이 답과 달라요 — 다시 요청으로 돌아와요")):
            self.said = said
            out = self.exchange()
            self.assertIn(expected, out.splitlines()[0], said)
            self.assertIn("./ft next", out.splitlines()[0])

    def test_a_repair_request_names_the_answer_sent_before_and_old_folders_are_dropped(self):
        self.exchange(output={"body": "첫 답"})
        self.request = {**REQUEST, "id": "r2", "request_key": "w:p1:narrate:repair",
                        "input": '{"repair_feedback": ["고쳐 주세요"]}'}
        laid_out = json.loads(self.run_worker("next", "--wait", "0")[1])
        self.assertTrue(laid_out["repair"])
        self.assertEqual(json.loads(Path(laid_out["previous_answer"]).read_text()), {"body": "첫 답"})
        # Another problem's repair has no earlier answer here (another worker may have written it).
        self.request = {**self.request, "id": "r3", "request_key": "w:p2:narrate:repair"}
        self.assertNotIn("previous_answer", json.loads(self.run_worker("next", "--wait", "0")[1]))
        with mock.patch.object(worker, "ANSWERED_KEPT", 2):
            for index in range(4, 7):
                self.request = {**REQUEST, "id": f"r{index}"}
                self.exchange()
        answered = self.root / ".forteachers" / "requests" / "answered"
        self.assertEqual(len(list(answered.iterdir())), 2)
        self.assertTrue((answered / "r6" / "answer.json").is_file())


class ClaudeSplitTests(unittest.TestCase):
    """What the Claude backend puts in the cached system prompt and what stays in the user text."""

    def test_shared_keys_follow_the_instructions_and_the_rest_stays_the_input(self):
        request = {"instructions": "Read.", "shared": ["verifier_contract", "audience_guide", "method_catalog"],
                   "input": json.dumps({"problem_text": "x-2=0", "verifier_contract": {"v": 1},
                                        "audience_guide": ["중1"]}, ensure_ascii=False)}
        system, text = worker.Claude._split(request)
        self.assertTrue(system.startswith("Read.\n\n"))
        self.assertEqual(json.loads(system[system.index("{"):]), {"verifier_contract": {"v": 1},
                                                                  "audience_guide": ["중1"]})
        # the server's order, most stable first, so a semester's standards come after the contract
        self.assertEqual(list(json.loads(system[system.index("{"):])), ["verifier_contract", "audience_guide"])
        self.assertEqual(json.loads(text), {"problem_text": "x-2=0"})

    def test_a_request_with_nothing_shared_or_no_json_goes_as_it_is(self):
        for request in ({"instructions": "Read.", "input": '{"problem_text": "x"}'},
                        {"instructions": "Read.", "input": '{"problem_text": "x"}', "shared": ["open_contract"]},
                        {"instructions": "Read.", "input": "not json", "shared": ["open_contract"]},
                        {"instructions": "Read.", "input": '{"open_contract": 1}', "shared": ["open_contract"]}):
            self.assertEqual(worker.Claude._split(request), ("Read.", request["input"]))


    def test_a_repair_keeps_the_first_calls_system_prompt_and_reads_its_sentence_with_the_input(self):
        from stage_execution import REPAIR_TASK
        self.assertEqual(worker.Claude.REPAIR_TASK, REPAIR_TASK)
        context = {"problem_text": "x-2=0", "verifier_contract": {"v": 1}}
        first = {"instructions": "Read. Strings stay strings.", "shared": ["verifier_contract"],
                 "input": json.dumps(context)}
        repair = {**first, "instructions": "Read." + REPAIR_TASK + " Strings stay strings.",
                  "input": json.dumps({**context, "repair_feedback": {"issues": ["x"]}})}
        (system, _), (again, text) = worker.Claude._split(first), worker.Claude._split(repair)
        self.assertEqual(again, system)  # the cache the first call wrote is read
        self.assertTrue(text.startswith(REPAIR_TASK.strip() + "\n\n"))
        self.assertEqual(json.loads(text[text.index("{"):]), {"problem_text": "x-2=0", "repair_feedback": {"issues": ["x"]}})
        bare = worker.Claude._split({"instructions": "Read." + REPAIR_TASK, "input": "{}"})
        self.assertEqual(bare, ("Read.", REPAIR_TASK.strip() + "\n\n{}"))

class UsageReportTests(unittest.TestCase):
    """`./ft report`: usage lines added up per stage and per problem."""

    @staticmethod
    def line(stage, key, *, repair=False, error=None, kept=True, tokens=(1000, 100, 600), model="claude-sonnet-5-5"):
        return {"at": "2026-12-05T10:00:00", "stage": stage, "key": key, "repair": repair, "error": error,
                "kept": kept, "seconds": 10.0, "model": model, "backend": "claude",
                "input_tokens": tokens and tokens[0], "output_tokens": tokens and tokens[1],
                "cached_tokens": tokens and tokens[2]}

    def test_requests_group_into_problems_by_their_key_and_pages_stay_apart(self):
        lines = [self.line("transcribe", "job1:page-1:transcribe:initial"),
                 self.line("extract", "a1:b2:extract:open:initial"),
                 self.line("explore", "a1:b2:explore:open:initial"),
                 self.line("narrate", "a1:b2:narrate:initial", error="incomplete"),
                 self.line("narrate", "a1:b2:narrate:repair", repair=True),
                 self.line("extract", "c3:extract:initial", tokens=None, model=None),
                 self.line("narrate", "c3:narrate:repair2", repair=True, kept=False)]
        summary = worker.summarize(lines)
        self.assertEqual(summary["problems"], {"a1:b2": {"calls": 4, "narrated": True},
                                               "c3": {"calls": 2, "narrated": False}})
        narrate = summary["stages"]["narrate"]
        self.assertEqual((narrate["calls"], narrate["repairs"], narrate["failed"], narrate["refused"]), (3, 2, 1, 1))
        extract = summary["stages"]["extract"]
        self.assertEqual((extract["measured"], extract["input"], extract["models"]),
                         (1, 1000, {"claude-sonnet-5-5": 1, "claude": 1}))
        self.assertEqual(summary["total"]["calls"], 7)
        text = worker.render(summary)
        self.assertIn("문항 2개 (해설 단계까지 답한 문항 1개) · 쪽 읽기 1회", text)
        self.assertIn("환산가는 같은 토큰을 API 정가로 셈한 값", text)
        self.assertIn("토큰 수를 모르는 요청 1개", text)
        self.assertLess(text.index("transcribe"), text.index("extract"))

    def test_a_line_is_priced_by_its_model_family_with_cached_and_written_input_apart(self):
        line = {**self.line("explore", "p:explore:initial", tokens=(1_000_000, 100_000, 400_000)), "write_tokens": 100_000}
        # 400k cached at $0.10, 100k written at $2.50, 500k fresh at $2.00, 100k out at $10.00 (Sonnet 5.5)
        self.assertAlmostEqual(worker.price(line), 0.04 + 0.25 + 1.00 + 1.00)
        self.assertAlmostEqual(worker.price({**line, "model": "haiku"}), 0.004 + 0.0125 + 0.05 + 0.05)
        self.assertIsNone(worker.price({**line, "model": "replay"}))
        self.assertIsNone(worker.price({**line, "input_tokens": None}))

    def test_the_worker_prices_are_the_engine_ledger_prices(self):
        from ledger import PRICES
        for family, rates in worker.PRICES.items():
            self.assertEqual({key: float(value) for key, value in PRICES[f"claude-{family}-5-5"].items()}, rates)

    def test_subscription_use_is_the_rise_of_each_window_and_restarts_when_the_window_resets(self):
        def at(key, five, week, resets="r1"):
            return {**self.line("explore", f"{key}:explore:initial"),
                    "limits": {"five_hour": {"utilization": five, "resets_at": resets},
                               "seven_day": {"utilization": week, "resets_at": "w1"}}}
        lines = [at("p1", 0.10, 0.30), at("p1", 0.12, 0.31), at("p2", 0.15, 0.32),
                 at("p2", 0.01, 0.33, resets="r2"), at("p3", 0.03, 0.34, resets="r2"), self.line("extract", "p3:extract:initial")]
        limits = worker.summarize(lines)["limits"]
        self.assertAlmostEqual(limits["five_hour"]["rise"], 0.07)  # 0.05 before the reset, 0.02 after
        self.assertAlmostEqual(limits["seven_day"]["rise"], 0.04)
        text = worker.render(worker.summarize(lines), per_set=30)
        self.assertIn("5시간 창: +7.0%p (읽은 값 5개) · 문항당 +2.3%p · 30문항 1회분 환산 +70.0%p", text)
        self.assertIn("주간: +4.0%p", text)
        self.assertNotIn("구독 한도", worker.render(worker.summarize(lines[-1:])))

    def test_plan_snapshots_around_the_logged_calls_give_each_windows_rise(self):
        text = ("You are currently using your subscription\n\nCurrent session: 15% used · resets Dec 6 at 3am (Asia/Seoul)\n"
                "Current week (all models): 54% used · resets Dec 10 at 12am (Asia/Seoul)\n"
                "Current week (Fable): 67% used · resets Dec 10 at 12am (Asia/Seoul)\n\nLast 24h · 997 requests")
        windows = worker.read_plan(text)
        self.assertEqual(windows["session"], {"used": 15.0, "resets": "Dec 6 at 3am (Asia/Seoul)"})
        self.assertEqual(set(windows), {"session", "week", "week:Fable"})
        snapshots = [{"at": "2026-12-05T09:00:00", "windows": {"session": {"used": 90, "resets": "a"}}},
                     {"at": "2026-12-05T09:59:00", "windows": {"session": {"used": 15, "resets": "3am"},
                                                                 "week": {"used": 54, "resets": "w"}}},
                     {"at": "2026-12-05T10:30:00", "windows": {"session": {"used": 24, "resets": "2:59am"},
                                                                 "week": {"used": 51, "resets": "w"}}}]
        lines = [self.line("explore", f"p{i}:explore:initial") for i in range(3)]
        plan = worker.plan_rise(snapshots, "2026-12-05T10:00:00", "2026-12-05T10:00:00")
        self.assertEqual(plan["windows"]["session"], {"from": 15, "to": 24, "rise": 9})
        self.assertIsNone(plan["windows"]["week"]["rise"])  # went down: a new window
        text = worker.render(worker.summarize(lines), per_set=30, plan=plan)
        self.assertIn("5시간 창: 15% → 24% (+9%p) · 문항당 +3.00%p · 30문항 1회분 환산 +90%p", text)
        self.assertIsNone(worker.plan_rise(snapshots, "2026-12-05T08:00:00", "2026-12-05T10:00:00"))

    def test_the_claude_stream_reading_keeps_only_a_window_with_a_number(self):
        self.assertEqual(worker._limit_reading({"rateLimitType": "five_hour", "utilization": 0.4, "resetsAt": 9}),
                         ("five_hour", {"utilization": 0.4, "resets_at": 9}))
        self.assertIsNone(worker._limit_reading({"rateLimitType": "five_hour", "status": "allowed"}))
        self.assertIsNone(worker._limit_reading("allowed"))

    def test_report_reads_the_file_skips_broken_lines_and_says_when_there_is_none(self):
        import contextlib
        import io
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "usage.jsonl"
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(worker.main(["report", str(log)]), 3)
            self.assertIn("사용량 기록이 없어요", printed.getvalue())
            log.write_text(json.dumps(self.line("extract", "p:extract:initial")) + "\nnot json\n{}\n")
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                self.assertEqual(worker.main(["report", str(log), "--json"]), 0)
            self.assertEqual(json.loads(printed.getvalue())["total"]["calls"], 1)
            self.assertIsNone(worker.log_path("off"))


class NoAgentTests(unittest.TestCase):
    def test_a_job_nobody_answers_ends_and_says_to_connect_an_agent(self):
        running = RunningServer()
        self.addCleanup(running.close)
        running.app.broker.wait_for_agent = 0.3
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"x-2=0")
        worksheet["problems"][0]["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        result = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                 {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        stream = browser.events(result.data["jobId"])
        try:
            last = terminal(stream)[-1]
        finally:
            stream.close()
        self.assertEqual(last["state"], "failed", last)
        self.assertEqual(last["missed"][0]["problemId"], worksheet["problems"][0]["id"], last)
        self.assertIn("연결된 에이전트가 없어", last["message"])


if __name__ == "__main__":
    unittest.main()
