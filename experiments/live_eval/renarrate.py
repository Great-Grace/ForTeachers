"""Rewrite only the explanations of a recorded run: today's narrate stage over the solution the recording verified.

    python renarrate.py --data <data-dir> --title "QA 2027-09 v5" --set judged --replay --out <dir>
    python renarrate.py --data <data-dir> --title "..." --problems "공통 3,확통 28" --live --cap-usd 0.5 --out <dir>

A whole round costs about $3.5 and its solving search moves from run to run, so a change to the sentences cannot be
seen: the solutions themselves differ. This tool keeps the recording's verified solution and calls only the stage
whose wording is being compared. Twenty problems cost about $0.3.

The path is the production one, not a reimplementation: the facts and the explored paths are put back into
`HarnessPipeline`'s resume path (`_solved_key` / `_keep_solved` / `_take_solved`), and `generate` then builds the
narration plan, densities and instructions with today's code, validates the document with today's checks and asks
again after a refusal, exactly as `server.harness.LiveHarness` does. After the stage the page is assembled by
`LiveHarness._checks` / `._solution` and rendered by `quality_lint.render` — the text a judge reads.

`--replay` (the default) answers the explanation from the recording's narrate artifact and costs nothing. `--live`
calls the configured provider with the `claude` routes (the profile the QA rounds used) and requires `--cap-usd`:
the server's `BudgetLedger` in a fresh data folder under `--out` refuses every call that would pass the cap, and the
loop stops at the first refusal. A drawing is replayed from the recording unless `--illustrate` asks for a new one.

Output under `--out`: `render.txt` (the chosen problems in set order, the same renderer `quality_lint --render`
writes), `solutions.json` (the assembled pages), `summary.json` (per problem: status, narrate calls, repairs,
refusals, cost) and, in replay, `comparison.json` (how the fresh render differs from the page stored in the
worksheet). In replay the tool also compares its render with `quality_lint`'s page itself and prints the count: a
render that matches proves the run went through the production path rather than a private one.

Nothing is written into `--data`: it is opened read-only. Every run writes a new store (`data/`, then `data-2/`, …),
because `runs.sqlite3` returns a finished run for a repeated key and a stale answer would come back in 0 seconds.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for _path in (ROOT / "experiments/solution_space", ROOT, HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

DOMAIN = "kr-middle-high1-v1"
# The subject names a worksheet stores (None for the common paper) and the short names a person types.
SUBJECTS = {"공통": None, "공통과목": None, "확통": "확률과 통계", "확률과 통계": "확률과 통계",
            "확률통계": "확률과 통계", "미적분": "미적분", "미적": "미적분", "기하": "기하"}
SHORT = {None: "공통", "확률과 통계": "확통", "미적분": "미적분", "기하": "기하"}
# The fixed 20-problem judged set of the 2027-09 round (the common rules, `--set judged`). 공통 22 has no draft.
JUDGED = (("공통", "3"), ("공통", "7"), ("공통", "9"), ("공통", "11"), ("공통", "12"), ("공통", "13"),
          ("공통", "15"), ("공통", "19"), ("공통", "22"), ("공통", "21"),
          ("확통", "26"), ("확통", "28"), ("확통", "29"), ("확통", "30"),
          ("기하", "26"), ("기하", "27"), ("기하", "30"),
          ("미적분", "28"), ("미적분", "29"), ("미적분", "30"))
DRAFT_STATES = ("draft_ready", "needs_review")
TOKEN = re.compile(r"^\s*(\S+?)[\s_]*(\d+)\s*$")


# --------------------------------------------------------------------------------------------------------------
# Reading the recording


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def load_sheet(data: Path, title: str) -> dict:
    path = data / "app.sqlite3"
    if not path.exists():
        raise SystemExit(f"no app.sqlite3 in {data}")
    with closing(connect(path)) as db:
        sheets = [json.loads(row[0]) for row in db.execute("SELECT document FROM worksheets")]
    for sheet in sheets:
        if sheet.get("title") == title:
            return sheet
    raise SystemExit(f"no worksheet titled {title!r} in {path}")


def runs_by_generation(data: Path) -> dict[str, dict]:
    """generation id -> the run's stored result. A generation is one problem's pipeline run."""
    found: dict[str, dict] = {}
    path = data / "runs.sqlite3"
    if not path.exists():
        return found
    with closing(connect(path)) as db:
        rows = db.execute("SELECT run_id, result_json FROM runs ORDER BY created_at").fetchall()
    for run_id, raw in rows:
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        generation = record.get("generation_id") or run_id
        if isinstance(generation, str):
            found.setdefault(generation, record)
    return found


def policies(data: Path) -> dict[tuple[str, int], dict]:
    """The teacher policy snapshots the round ran with, so compile_policy sees the same rules today."""
    found: dict[tuple[str, int], dict] = {}
    path = data / "runs.sqlite3"
    if not path.exists():
        return found
    with closing(connect(path)) as db:
        try:
            rows = db.execute("SELECT teacher_id, version, policy_json FROM policy_snapshots").fetchall()
        except sqlite3.Error:
            return found
    for teacher, version, raw in rows:
        try:
            found[(teacher, version)] = json.loads(raw)
        except ValueError:
            continue
    return found


def has_draft(record: dict | None) -> bool:
    """The explanation was released or fell to teacher review: there is something to rewrite."""
    return (isinstance(record, dict) and str(record.get("state")) in DRAFT_STATES
            and bool(record.get("document")) and bool(record.get("narration")))


def number_key(number: str) -> tuple[int, str]:
    return (int(number), "") if number.isdigit() else (10 ** 6, number)


@dataclass
class Chosen:
    """One problem to rewrite: its worksheet entry, its run and the text the pipeline was sent."""

    label: str
    subject: str | None
    number: str
    stored: dict
    record: dict
    text: str
    note: str = ""


def problem_object(stored: dict):
    from server.models import Problem
    return Problem.model_validate_json(json.dumps({k: v for k, v in stored.items() if k != "solution"}))


def choose(sheet: dict, runs: dict[str, dict], wanted: list[tuple[str, str]]) -> list[Chosen]:
    """The requested problems in the requested order, replacing a problem without a draft.

    A replacement is the same subject's next higher number that has a draft, else the highest number of that
    subject that has a draft and is not in the set. Every replacement is printed and kept in `note`.
    """
    from server.harness import pipeline_text

    by_key: dict[tuple[str | None, str], dict] = {}
    for stored in sheet.get("problems") or []:
        by_key[(stored.get("subject"), str(stored.get("number")))] = stored
    drafted: dict[str | None, list[str]] = {}
    for (subject, number), stored in by_key.items():
        run = (stored.get("solution") or {}).get("generationId")
        if has_draft(runs.get(run)):
            drafted.setdefault(subject, []).append(number)
    for numbers in drafted.values():
        numbers.sort(key=number_key)
    requested: dict[str | None, set[str]] = {}
    for name, number in wanted:
        requested.setdefault(SUBJECTS.get(name), set()).add(number)
    taken: set[tuple[str | None, str]] = set()
    chosen: list[Chosen] = []
    for name, number in wanted:
        subject = SUBJECTS.get(name)
        if subject not in SUBJECTS.values():
            raise SystemExit(f"unknown subject {name!r}; try 공통, 확통, 기하, 미적분")
        note = ""
        if number not in drafted.get(subject, []) or (subject, number) in taken:
            note = "draft missing"
            free = [item for item in drafted.get(subject, [])
                    if (subject, item) not in taken and item not in requested.get(subject, set())]
            higher = [item for item in free if number_key(item) > number_key(number)]
            replacement = higher[0] if higher else (free[-1] if free else None)
            if replacement is None:
                print(f"  {SHORT[subject]} {number}: no draft and no draft to put in its place; left out")
                continue
            note = f"{number} -> {replacement} ({note})"
            number = replacement
            print(f"  {SHORT[subject]} {number}: substituted")
        stored = by_key.get((subject, number))
        if stored is None:
            raise SystemExit(f"{SHORT[subject]} {number} is not in the worksheet")
        run_id = (stored.get("solution") or {}).get("generationId")
        record = runs.get(run_id) if isinstance(run_id, str) else None
        chosen.append(Chosen(f"{SHORT[subject]} {number}번", subject, number, stored, record,
                             pipeline_text(problem_object(stored)), note))
        taken.add((subject, number))
    return chosen


def parse_problems(raw: str) -> list[tuple[str, str]]:
    wanted = []
    for token in raw.split(","):
        if not token.strip():
            continue
        match = TOKEN.match(token)
        if match is None:
            raise SystemExit(f"cannot read {token.strip()!r}; write it like \"공통 3\" or \"확통 28\"")
        wanted.append((match.group(1), match.group(2)))
    if not wanted:
        raise SystemExit("--problems is empty")
    return wanted


# --------------------------------------------------------------------------------------------------------------
# Putting the recorded solution back into the pipeline's resume path


def restore(record: dict):
    """(facts, Explored) from the recording. The paths, their reports and the level are the recording's own: the
    solution is what this tool holds fixed, so nothing is re-verified and no solving call is made."""
    from contracts import CheckReport, ExtractedFacts, GeneratedPath
    from pipeline import Explored

    facts = ExtractedFacts.from_dict(record["extracted"])
    raw = [item for item in record.get("candidates") or [] if isinstance(item, dict)]
    if not isinstance(record.get("selected_path"), dict):
        raise TypeError("the recording has no selected path")
    if not raw:
        raw = [record["selected_path"]]
    paths = [GeneratedPath.from_dict(item) for item in raw]
    checks = [CheckReport(c["target"], c["kind"], c["status"], c["evidence"]) for c in record.get("checks") or []]
    failing = {str(c.target).split("/")[0] for c in checks if c.status == "fail"}
    eligible = [path for path in paths
                if path.id not in failing and not any(step.id in failing for step in path.steps)]
    selected = next((path for path in paths if path.id == record["selected_path"].get("id")), None)
    if selected is None:
        raise LookupError("the selected path is not among the recorded candidates")
    if selected not in eligible:  # the recording released it; never let path selection drop it
        eligible.append(selected)
    level = (record.get("provenance") or {}).get("verification_level")
    levels = {path.id: "cross_checked" for path in eligible}
    levels[selected.id] = level if level in ("verified", "cross_checked", "needs_review") else "cross_checked"
    return facts, Explored(paths, eligible, checks, levels, open_mode=bool((record.get("provenance") or {})
                                                                           .get("open_mode", True)))


def narrate_output(record: dict) -> dict | None:
    """What the narrate call returned: its stage artifact, else the stored document plus its narration rows."""
    found = []
    for key, value in (record.get("stage_artifacts") or {}).items():
        parts = key.split(":")
        if len(parts) >= 3 and parts[-3] == "narrate" and isinstance(value, dict):
            found.append((int(parts[-2]) if parts[-2].isdigit() else 0, value))
    if found:
        return max(found, key=lambda item: item[0])[1]
    if record.get("narration") and isinstance(record.get("document"), dict):
        return {**record["document"], "steps": record["narration"]}
    return None


def replayable_scene(scene):
    """A recorded drawing as the illustrate stage answered it: the server adds bookkeeping after the check
    (`auto_fixed`, `dropped`), which the stage schema refuses, so a replay without it would lose the figure."""
    if not isinstance(scene, dict):
        return scene
    from scene import SCENE_SCHEMA
    allowed = set(SCENE_SCHEMA.get("properties") or {}) | {"on_curves"}
    return {key: value for key, value in scene.items() if key in allowed}


# --------------------------------------------------------------------------------------------------------------
# The provider: the live model for the explanation, the recording for everything else


class StageProvider:
    """Answers the narrate stage from the model (live) or the recording (replay) and the drawing from the recording.

    The pipeline asks every stage through the same interface, and in live mode it reserves money before a call, so a
    replayed stage reports zero tokens: nothing was generated or billed for it.
    """

    is_dev = False

    def __init__(self, inner=None, *, redraw: bool = False):
        self.inner = inner
        self.redraw = redraw
        self.recorded: dict = {"narrate": None, "illustrate": None}
        self.is_live = inner is not None
        self.PROVENANCE = getattr(inner, "PROVENANCE", "recorded")
        self.MAX_TIMEOUT = getattr(inner, "MAX_TIMEOUT", None)
        self.timeout = getattr(inner, "timeout", None)
        self.model = getattr(inner, "model", "")
        self.narrate_answered = 0

    def load(self, record: dict) -> None:
        self.recorded = {"narrate": narrate_output(record), "illustrate": replayable_scene(record.get("illustration"))}
        self.narrate_answered = 0

    def _replayed(self, spec) -> bool:
        # Live mode sends the explanation to the model; only the drawing (unless redrawn) comes from the recording.
        if spec.stage == "narrate":
            return not self.is_live
        return spec.stage == "illustrate" and not self.redraw

    def count_input_tokens(self, spec) -> int:
        """A replayed stage reserves only its output room (its input is not sent), and settles at zero."""
        if self._replayed(spec):
            return 1
        return self.inner.count_input_tokens(spec)

    def invoke(self, spec):
        from contracts import ProviderResult
        from providers import ProviderError
        output = self.recorded.get(spec.stage)
        if self._replayed(spec):
            if output is None:
                # Nothing was sent, so the reservation is released rather than kept as unknown spend (a live run's
                # cap was eaten by replay misses, 2026-11-19).
                raise ProviderError("not_recorded", f"the recording has no {spec.stage} output to replay", refused=True)
            if spec.stage == "narrate":
                self.narrate_answered += 1
                if self.narrate_answered > 1:
                    # A refused sentence is asked again with the verifier's reasons in production; a recording
                    # cannot answer that call, and inventing one would measure something else.
                    raise ProviderError("not_recorded", "the recording holds one narrate output and it was refused",
                                        refused=True)
            zero = {"input_tokens": 0, "output_tokens": 0,
                    "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}}
            return ProviderResult(output=output, status="completed", usage=zero, response_id=None,
                                  model=getattr(self, "model", "") or "recording", latency_ms=0,
                                  provenance="recorded", refused=False)
        return self.inner.invoke(spec)


def live_provider() -> tuple[object, str]:
    """The provider the live QA runs used (Anthropic Messages, claude routes). Keys come from the environment only."""
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        raise SystemExit("--live needs ANTHROPIC_API_KEY in the environment; this tool never reads a key file")
    try:
        import certifi
    except ImportError:
        pass
    else:
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())  # the framework Python has no CA bundle (2026-10-29)
    from anthropic_provider import AnthropicMessagesProvider
    return AnthropicMessagesProvider(), "claude"


# --------------------------------------------------------------------------------------------------------------
# One run


@dataclass
class Options:
    data: Path
    title: str
    out: Path
    live: bool = False
    cap_usd: float | None = None
    illustrate: bool = False
    compare: bool = True
    extra: dict = field(default_factory=dict)


def run_dir(out: Path) -> Path:
    """A fresh data folder for this run: a repeated request key would return the old result in 0 seconds."""
    index, candidate = 1, out / "data"
    while candidate.exists():
        index += 1
        candidate = out / f"data-{index}"
    candidate.mkdir(parents=True, mode=0o700)
    return candidate


def masked(text: object) -> str:
    from rerun_recorded import mask
    return mask(text)


def refused_reason(harness: Path, run_id: str) -> str | None:
    """Why today's checks refused the recorded explanation, with formulas, quoted text and digits masked."""
    folder = harness / "rejected" / str(run_id)
    if not folder.is_dir():
        return None
    for file in sorted(folder.glob("narrate-*.json")):
        try:
            body = json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            continue
        feedback = body.get("feedback") or {}
        details = [str(item) for item in feedback.get("details") or [] if str(item).strip()]
        if details:
            return masked(details[0].split("; ")[0])
        if feedback.get("error"):
            return masked(str(feedback["error"]).split("; ")[0])
    return None


