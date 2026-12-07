"""Development-only providers that run harness stages through local subscription CLIs.

`claude -p` enforces a JSON schema on the final answer, so a stage call maps to
one CLI process: developer text becomes the system prompt, user text the prompt, and the stage
schema the structured output. `opencode run` (OpenCode Zen's free models) and `commandcode -p` (Command Code's
free models) have no schema flag: the schema goes into the instructions and the pipeline's own schema check decides. These providers serve local development and model comparison only:
they never pass a budget ledger, run with request mode "dev", and the server refuses them on a
public address. Usage is recorded for comparison but is never billed.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import ClassVar

from contracts import CallSpec, ProviderResult, decode_wire

STAGES = ("extract", "explore", "crosscheck", "narrate", "revise", "transcribe", "locate", "classify", "illustrate")


class CLIProviderError(RuntimeError):
    pass


def _texts(spec: CallSpec) -> tuple[str, str]:
    payload = spec.payload
    if spec.stage not in STAGES:
        raise CLIProviderError(f"unsupported stage {spec.stage}")
    if "messages" in payload or not isinstance(payload.get("input"), list):
        raise CLIProviderError("unsupported payload shape")
    system, user = [], []
    for message in payload["input"]:
        parts = [part.get("text", "") for part in message.get("content", []) if part.get("type") == "input_text"]
        (system if message.get("role") in ("developer", "system") else user).extend(parts)
    if isinstance(payload.get("instructions"), str):
        system.insert(0, payload["instructions"])
    return "\n\n".join(system), "\n\n".join(user)


def _image(spec: CallSpec) -> tuple[bytes, str] | None:
    path = spec.payload.get("image_path")
    if not path:
        return None
    mime, _ = mimetypes.guess_type(path)
    if mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
        raise CLIProviderError("unsupported image type")
    return Path(path).read_bytes(), mime


class _CLIProvider:
    is_live = False
    is_dev = True
    provenance = "cli"
    QUOTA_EXITS: ClassVar[tuple[int, ...]] = ()

    def __init__(self, model: str, *, timeout: float = 300, executable: str | None = None):
        self.model = model
        self.timeout = timeout
        self.executable = executable

    def count_input_tokens(self, spec: CallSpec) -> int:
        system, user = _texts(spec)
        return (len(system) + len(user)) // 3  # a rough figure; dev mode has no ledger to reserve against

    def _command(self, spec: CallSpec, system: str, user: str, schema: str, has_image: bool) -> list[str]:
        raise NotImplementedError

    def _stdin(self, spec: CallSpec, user: str, image: tuple[bytes, str] | None) -> str:
        raise NotImplementedError

    def _parse(self, stdout: str) -> tuple[dict | None, dict | None, str | None]:
        raise NotImplementedError

    def _setup(self, cwd: str, system: str, schema: str) -> None:
        """Files a CLI reads from its working directory (the empty directory of this call)."""

    def _env(self) -> dict[str, str]:
        return {**os.environ, "NO_COLOR": "1"}

    def invoke(self, spec: CallSpec) -> ProviderResult:
        started = time.monotonic()

        def failed(code: str, message: str) -> ProviderResult:
            return ProviderResult(None, status="failed", error_code=code, error_message=message, model=self.model,
                                  latency_ms=(time.monotonic() - started) * 1000, provenance=self.provenance)

        try:
            system, user = _texts(spec)
            image = _image(spec)
            command = self._command(spec, system, user, json.dumps(spec.response_schema), image is not None)
            stdin = self._stdin(spec, user, image)
        except (CLIProviderError, OSError) as exc:
            return failed("unsupported", str(exc))
        # An empty working directory keeps project instructions, hooks and files out of the call.
        with tempfile.TemporaryDirectory(prefix="ft-cli-") as cwd:
            try:
                self._setup(cwd, system, json.dumps(spec.response_schema))
                # PWD too: opencode takes its project directory from PWD, not the process directory (2026-10-20),
                # and its "outside the project" rule must mean outside this empty directory
                completed = subprocess.run(command, input=stdin, capture_output=True, text=True, cwd=cwd,
                                           timeout=self.timeout, env={**self._env(), "PWD": cwd}, check=False)
            except subprocess.TimeoutExpired:
                return failed("timeout", f"{self.provenance} timed out after {self.timeout:.0f} s")
            except OSError as exc:
                return failed("network", f"{self.provenance} could not start: {exc}")
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout).strip().splitlines()[-1:] or [""]
            quota = completed.returncode in self.QUOTA_EXITS or any(
                w in tail[0].lower() for w in ("quota", "rate limit", "usage limit", "hit your"))
            code = "quota" if quota else "network"
            return failed(code, f"{self.provenance} exited {completed.returncode}: {tail[0][:200]}")
        try:
            output, usage, model = self._parse(completed.stdout)
        except (ValueError, KeyError, TypeError) as exc:
            return failed("incomplete", f"{self.provenance} output unreadable: {exc}")
        result = ProviderResult(None, status="completed", usage=usage, model=model or self.model,
                                latency_ms=(time.monotonic() - started) * 1000, provenance=self.provenance)
        if not isinstance(output, dict):
            result.status, result.error_code, result.error_message = "failed", "incomplete", "no structured output"
            return result
        try:
            result.output = decode_wire(spec.stage, output)
        except (ValueError, TypeError, AttributeError):
            result.status, result.error_code, result.error_message = "failed", "invalid_output", "structured output could not be decoded"
        return result


class ClaudeCLIProvider(_CLIProvider):
    """`claude -p` with no tools, settings, MCP servers or session files; images go in as stream-json blocks.

    Model "split" plays the ADR-009 claude route profile on the subscription: the stages that read and label run on
    haiku, the stages a teacher sees run on sonnet. It measures the stage split before an API key exists.
    """

    provenance = "claude_cli"
    SPLIT: ClassVar[dict[str, str]] = {"extract": "haiku", "classify": "haiku", "revise": "haiku"}

    def __init__(self, model: str = "sonnet", **kwargs):
        super().__init__(model, **kwargs)

    def _model_for(self, stage: str) -> str:
        return self.SPLIT.get(stage, "sonnet") if self.model == "split" else self.model

    def _command(self, spec, system, user, schema, has_image):
        exe = self.executable or shutil.which("claude") or "claude"
        return [exe, "-p", "--model", self._model_for(spec.stage), "--system-prompt", system, "--tools", "", "--setting-sources", "",
                "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands",
                "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--json-schema", schema]

    def _stdin(self, spec, user, image):
        content: list[dict] = [{"type": "text", "text": user}]
        if image:
            data, mime = image
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                        "data": base64.b64encode(data).decode("ascii")}})
        return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"

    def _parse(self, stdout):
        final = None
        for line in stdout.splitlines():
            if line.strip():
                event = json.loads(line)
                if event.get("type") == "result":
                    final = event
        if final is None or final.get("is_error") or final.get("subtype") != "success":
            raise ValueError(f"no successful result ({(final or {}).get('subtype')})")
        raw = final.get("usage") or {}
        cached = int(raw.get("cache_read_input_tokens") or 0)
        written = int(raw.get("cache_creation_input_tokens") or 0)
        usage = {"input_tokens": int(raw.get("input_tokens") or 0) + cached + written,
                 "output_tokens": int(raw.get("output_tokens") or 0),
                 "input_tokens_details": {"cached_tokens": cached}}
        models = list((final.get("modelUsage") or {}).keys())
        return final.get("structured_output"), usage, models[0] if len(models) == 1 else None


class _PacedCLIProvider(_CLIProvider):
    """A free tier is a shared resource: calls in one process go one at a time with a pause between them
    (the INTERVAL_ENV seconds, default 3)."""

    INTERVAL_ENV = ""
    _gate: ClassVar[threading.Lock]
    _last: ClassVar[list[float]]

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls._gate, cls._last = threading.Lock(), [0.0]

    def invoke(self, spec: CallSpec) -> ProviderResult:
        interval = float(os.environ.get(self.INTERVAL_ENV) or 3)
        with self._gate:
            wait = self._last[0] + interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                return super().invoke(spec)
            finally:
                self._last[0] = time.monotonic()


class OpenCodeCLIProvider(_PacedCLIProvider):
    """`opencode run` on OpenCode Zen's free models (deepseek-v4.1-flash-free, minimax-m3.1-flash-free: zero
    retention, not used for training, free for a limited time). Text stages only.

    The free tier serves only requests that look like OpenCode's own (tools offered), so the tool list stays,
    but shell, edits, web access, skills and anything outside the empty working directory are denied, and the
    Claude Code compatibility that would send ~/.claude/CLAUDE.md along is switched off (checked 2026-10-20).
    Stdin must be closed or `opencode run` waits on it.

    The free tier is a shared resource: four concurrent runs for a few hours got this machine's IP blocked as
    abusive traffic (2026-10-20). Calls in one process therefore go one at a time with a pause between them
    (FORTEACHERS_OPENCODE_MIN_INTERVAL seconds, default 3), and that refusal is reported as quota.
    """

    provenance = "opencode_cli"
    INTERVAL_ENV = "FORTEACHERS_OPENCODE_MIN_INTERVAL"
    BLOCKED = ("free models aren't available", "abusive traffic")
    DENY: ClassVar[dict[str, str]] = {"bash": "deny", "edit": "deny", "webfetch": "deny", "websearch": "deny", "external_directory": "deny",
            "task": "deny", "skill": "deny"}

    def __init__(self, model: str = "deepseek-v4.1-flash-free", **kwargs):
        super().__init__(model, **kwargs)

    def invoke(self, spec: CallSpec) -> ProviderResult:
        result = super().invoke(spec)
        if any(phrase in (result.error_message or "") for phrase in self.BLOCKED):
            result.error_code = "quota"
        return result

    def _setup(self, cwd, system, schema):
        prompt = (f"{system}\n\nDo not use tools or read files; answer from the user message only. Reply with exactly "
                  f"one JSON object that matches this JSON Schema, with no prose and no code fences:\n{schema}")
        config = {"$schema": "https://opencode.ai/config.json", "permission": self.DENY,
                  "agent": {"ft": {"description": "ForTeachers stage call", "mode": "primary", "prompt": prompt}}}
        Path(cwd, "opencode.json").write_text(json.dumps(config, ensure_ascii=False))

    def _env(self):
        return {**super()._env(), "OPENCODE_DISABLE_CLAUDE_CODE": "1"}

    def _command(self, spec, system, user, schema, has_image):
        if has_image:
            raise CLIProviderError("opencode provider does not take images")
        exe = self.executable or shutil.which("opencode") or "opencode"
        return [exe, "run", "--pure", "--agent", "ft", "-m", f"opencode/{self.model}", "--format", "json", user]

    def _stdin(self, spec, user, image):
        return ""  # a closed stdin; the message is the argument

    def _parse(self, stdout):
        texts, usage = [], {"input_tokens": 0, "output_tokens": 0, "input_tokens_details": {"cached_tokens": 0},
                            "output_tokens_details": {"reasoning_tokens": 0}}
        for line in stdout.splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            part = event.get("part") or {}
            if event.get("type") == "error":
                data = (event.get("error") or {}).get("data") or {}
                raise ValueError(f"error {str(data.get('message') or event.get('error'))[:200]}")
            if event.get("type") == "text":
                texts.append(part.get("text") or "")
            elif event.get("type") == "step_finish":
                tokens = part.get("tokens") or {}
                usage["input_tokens"] += int(tokens.get("input") or 0) + int((tokens.get("cache") or {}).get("read") or 0)
                usage["output_tokens"] += int(tokens.get("output") or 0)
                usage["input_tokens_details"]["cached_tokens"] += int((tokens.get("cache") or {}).get("read") or 0)
                usage["output_tokens_details"]["reasoning_tokens"] += int(tokens.get("reasoning") or 0)
        if not texts:
            raise ValueError("no text answer")
        return _json_object(texts[-1]), usage, None


class CommandCodeCLIProvider(_PacedCLIProvider):
    """`commandcode -p` on Command Code's free models (default minimax/minimax-m3.1-flash:free: no credits, no
    daily request limit, runs as a zero-data-retention session, free for a limited time; docs 2026-10-21).
    Text stages only. Only free model ids are accepted, so a renamed or ended free tier can never fall back to a
    paid model on the account.

    There is no system prompt flag: the stage instructions and schema go in the call directory's AGENTS.md,
    which Command Code puts in its system prompt. The directory's settings deny every file, shell and web tool
    in dont-ask mode (a read outside the directory was refused, 2026-10-21), and taste learning, the scratchpad,
    skills and telemetry are off. CMD_ZDR=1 refuses any upstream that would keep the request.
    """

    provenance = "commandcode_cli"
    INTERVAL_ENV = "FORTEACHERS_COMMANDCODE_MIN_INTERVAL"
    QUOTA_EXITS = (5, 10)  # rate limit exceeded, insufficient credits
    SETTINGS: ClassVar[dict] = {
        "permissions": {"defaultMode": "dont-ask", "disableBypass": True,
                        "deny": ["Shell", "Read", "Edit", "Write", "WebFetch", "WebSearch"]},
        "tasteLearning": False, "disableScratchpad": True}

    def __init__(self, model: str = "minimax/minimax-m3.1-flash:free", **kwargs):
        if not model.endswith((":free", "-free")):
            raise ValueError(f"commandcode provider runs free models only, not {model!r}")
        super().__init__(model, **kwargs)

    def invoke(self, spec: CallSpec) -> ProviderResult:
        try:
            result = super().invoke(spec)
            # The free tier drops the odd call or answers without the JSON object (MiniMax, 2026-10-21); one more
            # try costs nothing, while a quota refusal or a timeout is not retried.
            if result.status != "completed" and result.error_code in ("network", "incomplete"):
                result = super().invoke(spec)
            return result
        finally:
            # Command Code keeps a small per-directory record even with --no-session; drop the ones for call
            # directories so an endless run does not pile them up.
            for entry in (Path.home() / ".commandcode" / "projects").glob("*ft-cli-*"):
                shutil.rmtree(entry, ignore_errors=True)

    def _setup(self, cwd, system, schema):
        Path(cwd, ".commandcode").mkdir()
        Path(cwd, ".commandcode", "settings.json").write_text(json.dumps(self.SETTINGS))
        Path(cwd, "AGENTS.md").write_text(
            f"{system}\n\nDo not use tools or read files; answer from the user message only. Reply with exactly one "
            f"JSON object that matches this JSON Schema, with no prose and no code fences:\n{schema}\n", encoding="utf-8")

    def _env(self):
        return {**super()._env(), "CMD_ZDR": "1", "DO_NOT_TRACK": "1"}

    def _command(self, spec, system, user, schema, has_image):
        if has_image:
            raise CLIProviderError("commandcode provider does not take images")
        exe = self.executable or shutil.which("commandcode") or "commandcode"
        return [exe, f"--print={user}", "-m", self.model, "--output-format", "json", "--no-skills",
                "--skip-onboarding", "--no-session", "--no-auto-update", "--max-turns", "3"]

    def _stdin(self, spec, user, image):
        return ""

    def _parse(self, stdout):
        final, model = None, None
        for line in stdout.splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get("type") == "result":
                final = event
            elif (event.get("event") or {}).get("type") == "model_request_start":
                model = event["event"].get("model") or model
        if final is None or final.get("subtype") != "success":
            raise ValueError(f"no successful result ({(final or {}).get('subtype')} {str((final or {}).get('error'))[:200]})")
        raw = final.get("usage") or {}
        cached = int(raw.get("cacheReadTokens") or 0)
        usage = {"input_tokens": int(raw.get("inputTokens") or 0) + cached, "output_tokens": int(raw.get("outputTokens") or 0),
                 "input_tokens_details": {"cached_tokens": cached}}
        return _json_object(final.get("finalText") or ""), usage, model


def _json_object(text: str) -> dict | None:
    """The JSON object in a model's text answer, tolerating code fences or a sentence around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None
    value = json.loads(text[start:end + 1])
    return value if isinstance(value, dict) else None


def dev_provider(name: str, model: str | None = None, **kwargs):
    if name == "deepseek":
        from deepseek_provider import MODEL, DeepSeekProvider
        timeout = kwargs.pop("timeout", DeepSeekProvider.MAX_TIMEOUT)
        # The local server has no --cap flag; FORTEACHERS_DEV_CAP_USD sets its hard spending cap.
        kwargs.setdefault("cap_usd", float(os.environ.get("FORTEACHERS_DEV_CAP_USD") or 2.5))
        return DeepSeekProvider(model or MODEL, timeout=min(timeout, DeepSeekProvider.MAX_TIMEOUT), **kwargs)
    if name == "claude":
        return ClaudeCLIProvider(model or "sonnet", **kwargs)
    if name == "opencode":
        return OpenCodeCLIProvider(model or "deepseek-v4.1-flash-free", **kwargs)
    if name == "commandcode":
        return CommandCodeCLIProvider(model or "minimax/minimax-m3.1-flash:free", **kwargs)
    raise ValueError(f"unknown dev provider {name!r} (claude, deepseek, opencode or commandcode)")
