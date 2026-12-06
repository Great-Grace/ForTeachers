"""Development CLI providers, exercised against fake executables so no subscription call is made."""
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_providers import (
    ClaudeCLIProvider,
    CommandCodeCLIProvider,
    OpenCodeCLIProvider,
    dev_provider,
)
from contracts import CallSpec, GenerationRequest, RouteSpec, decode_wire
from pipeline import HarnessPipeline
from providers import ReplayProvider

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


def spec(image_path=None, stage="crosscheck"):
    payload = {"input": [{"role": "developer", "content": [{"type": "input_text", "text": "Solve it."}]},
                         {"role": "user", "content": [{"type": "input_text", "text": "{\"problem\": \"x+1=3\"}"}]}]}
    if image_path:
        payload["image_path"] = image_path
    return CallSpec(stage, RouteSpec(stage, "gpt-6.1-sol", "low", 8000, 1000), payload, SCHEMA, "key")


class FakeCLI:
    """A python script standing in for the CLI: records argv and stdin, then prints a canned reply."""

    def __init__(self, directory: Path, stdout: str, exit_code: int = 0, sleep: float = 0):
        self.record = directory / "record.json"
        self.path = directory / "fake-cli"
        self.path.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import json, sys, time
            time.sleep({sleep})
            json.dump({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}}, open({str(self.record)!r}, "w"))
            sys.stdout.write({stdout!r})
            sys.exit({exit_code})
            """))
        self.path.chmod(self.path.stat().st_mode | stat.S_IXUSR)

    def seen(self) -> dict:
        return json.loads(self.record.read_text())


def claude_reply(output, usage=None, subtype="success"):
    events = [{"type": "system"}, {"type": "result", "subtype": subtype, "is_error": subtype != "success",
                                   "structured_output": output, "modelUsage": {"claude-sonnet-5-5": {}},
                                   "usage": usage or {"input_tokens": 3, "cache_read_input_tokens": 100,
                                                      "cache_creation_input_tokens": 20, "output_tokens": 9}}]
    return "\n".join(json.dumps(e) for e in events) + "\n"


class ClaudeCLIProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_structured_output_becomes_stage_output_with_isolated_flags(self):
        fake = FakeCLI(self.dir, claude_reply({"answer": "2"}))
        result = ClaudeCLIProvider(executable=str(fake.path)).invoke(spec())
        self.assertEqual((result.status, result.output, result.model), ("completed", {"answer": "2"}, "claude-sonnet-5-5"))
        self.assertEqual(result.usage["input_tokens"], 123)
        self.assertEqual(result.usage["input_tokens_details"]["cached_tokens"], 100)
        seen = fake.seen()
        argv = seen["argv"]
        # Developer text is the system prompt; no tools, settings, MCP servers or saved sessions.
        self.assertEqual(argv[argv.index("--system-prompt") + 1], "Solve it.")
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertIn("--no-session-persistence", argv)
        self.assertEqual(json.loads(argv[argv.index("--json-schema") + 1]), SCHEMA)
        message = json.loads(seen["stdin"])["message"]
        self.assertEqual(message["content"], [{"type": "text", "text": "{\"problem\": \"x+1=3\"}"}])

    def test_image_is_sent_as_a_base64_block(self):
        image = self.dir / "page.png"
        image.write_bytes(b"\x89PNG fake")
        fake = FakeCLI(self.dir, claude_reply({"answer": "2"}))
        ClaudeCLIProvider(executable=str(fake.path)).invoke(spec(str(image), stage="transcribe"))
        block = json.loads(fake.seen()["stdin"])["message"]["content"][1]
        self.assertEqual((block["type"], block["source"]["media_type"]), ("image", "image/png"))

    def test_failures_are_classified_not_raised(self):
        cases = [("", 1, "network"), (claude_reply(None), 0, "incomplete"),
                 (claude_reply({"answer": "2"}, subtype="error_max_turns"), 0, "incomplete"), ("not json", 0, "incomplete")]
        for index, (stdout, exit_code, code) in enumerate(cases):
            with self.subTest(case=index):
                (self.dir / str(index)).mkdir()
                fake = FakeCLI(self.dir / str(index), stdout, exit_code=exit_code)
                result = ClaudeCLIProvider(executable=str(fake.path)).invoke(spec())
                self.assertEqual((result.status, result.error_code, result.output), ("failed", code, None))

    def test_timeout(self):
        fake = FakeCLI(self.dir, claude_reply({"answer": "2"}), sleep=5)
        result = ClaudeCLIProvider(executable=str(fake.path), timeout=0.5).invoke(spec())
        self.assertEqual((result.status, result.error_code), ("failed", "timeout"))

    def test_a_spent_subscription_window_is_a_quota_failure(self):
        fake = FakeCLI(self.dir, "You've hit your 5-hour limit · resets 3:50am\n", exit_code=1)
        result = ClaudeCLIProvider(executable=str(fake.path)).invoke(spec())
        self.assertEqual((result.status, result.error_code), ("failed", "quota"))


class ClaudeSplitTests(unittest.TestCase):
    def test_split_routes_reading_stages_to_haiku_and_the_rest_to_sonnet(self):
        provider = ClaudeCLIProvider("split")
        self.assertEqual([provider._model_for(s) for s in ("extract", "classify", "revise", "explore", "crosscheck", "narrate")],
                         ["haiku", "haiku", "haiku", "sonnet", "sonnet", "sonnet"])
        self.assertEqual(ClaudeCLIProvider("opus")._model_for("extract"), "opus")
        command = provider._command(spec(stage="extract"), "s", "u", "{}", False)
        self.assertEqual(command[command.index("--model") + 1], "haiku")


def opencode_reply(text, error=None):
    events = [{"type": "step_start", "part": {}}]
    if error:
        events.append({"type": "error", "error": {"name": "APIError", "data": {"message": error}}})
    else:
        events += [{"type": "text", "part": {"text": "thinking aloud"}},
                   {"type": "step_finish", "part": {"tokens": {"input": 40, "output": 2, "reasoning": 3, "cache": {"read": 10}}}},
                   {"type": "text", "part": {"text": text}},
                   {"type": "step_finish", "part": {"tokens": {"input": 60, "output": 8, "reasoning": 4, "cache": {"read": 0}}}}]
    return "\n".join(json.dumps(e) for e in events) + "\n"


def cli_result_failed(message):
    from contracts import ProviderResult
    return ProviderResult(None, status="failed", error_code="network", error_message=message)


class OpenCodeCLIProviderTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"FORTEACHERS_OPENCODE_MIN_INTERVAL": "0"}))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def fake(self, stdout):
        """Also records the working-directory config and the environment the CLI starts with."""
        record, path = self.dir / "record.json", self.dir / "fake-opencode"
        path.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import json, os, sys
            json.dump({{"argv": sys.argv[1:], "stdin": sys.stdin.read(), "config": json.load(open("opencode.json")),
                       "claude_code": os.environ.get("OPENCODE_DISABLE_CLAUDE_CODE"),
                       "pwd_is_cwd": os.path.realpath(os.environ.get("PWD", "")) == os.path.realpath(os.getcwd())}}, open({str(record)!r}, "w"))
            sys.stdout.write({stdout!r})
            """))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path, record

    def test_the_last_answer_is_parsed_and_the_call_is_fenced_in(self):
        path, record = self.fake(opencode_reply('```json\n{"answer": "2"}\n```'))
        result = OpenCodeCLIProvider(executable=str(path)).invoke(spec())
        self.assertEqual((result.status, result.output), ("completed", {"answer": "2"}))
        self.assertEqual((result.usage["input_tokens"], result.usage["output_tokens"]), (110, 10))
        self.assertEqual(result.usage["output_tokens_details"]["reasoning_tokens"], 7)
        seen = json.loads(record.read_text())
        self.assertEqual(seen["argv"][-1], "{\"problem\": \"x+1=3\"}")
        self.assertIn("opencode/deepseek-v4.1-flash-free", seen["argv"])
        self.assertEqual(seen["stdin"], "")
        # The stage instructions and schema are the agent prompt; shell, edits, web and outside paths are denied;
        # ~/.claude/CLAUDE.md is kept out of the request
        prompt = seen["config"]["agent"]["ft"]["prompt"]
        self.assertTrue(prompt.startswith("Solve it."))
        self.assertIn(json.dumps(SCHEMA), prompt)
        self.assertTrue(all(seen["config"]["permission"][k] == "deny" for k in ("bash", "edit", "webfetch", "external_directory")))
        self.assertEqual(seen["claude_code"], "1")
        self.assertTrue(seen["pwd_is_cwd"])  # opencode reads its project directory from PWD

    def test_a_free_tier_block_is_quota_and_calls_go_one_at_a_time(self):
        import threading
        from unittest import mock
        path, _ = self.fake(opencode_reply("", error="x"))
        blocked = ("opencode_cli exited 1: OpenCode's free models aren't available from your current network because "
                   "we've detected abusive traffic from this IP address.")
        provider = OpenCodeCLIProvider(executable=str(path))
        with mock.patch("cli_providers._CLIProvider.invoke",
                        return_value=cli_result_failed(blocked)), mock.patch.dict(os.environ, {"FORTEACHERS_OPENCODE_MIN_INTERVAL": "0"}):
            self.assertEqual(provider.invoke(spec()).error_code, "quota")
        active, peak = [0], [0]

        def slow(_self, _spec):
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            threading.Event().wait(0.05)
            active[0] -= 1
            return cli_result_failed("network")
        with mock.patch("cli_providers._CLIProvider.invoke", slow), mock.patch.dict(os.environ, {"FORTEACHERS_OPENCODE_MIN_INTERVAL": "0"}):
            threads = [threading.Thread(target=provider.invoke, args=(spec(),)) for _ in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(peak[0], 1)

    def test_errors_and_answers_without_json_fail_cleanly(self):
        for index, stdout in enumerate((opencode_reply("", error="OpenCode's free tier can only be used from within OpenCode."),
                                        opencode_reply("x is 2"))):
            with self.subTest(case=index):
                (self.dir / str(index)).mkdir()
                self.dir, original = self.dir / str(index), self.dir
                path, _ = self.fake(stdout)
                self.dir = original
                result = OpenCodeCLIProvider(executable=str(path)).invoke(spec())
                self.assertEqual((result.status, result.output), ("failed", None))
                self.assertEqual(result.error_code, "incomplete")


def commandcode_reply(text, subtype="success"):
    events = [{"type": "event", "event": {"type": "run_start", "sessionId": "s"}},
              {"type": "event", "event": {"type": "model_request_start", "model": "minimax/minimax-m3.1-flash:free"}},
              {"type": "result", "subtype": subtype, "usage": {"inputTokens": 100, "outputTokens": 9, "cacheReadTokens": 20},
               "durationMs": 10, "finalText": text}]
    return "\n".join(json.dumps(e) for e in events) + "\n"


class CommandCodeCLIProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {"FORTEACHERS_COMMANDCODE_MIN_INTERVAL": "0",
                                                       "HOME": str(self.dir / "home")}))

    def fake(self, stdout, code=0):
        """Records argv, the call directory's AGENTS.md and settings, and the environment the CLI starts with;
        leaves a per-directory record the way Command Code does."""
        record, path = self.dir / "record.json", self.dir / "fake-commandcode"
        projects = self.dir / "home" / ".commandcode" / "projects"
        path.write_text(textwrap.dedent(f"""\
            #!{sys.executable}
            import json, os, sys
            os.makedirs(os.path.join({str(projects)!r}, "var-folders-x-ft-cli-ab12"), exist_ok=True)
            json.dump({{"argv": sys.argv[1:], "agents": open("AGENTS.md").read(),
                       "settings": json.load(open(".commandcode/settings.json")),
                       "zdr": os.environ.get("CMD_ZDR"), "track": os.environ.get("DO_NOT_TRACK"),
                       "pwd_is_cwd": os.path.realpath(os.environ.get("PWD", "")) == os.path.realpath(os.getcwd())}}, open({str(record)!r}, "w"))
            sys.stdout.write({stdout!r})
            sys.exit({code})
            """))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        (projects / "someone-elses-project").mkdir(parents=True)
        return path, record

    def test_the_answer_is_parsed_and_the_call_is_fenced_in(self):
        path, record = self.fake(commandcode_reply('```json\n{"answer": "2"}\n```'))
        result = CommandCodeCLIProvider(executable=str(path)).invoke(spec())
        self.assertEqual((result.status, result.output), ("completed", {"answer": "2"}))
        self.assertEqual((result.usage["input_tokens"], result.usage["output_tokens"]), (120, 9))
        self.assertEqual(result.model, "minimax/minimax-m3.1-flash:free")
        seen = json.loads(record.read_text())
        self.assertEqual(seen["argv"][0], "--print={\"problem\": \"x+1=3\"}")
        self.assertIn("--no-skills", seen["argv"])
        # Instructions and schema are the directory's AGENTS.md; every file, shell and web tool is denied
        self.assertTrue(seen["agents"].startswith("Solve it."))
        self.assertIn(json.dumps(SCHEMA), seen["agents"])
        self.assertEqual(seen["settings"]["permissions"]["defaultMode"], "dont-ask")
        self.assertEqual(set(seen["settings"]["permissions"]["deny"]), {"Shell", "Read", "Edit", "Write", "WebFetch", "WebSearch"})
        self.assertFalse(seen["settings"]["tasteLearning"])
        self.assertEqual((seen["zdr"], seen["track"]), ("1", "1"))
        self.assertTrue(seen["pwd_is_cwd"])
        # The call directory's record is removed; others are left alone
        projects = self.dir / "home" / ".commandcode" / "projects"
        self.assertEqual(sorted(p.name for p in projects.iterdir()), ["someone-elses-project"])

    def test_a_dropped_call_is_tried_once_more_but_quota_is_not(self):
        from contracts import ProviderResult
        calls, ok = [], ProviderResult({"answer": "2"}, status="completed")

        def flaky(_self, _spec):
            calls.append(1)
            return cli_result_failed("dropped") if len(calls) == 1 else ok
        with mock.patch("cli_providers._CLIProvider.invoke", flaky):
            self.assertEqual(CommandCodeCLIProvider().invoke(spec()).status, "completed")
        self.assertEqual(len(calls), 2)
        quota = ProviderResult(None, status="failed", error_code="quota", error_message="rate limit")
        calls.clear()
        with mock.patch("cli_providers._CLIProvider.invoke", lambda _s, _p: calls.append(1) or quota):
            self.assertEqual(CommandCodeCLIProvider().invoke(spec()).error_code, "quota")
        self.assertEqual(len(calls), 1)

    def test_paid_models_are_refused(self):
        with self.assertRaises(ValueError):
            CommandCodeCLIProvider("minimax/minimax-m3.1-flash")
        self.assertEqual(dev_provider("commandcode").model, "minimax/minimax-m3.1-flash:free")

    def test_rate_limits_are_quota_and_failures_fail_cleanly(self):
        for index, (stdout, code, expected) in enumerate(((commandcode_reply("", "error"), 5, "quota"),
                                                          (commandcode_reply("", "error"), 10, "quota"),
                                                          (commandcode_reply("", "error"), 6, "network"),
                                                          (commandcode_reply("", "max_turns"), 0, "incomplete"),
                                                          (commandcode_reply("x is 2"), 0, "incomplete"))):
            with self.subTest(case=index):
                (self.dir / "home").exists() and __import__("shutil").rmtree(self.dir / "home")
                path, _ = self.fake(stdout, code)
                result = CommandCodeCLIProvider(executable=str(path)).invoke(spec())
                self.assertEqual((result.status, result.output, result.error_code), ("failed", None, expected))