def build(args, chosen: Chosen, *, policy: dict | None):
    """The request `LiveHarness.generate` would make for this problem, from the worksheet and its frame."""
    from contracts import GenerationRequest

    from server.harness import GenerationInput, LiveHarness

    problem = problem_object(chosen.stored)
    request_key = f"renarrate:{args.stamp}:{chosen.label}"
    given = GenerationInput(problem, request_key, args.frame, audience=args.audience,
                            policy_version=int(chosen.record.get("policy_version") or 1))
    direction = LiveHarness._direction(given)
    teacher = chosen.record.get("teacher_id") or "renarrate"
    request = GenerationRequest(teacher_id=teacher, domain_id=DOMAIN, text=chosen.text, direction=direction,
                               teacher_policy=policy or {"teacher_id": teacher,
                                                         "version": int(chosen.record.get("policy_version") or 1)},
                               mode="live" if args.live else "replay", idempotency_key=request_key)
    return given, request


def rewrite(args, chosen: Chosen, *, provider, pipeline, policy) -> dict:
    """One problem through the resume path and the narrator. Never raises: one problem never stops the set."""
    from ingestion import ingest

    from server.harness import LiveHarness, _is_releasable_proof, _refuse_unreleasable
    from server.models import APIError

    outcome = {"label": chosen.label, "number": chosen.number, "note": chosen.note, "run": None, "status": "",
               "narrate_calls": 0, "repairs": 0, "refusal": None, "cost_micro_usd": 0, "blocks": 0, "render": ""}
    if not has_draft(chosen.record):
        outcome["status"] = "no_draft"
        return outcome
    record = chosen.record
    outcome["run"] = str(record.get("generation_id"))[:8]
    if record.get("source", {}).get("document_hash") and chosen.text:
        import hashlib
        if hashlib.sha256(chosen.text.encode("utf-8")).hexdigest() != record["source"]["document_hash"]:
            outcome["status"] = "text_changed"  # the worksheet text is not the text that was solved
            return outcome
    given, request = build(args, chosen, policy=policy)
    provider.load(record)
    try:
        facts, explored = restore(record)
    except Exception as error:  # noqa: BLE001 - a recording this code cannot read is reported, never fatal
        outcome["status"] = f"unreadable:{type(error).__name__}"
        return outcome
    try:
        ingested = ingest(request, pipeline.output_dir / "sources")
        # The key the pipeline itself will compute: the policy a run is made with is `_profile`'s answer (the store's
        # snapshot, else the request's, merged over the default), and a key built from any other dict would miss the
        # kept solution and pay for the solving stages again.
        policy = pipeline._profile(request)
        solved_key = pipeline._solved_key(request, ingested.source.document_hash, policy)
        kept = SimpleNamespace(generation_id=record.get("generation_id"), human_review_pending=[],
                               provenance={name: (record.get("provenance") or {})[name]
                                           for name in ("open_mode", "step_methods")
                                           if name in (record.get("provenance") or {})})
        pipeline._keep_solved(solved_key, facts, explored, kept)
        result = pipeline.generate(request)
    except Exception as error:  # noqa: BLE001
        outcome["status"] = f"failed:{type(error).__name__}"
        return outcome
    outcome["narrate_calls"] = sum(1 for row in (result.provenance or {}).get("provider_results", [])
                                   if row.get("stage") == "narrate")
    outcome["repairs"] = max(0, outcome["narrate_calls"] - 1)
    cost = result.cost or {}
    outcome["cost_micro_usd"] = int((cost.get("actual_micro_usd") or 0) + (cost.get("conservative_micro_usd") or 0)
                                    + (cost.get("reserved_micro_usd") or 0))
    if result.provenance.get("resumed_from") != record.get("generation_id"):
        outcome["status"] = "resume_miss"  # the request did not match the kept solution: nothing was narrated
        return outcome
    path = result.selected_path
    if not isinstance(path, dict) or result.state not in DRAFT_STATES:
        # The solution stood, the sentences did not: today's checks refused the recorded explanation.
        reason = refused_reason(pipeline.output_dir, result.generation_id or "")
        outcome["status"] = "refused_today" if reason else f"failed:{result.failure_code or result.state}"
        outcome["refusal"] = reason or masked(result.reason or "")
        return outcome
    selected_changed = path.get("id") != (record.get("selected_path") or {}).get("id")
    if selected_changed:
        outcome["status"] = "selected_changed"
    try:
        is_proof = _is_releasable_proof(result)
        checks = LiveHarness._checks(result, path, is_proof)
        solution = LiveHarness._solution(given, result, path, checks, is_proof).model_dump(mode="json")
    except Exception as error:  # noqa: BLE001
        outcome["status"] = f"assembly_failed:{type(error).__name__}"
        return outcome
    try:
        _refuse_unreleasable(result, is_proof)
    except APIError as error:
        outcome["refusal"] = str(error.code)
    outcome["blocks"] = len([block for block in solution.get("document") or [] if block.get("edition") != "teacher"])
    outcome["render"] = f"===== {chosen.label} =====\n[문제]\n{chosen.stored['text']}\n\n[해설]\n" \
                        f"{render_page(solution, chosen.stored['text'])}\n" \
                        f"[요약] {solution.get('summary', '')}\n[답] {solution.get('finalAnswer', '')}\n"
    outcome["solution"] = solution
    if not outcome["status"]:
        outcome["status"] = "draft"
    return outcome


# --------------------------------------------------------------------------------------------------------------
# The comparison with the page the worksheet stores


def render_page(solution: dict, text: str) -> str:
    """`quality_lint.render` as it is now: the renderer grew a problem-text argument (point names in display form),
    and the render a judge reads must stay the one that tool writes."""
    import inspect

    from quality_lint import render

    try:
        takes_text = len(inspect.signature(render).parameters) >= 2
    except (TypeError, ValueError):
        takes_text = False
    return render(solution, text) if takes_text else render(solution)


def recorded_pages(data: Path, title: str) -> dict[str, str]:
    """The block `quality_lint --render` writes for each problem that has a stored solution, by this tool's label."""
    sheet = load_sheet(data, title)
    pages: dict[str, str] = {}
    for problem in sheet.get("problems") or []:
        solution = problem.get("solution")
        if not solution:
            continue
        label = f"{SHORT.get(problem.get('subject'), problem.get('subject') or '공통')} {problem['number']}번"
        pages[label] = (f"===== {label} =====\n[문제]\n{problem['text']}\n\n[해설]\n"
                        f"{render_page(solution, problem['text'])}\n"
                        f"[요약] {solution.get('summary', '')}\n[답] {solution.get('finalAnswer', '')}\n")
    return pages


def compare_pages(mine: dict[str, str], theirs: dict[str, str]) -> dict:
    """Which rendered pages equal the page the worksheet stores, by label. A difference is not an error: today's
    code may build a different page, and the count says how far the two runs can be compared at all."""
    same, differ, absent = [], [], []
    for label, page in mine.items():
        theirs_page = theirs.get(label)
        if theirs_page is None:
            absent.append(label)
        elif page == theirs_page:
            same.append(label)
        else:
            differ.append({"label": label, "lines_added": _added(page, theirs_page),
                           "lines_removed": _added(theirs_page, page)})
    return {"same": len(same), "differ": differ, "absent": absent}