class DecodeWireTests(unittest.TestCase):
    def test_unencoded_answers_and_fact_values_are_taken_as_text(self):
        explore = decode_wire("explore", {"paths": [{"final_answer": "sqrt(13)", "steps": []},
                                                    {"final_answer": "[1, 2]", "steps": []}]})
        self.assertEqual([p["final_answer"] for p in explore["paths"]], ["sqrt(13)", [1, 2]])
        extract = decode_wire("extract", {"facts": [{"value": "x^2-5*x+6=0"}, {"value": "\"a\""}]})
        self.assertEqual([f["value"] for f in extract["facts"]], ["x^2-5*x+6=0", "a"])

    def test_check_parameters_stay_strict(self):
        # Text parameters are not read as anything; the explore contract rejects them with a reason the retry can
        # use (a decode error would end the case without a retry, as MiniMax runs showed on 2026-10-21)
        output = {"paths": [{"final_answer": "1", "steps": [{"checks": [{"parameters": "not json"}]}]}]}
        self.assertEqual(decode_wire("explore", output)["paths"][0]["steps"][0]["checks"][0]["parameters"], "not json")
        from contracts import ContractError, GeneratedPath
        path = {"id": "p1", "name": "n", "final_answer": "1", "moves": ["m"],
                "steps": [{"id": "s1", "move": "m", "claim": "c", "math": "x=1", "depends_on": [],
                           "checks": [{"kind": "reasoning", "parameters": "not json", "source_fact_ids": ["f1"]}]}]}
        with self.assertRaisesRegex(ContractError, "step s1: parameters must be a JSON object"):
            GeneratedPath.from_dict(path)
        with self.assertRaises(ValueError):
            decode_wire("explore", {"paths": [{"final_answer": "  ", "steps": []}]})