def _added(left: str, right: str) -> int:
    import difflib
    return sum(1 for line in difflib.unified_diff(right.splitlines(), left.splitlines(), lineterm="", n=0)
               if line.startswith("+") and not line.startswith("+++"))


# --------------------------------------------------------------------------------------------------------------
# The command


def check_args(parser, args) -> None:
    """The refusals that keep a live run from starting without a way to stop it, and payments out of the repo."""
    out = args.out.resolve()
    inside = ROOT in out.parents or out == ROOT
    if inside and (len(out.relative_to(ROOT).parts) < 2 or out.relative_to(ROOT).parts[0] != "references"):
        parser.error(f"--out must be outside the repository (or under its ignored references/): {out}")
    if args.live and args.cap_usd is None:
        parser.error("--live needs --cap-usd: the run refuses to start without a spending cap")
    if args.cap_usd is not None and not args.cap_usd > 0:
        parser.error("--cap-usd must be more than zero")
    if args.illustrate and not args.live:
        parser.error("--illustrate draws with the model, so it needs --live")


def setup(args):
    """Read the sheet, choose the problems and make the folders. No model call, no write into --data."""
    out = args.out.resolve()
    data = args.data.resolve()
    sheet = load_sheet(data, args.title)
    runs = runs_by_generation(data)
    wanted = JUDGED if args.set == "judged" else parse_problems(args.problems)
    chosen = choose(sheet, runs, wanted)
    if not chosen:
        raise SystemExit("no problem to rewrite")
    out.mkdir(parents=True, exist_ok=True)
    args.out = out
    args.data_path = run_dir(out)
    args.frame = sheet.get("frame") or "standard"
    args.audience = sheet.get("audience") or "auto"
    print(f"{len(chosen)} problem(s) of {args.title!r}; {'live' if args.live else 'replay'}"
          f"{f', cap ${args.cap_usd:.2f}' if args.live else ', $0'}; data in {args.data_path}")
    return chosen


def narrate_all(args, chosen: list[Chosen], provider=None) -> list[dict]:
    """Run every chosen problem. `provider` is a seam for tests: a live run otherwise builds the real one."""
    from ledger import BudgetLedger
    from pipeline import HarnessPipeline
    from routing import ModelRouter
    from store import RunStore

    if provider is None and args.live:
        inner, profile = live_provider()
        provider = StageProvider(inner, redraw=args.illustrate)
        args.profile = profile
    elif provider is None:
        provider = StageProvider()
    profile = getattr(args, "profile", None) or "standard"
    ledger = None
    if args.live:
        ledger = BudgetLedger(args.data_path / "budget.sqlite3", round(args.cap_usd * 1_000_000), period="total")
        provider.is_live = True
    pipeline = HarnessPipeline(args.data_path / "inputs", provider, router=ModelRouter(profile), ledger=ledger,
                               run_store=RunStore(args.data_path / "runs.sqlite3"),
                               output_dir=args.data_path / "harness", method_check=False)
    snapshots = policies(args.data.resolve())
    outcomes: list[dict] = []
    stopped = None
    started = time.monotonic()
    for index, item in enumerate(chosen, 1):
        if stopped is not None:
            outcomes.append(_skipped(item, stopped))
            continue
        teacher = (item.record or {}).get("teacher_id") or "renarrate"
        policy = snapshots.get((teacher, int((item.record or {}).get("policy_version") or 1)))
        outcome = rewrite(args, item, provider=provider, pipeline=pipeline, policy=policy)
        outcomes.append(outcome)
        if args.live and (outcome["status"] in ("failed:budget_blocked",) or outcome.get("refusal") == "budget_blocked"):
            stopped = "budget_blocked"  # the ledger refused a call: no later problem may start
        repairs = f", {outcome['repairs']} repair(s)" if outcome["repairs"] else ""
        print(f"  [{index}/{len(chosen)}] {outcome['label']}: {outcome['status']}"
              f" ({outcome['narrate_calls']} call(s){repairs})"
              f"{' · ' + outcome['refusal'] if outcome['refusal'] else ''}")
    args.elapsed = time.monotonic() - started
    args.ledger = ledger
    return outcomes