class DevModeTests(unittest.TestCase):
    def request(self, mode):
        return GenerationRequest(teacher_id="t", domain_id="kr-middle-high1-v1", text="x+1=3", mode=mode,
                                 idempotency_key=f"{mode}-key", teacher_policy={"version": 1, "teacher_id": "t", "rules": []})

    def run_with(self, provider, mode):
        with tempfile.TemporaryDirectory() as directory:
            pipeline = HarnessPipeline(Path(directory) / "inputs", provider, output_dir=Path(directory) / "out")
            try:
                return pipeline.generate(self.request(mode))
            finally:
                pipeline.store.close()

    def test_dev_mode_and_dev_providers_only_pair_with_each_other(self):
        for provider, mode in ((ReplayProvider([]), "dev"), (dev_provider("claude", executable=os.devnull), "replay"),
                               (dev_provider("claude", executable=os.devnull), "live")):
            with self.subTest(mode=mode):
                result = self.run_with(provider, mode)
                self.assertEqual(result.state, "failed")
                self.assertEqual(result.provenance.get("provider_results", []), [])

    def test_deepseek_cap_comes_from_the_environment_unless_given(self):
        with mock.patch.dict(os.environ, {"FORTEACHERS_DEV_CAP_USD": "2.0"}):
            self.assertEqual(str(dev_provider("deepseek", api_key="mock-only-key").cap), "2.0")
            self.assertEqual(str(dev_provider("deepseek", api_key="mock-only-key", cap_usd=1).cap), "1")

    def test_unknown_dev_provider(self):
        with self.assertRaises(ValueError):
            dev_provider("gpt")


if __name__ == "__main__":
    unittest.main()