def _skipped(item: Chosen, why: str) -> dict:
    return {"label": item.label, "number": item.number, "note": item.note, "run": None,
            "status": f"skipped:{why}", "narrate_calls": 0, "repairs": 0, "refusal": None,
            "cost_micro_usd": 0, "blocks": 0, "render": "", "solution": None}


def write(args, chosen: list[Chosen], outcomes: list[dict]) -> dict:
    renders = [outcome.pop("render") for outcome in outcomes]
    solutions = {outcome["label"]: outcome.pop("solution", None) for outcome in outcomes}
    pages = {outcome["label"]: page for outcome, page in zip(outcomes, renders) if page}
    (args.out / "render.txt").write_text("\n".join(page for page in renders if page), encoding="utf-8")
    (args.out / "solutions.json").write_text(json.dumps(solutions, ensure_ascii=False, indent=1), encoding="utf-8")
    ledger = getattr(args, "ledger", None)
    cost = ledger.summary() if ledger is not None else None
    summary = {
        "title": args.title, "data": str(args.data.resolve()), "mode": "live" if args.live else "replay",
        "cap_usd": args.cap_usd, "set": args.set or "problems", "problems": len(outcomes),
        "rendered": len(pages), "statuses": _count(outcomes), "per_problem": outcomes,
        "cost": cost and {key: cost[key] for key in ("cap_micro_usd", "actual_micro_usd", "conservative_micro_usd",
                                                     "reserved_micro_usd", "remaining_micro_usd", "usage_unknown")},
        "seconds": round(getattr(args, "elapsed", 0.0), 1),
    }
    if args.live and cost is not None:
        summary["unsettled_micro_usd"] = cost["reserved_micro_usd"]
    comparison = None
    if not args.live and args.compare:
        theirs = recorded_pages(args.data.resolve(), args.title)
        comparison = compare_pages(pages, theirs)
        comparison["order"] = "set order (quality_lint writes worksheet order; compare by label)"
        (args.out / "comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=1),
                                                  encoding="utf-8")
        summary["comparison"] = {key: comparison[key] for key in ("same", "absent")}
        summary["comparison"]["differ"] = [item["label"] for item in comparison["differ"]]
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def _count(outcomes: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(outcome["status"], 0) + 1
    return counts


def report(args, summary: dict) -> None:
    print(f"\nrendered {summary['rendered']}/{summary['problems']}: "
          + ", ".join(f"{name}={count}" for name, count in sorted(summary["statuses"].items())))
    if summary.get("comparison"):
        found = summary["comparison"]
        print(f"render vs the stored page: same {found['same']}/{summary['rendered']}"
              + (f", differs: {', '.join(found['differ'])}" if found["differ"] else "")
              + (f", no stored page: {', '.join(found['absent'])}" if found["absent"] else ""))
    if summary["cost"]:
        money = summary["cost"]
        print(f"cost ${money['actual_micro_usd'] / 1e6:.4f} exact + ${money['conservative_micro_usd'] / 1e6:.4f} "
              f"upper bound; unsettled ${money['reserved_micro_usd'] / 1e6:.4f}; "
              f"cap ${money['cap_micro_usd'] / 1e6:.2f}, left ${money['remaining_micro_usd'] / 1e6:.4f}")
    bad = [outcome for outcome in summary["per_problem"] if not outcome["status"] in ("draft",)]
    for outcome in bad:
        print(f"  {outcome['label']}: {outcome['status']}{' · ' + outcome['refusal'] if outcome['refusal'] else ''}")
    print(f"\n{summary['seconds']}s · {args.out}")


def main(argv: list[str] | None = None, *, provider=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, required=True, help="a recorded server data dir (read only)")
    parser.add_argument("--title", required=True, help="worksheet title (exact)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--set", choices=("judged",), help="the fixed 20-problem judged set")
    group.add_argument("--problems", help="\"공통 3,확통 28,…\"")
    parser.add_argument("--out", type=Path, required=True, help="folder for the render, pages and summary")
    parser.add_argument("--replay", action="store_true", help="answer the explanation from the recording ($0, default)")
    parser.add_argument("--live", action="store_true", help="call the model for the explanation (needs --cap-usd)")
    parser.add_argument("--cap-usd", type=float, default=None, help="hard spending cap of this run, in USD")
    parser.add_argument("--illustrate", action="store_true", help="draw the figures again instead of replaying them")
    parser.add_argument("--no-compare", action="store_true", help="do not compare with the stored page")
    args = parser.parse_args(argv)
    if args.replay and args.live:
        parser.error("--replay and --live are exclusive")
    args.live = bool(args.live)
    args.compare = not args.no_compare
    args.stamp = time.strftime("%Y%m%d-%H%M%S")
    check_args(parser, args)
    chosen = setup(args)
    outcomes = narrate_all(args, chosen, provider=provider)
    summary = write(args, chosen, outcomes)
    report(args, summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
