"""A free regression bench: today's checks and page assembly over recorded model outputs, with no model call.

    python rerun_recorded.py --data <data-dir> [--data <dir2> ...]              # print the table
    python rerun_recorded.py --data <dir> --baseline <file.json> --write-baseline
    python rerun_recorded.py --data <dir> --baseline <file.json>                # exit 1 when a gate is worse

A data dir is a server data folder kept from a paid run: `runs.sqlite3` (every generation's result), `app.sqlite3`
(the worksheets, for each problem's text) and `harness/rejected/<run>/<stage>-<n>.json` (outputs a check refused).
For every finished generation the bench recomputes, with the code as it is now:

1. verification - the recorded paths go through `OpenStages._open_explore` again (the recorded independent answer
   and the recorded paths stand in for the two model calls; the method check, which is a model call, is off);
2. narration - the recorded narrate output goes through `doc_narration.validate_document` with the densities and
   plan today's code builds, and once more with the recorded ones when they differ;
3. assembly - `server.harness.LiveHarness._checks` / `._solution` build the page, `quality_lint.lint_solution`
   counts what it shows;
4. rejected outputs - each refused explore / narrate output is checked again (how many would pass now).

Nothing of the recordings is printed or stored: counts, run ids cut to 8 characters, and check messages with
formulas, quoted text, digits and every non-ASCII character removed.

Gates (`--baseline` without `--write-baseline`; the totals over all data dirs are compared):

    unreadable                           more runs the bench could not rebuild
    verify_regressions                   more selected (accepted) paths that now fail a check
    level_downgrades                     more paths recorded cross_checked that are now lower
    drafts_now                           fewer explanations the server would release
    narration_regressions                more accepted documents refused under today's plan
    narration_regressions_recorded_plan  more accepted documents refused under the plan they were written to
    cautions_shown                       fewer caution blocks on the page
    cautions_dropped                     more cautions written by the model and missing from the page
    rejected_explore_pass_now            fewer refused explore outputs that today's checks would accept (a fix undone)
    rejected_narrate_pass_now            fewer refused narrate outputs that today's checks would accept
    formula_only_share                   share of steps shown as a bare formula up by more than 1 point
    summary_is_step_labels               more summaries that say nothing
    raw_notation                         more raw grammar in sentences, formulas a display cannot set
    empty_step                           more steps with neither words nor a formula

`cas_timeouts` (checks that did not finish) is printed but not gated: it follows machine load. A check that
never finishes leaves its path unverified, which the gates above already count.

A baseline is for one set of recordings: when the number of runs differs the bench exits 2 instead of comparing.
Exit 0 means no gate is worse. `--limit N` is for a quick look and never compares.

CAS work: `open_checks.bounded` starts a Python process per batch, which is most of the bench's time. By default
(`--cas inprocess`) each worker runs the same `open_checks._run` in its own process under an alarm with the same
timeout; `--cas subprocess` uses `bounded` exactly as production does (slower). A memo next to the baseline
(`--memo`, default `<baseline folder>/memo`) keeps each run's counts under a hash of the run's inputs and of
every engine and server source file, so a second run after a small change is fast; it holds counts only and is
never written inside the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import sqlite3
import sys
import time
import warnings
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for _path in (ROOT / "experiments/solution_space", ROOT, HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

SCHEMA = 2
LOWER_IS_BETTER = ("unreadable", "verify_regressions", "level_downgrades", "narration_regressions",
                   "narration_regressions_recorded_plan", "cautions_dropped", "summary_is_step_labels",
                   "raw_notation", "empty_step")
HIGHER_IS_BETTER = ("drafts_now", "cautions_shown", "rejected_explore_pass_now", "rejected_narrate_pass_now")
SHARE_SLACK = 1.0  # points of formula-only share
OFFENDER_FLAGS = ("unreadable", "verify_regressions", "level_downgrades", "drafts_lost", "narration_regressions",
                  "narration_regressions_recorded_plan", "cautions_dropped")
ROWS = (
    ("runs", ("runs", "unfinished", "not_generation", "no_solution", "catalog_skipped", "replayed", "recorded_failed",
              "unreadable", "no_source_text")),
    ("verification", ("paths", "verify_regressions", "other_paths_failing", "level_same", "level_downgrades",
                      "level_upgrades", "paths_value_checked", "paths_value_unshown", "paths_trap_confirmed",
                      "cas_timeouts")),
    ("narration", ("narration_recorded_fallback", "narration_checked", "narration_accepted",
                   "narration_regressions", "narration_regressions_recorded_plan", "narration_undecided",
                   "plan_changed", "density_changed", "depth_changed")),
    ("page", ("drafts_then", "drafts_now", "drafts_lost", "assembled", "cautions_planned", "cautions_written",
              "cautions_shown", "cautions_dropped", "cautions_shown_then", "steps", "formula_only",
              "formula_only_share", "formula_only_then", "summary_is_step_labels", "summary_joins_headings",
              "raw_notation", "empty_step")),
    ("rejected", ("rejected_explore", "rejected_explore_pass_now", "rejected_narrate", "rejected_narrate_pass_now",
                  "rejected_unreadable")),
)


def mask(text: object) -> str:
    """A check message with everything that could come from a recording removed: formulas, quoted text,
    parentheses, lists, digits and every character that is not plain ASCII prose."""
    text = re.sub(r"\$[^$]*\$", "$..$", str(text))
    text = re.sub(r"(?<![A-Za-z])'[^']*'", "'..'", text)
    for _ in range(8):
        shorter = re.sub(r"\([^()]*\)", "", text)
        if shorter == text:
            break
        text = shorter
    text = re.sub(r"\[[^\]]*\]", "[..]", text)
    text = re.sub(r"\d+", "#", text)
    text = re.sub(r"[^A-Za-z#$.'\[\] ,;:/-]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:120]


def reason_key(message: object) -> str:
    """One refusal as a countable kind: the message's first clause, masked."""
    return mask(str(message).split("; ")[0])


def report_key(report) -> str:
    return mask(f"{report.kind} {report.status}: {str(report.evidence).split(':')[0]}")


# --------------------------------------------------------------------------------------------------------------
# CAS: the same checks, counted, optionally without a process per batch


class _CasTimeout(BaseException):
    """Raised by the alarm; a BaseException so that no check's own `except Exception` swallows it."""


_STATE: dict = {"timeouts": 0, "ready": None}


def _bounded_inprocess(jobs, timeout: float = 20.0):
    import open_checks

    def expire(_signum, _frame):
        raise _CasTimeout

    previous = signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, timeout)
    try:
        # The same JSON round trip the child process makes, so results have the same types
        return json.loads(json.dumps(open_checks._run(json.loads(json.dumps(jobs))), default=str))
    except _CasTimeout:
        return None
    except Exception:  # noqa: BLE001 - a child that died is None in production too
        return None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def prepare(cas: str) -> None:
    """Import the engine once per process and route every module's `bounded` through a counting wrapper."""
    if _STATE["ready"] == cas:
        return
    import doc_narration
    import open_checks
    import open_stages
    import open_verification

    import server.harness  # noqa: F401 - also puts the engine on sys.path for the server's own imports
    warnings.simplefilter("ignore")  # after the imports: SymPy installs its own filter for its deprecations
    real = _STATE.setdefault("real_bounded", open_checks.bounded)
    run = _bounded_inprocess if cas == "inprocess" else real

    def counted(jobs, timeout: float = 20.0):
        results = run(jobs, timeout)
        if results is None:
            _STATE["timeouts"] += 1
        return results

    for module in (open_checks, open_verification, open_stages, doc_narration):
        module.bounded = counted
    _STATE.setdefault("verify", open_stages.verify_open_path)
    _STATE["ready"] = cas


# --------------------------------------------------------------------------------------------------------------
# Part 1: verification


def _grade(facts, output: dict, answers: list, audience: str, text: str, first_try: bool = False):
    """The recorded explore output graded by `OpenStages._open_explore` itself. Returns what each path got
    ({id: path, reports, level, unshown}), the eligible ids, the reports, the levels and the rejection, if any."""
    import open_stages
    from contracts import ContractError

    graded: dict[str, dict] = {}
    real = _STATE["verify"]

    def recording(facts_, path, independent, unshown=None):
        reports, level = real(facts_, path, independent, unshown)
        graded[path.id] = {"path": path, "reports": list(reports), "level": level, "unshown": list(unshown or [])}
        return reports, level

    class Replay(open_stages.OpenStages):
        asked = 0

        def _quality_call(self, _request, _run_id, stage, _context, _schema, _runtime, check, **_kwargs):
            if stage != "crosscheck":
                return check(output)
            answer = answers[min(self.asked, len(answers) - 1)] if answers else None
            self.asked += 1
            return check({"final_answer": answer}) if isinstance(answer, str) else None

        def _method_reports(self, *_args, **_kwargs):
            return []  # the method check is a model call

    runtime = {"calls": 0, "repair_used": False,
               "spec": SimpleNamespace(request_key="replay:initial" if first_try else "replay:repair")}
    open_stages.verify_open_path = recording
    try:
        _paths, eligible, reports, levels = Replay()._open_explore(
            SimpleNamespace(direction={}), "replay", runtime, {"audience_id": audience}, facts, text, audience=audience)
        return graded, [path.id for path in eligible], list(reports), dict(levels), None
    except ContractError as error:
        reports = [report for item in graded.values() for report in item["reports"]]
        return graded, [], reports, {}, error
    finally:
        open_stages.verify_open_path = real


def _independent_answers(record: dict) -> list:
    """The independent answers the run asked for, in order, from its stage artifacts. A recording without them
    falls back to the path's own answer when the recorded check says they agreed."""
    found = []
    for key, value in (record.get("stage_artifacts") or {}).items():
        parts = key.split(":")
        if len(parts) >= 3 and parts[-3] == "crosscheck" and isinstance(value, dict):
            found.append((int(parts[-2]) if parts[-2].isdigit() else 0, value.get("final_answer")))
    answers = [answer for _, answer in sorted(found, key=lambda item: item[0]) if isinstance(answer, str)]
    if answers:
        return answers
    stored = (record.get("provenance") or {}).get("independent_answer")
    if isinstance(stored, str):
        return [stored]
    selected = record.get("selected_path") or {}
    if any(c.get("kind") == "independent_answer" and c.get("status") == "pass" and c.get("target") == selected.get("id")
           for c in record.get("checks") or []):
        from open_verification import answer_text
        return [answer_text(selected.get("final_answer"))]
    return []


def _verify(record: dict, facts, audience: str, text: str, counts: Counter, reasons: Counter, flags: set):
    from audience import audience_reports
    from generation_steps import guessed_source, release_level
    selected_id = record["selected_path"]["id"]
    output = {"paths": deepcopy(record.get("candidates") or [record["selected_path"]])}
    graded, eligible, reports, levels, _error = _grade(facts, output, _independent_answers(record), audience, text)
    if selected_id not in graded:
        raise LookupError("selected path is not among the recorded candidates")
    for path_id, item in graded.items():
        counts["paths"] += 1
        counts["paths_value_checked"] += any(r.kind == "value" and r.status == "pass" for r in item["reports"])
        counts["paths_value_unshown"] += bool(item["unshown"])
        counts["paths_trap_confirmed"] += any(trap.get("confirmed") for trap in item["path"].traps)
        if path_id != selected_id and path_id not in eligible:
            counts["other_paths_failing"] += 1
    mine = graded[selected_id]
    ok = selected_id in eligible
    if not ok:
        counts["verify_regressions"] += 1
        flags.add("verify_regressions")
        for report in [*mine["reports"], *audience_reports(mine["path"], audience)]:
            if report.status == "fail":
                reasons[report_key(report)] += 1
    # The released level is the pipeline's own rule: a guessed condition is never more than needs_review
    level = "contradiction" if not ok else release_level(levels[selected_id], not guessed_source(facts))
    recorded = (record.get("provenance") or {}).get("verification_level")
    order = {"contradiction": 0, "needs_review": 1, "cross_checked": 2, "verified": 2}
    if recorded in order:
        change = order[level] - order[recorded]
        counts["level_same" if change == 0 else "level_upgrades" if change > 0 else "level_downgrades"] += 1
        if change < 0:
            flags.add("level_downgrades")
    eligible_paths = [graded[path_id]["path"] for path_id in eligible]
    return mine["path"], eligible_paths, reports, level


# --------------------------------------------------------------------------------------------------------------
# Part 2: narration


def _plan(record: dict, facts, selected, eligible: list, audience: str, text: str, counts: Counter) -> dict:
    """Densities, plan and alternative as they stand before the narrate call, by the pipeline's own planning steps."""
    from generation_steps import explanation_depth, first_profile, plan_explanation
    provenance = record.get("provenance") or {}
    profile = provenance.get("profile") or {}
    pre = first_profile(facts, text, audience)
    _post, depth = explanation_depth(selected, eligible, pre, text, profile.get("requested"))
    frame, densities, alternative, plan = plan_explanation(
        selected, eligible, pre, audience, text, (record.get("document") or {}).get("frame") or "standard", depth)
    then = profile.get("explanation_plan")
    counts["depth_changed"] += profile.get("explain_depth") not in (None, depth)
    counts["density_changed"] += provenance.get("step_density") not in (None, densities)
    counts["plan_changed"] += then is not None and json.loads(json.dumps(plan)) != then
    return {"frame": frame, "depth": depth, "densities": densities, "plan": plan, "alternative": alternative}


def _narrate_output(record: dict) -> dict | None:
    """What the narrate call returned: its stage artifact; for a recording without one, the stored document."""
    found = []
    for key, value in (record.get("stage_artifacts") or {}).items():
        parts = key.split(":")
        if len(parts) >= 3 and parts[-3] == "narrate" and isinstance(value, dict):
            found.append((int(parts[-2]) if parts[-2].isdigit() else 0, value))
    if found:
        return deepcopy(max(found, key=lambda item: item[0])[1])
    if record.get("narration") and isinstance(record.get("document"), dict):
        return {**deepcopy(record["document"]), "steps": deepcopy(record["narration"])}
    return None


def _validate(output: dict, selected, text: str, frame: str, densities, plan, alternative):
    """(narration, document, refusals, undecided) by the pipeline's own narration check, where a check that breaks
    on what the model wrote is a refused document."""
    from contracts import ContractError
    from generation_steps import CheckCrashed, narration_check
    try:
        narration, document = narration_check(deepcopy(output), selected, text, frame, densities, plan, alternative)
        return narration, document, [], False
    except CheckCrashed as error:
        return None, None, [f"validator raised {type(error.__cause__).__name__}"], False
    except ContractError as error:
        details = list(getattr(error, "details", None) or [str(error)])
        return None, None, details, "could not be checked" in str(error)


def _recorded_plan(record: dict, paths: list):
    provenance = record.get("provenance") or {}
    plan = (provenance.get("profile") or {}).get("explanation_plan")
    densities = provenance.get("step_density")
    needed = {"concept", "full", "brief", "check", "teacher_points", "cautions"}
    if not isinstance(plan, dict) or not isinstance(densities, dict) or not needed <= set(plan):
        return None
    alternative = next((path for path in paths if path.id == plan.get("alternative")), None)
    if plan.get("alternative") and alternative is None:
        return None
    return densities, plan, alternative


# --------------------------------------------------------------------------------------------------------------
# Part 3: the page


def _problem(task: dict, text: str):
    from server.models import Problem
    stored = task.get("problem")
    if stored:
        try:
            return Problem.model_validate_json(json.dumps({k: v for k, v in stored.items() if k != "solution"}))
        except ValueError:
            pass
    return Problem(id="recorded", number="1", text=text)


def _result(record: dict, **changes):
    fields = {"selected_path": record.get("selected_path"), "narration": record.get("narration") or [],
              "document": record.get("document") or {}, "provenance": deepcopy(record.get("provenance") or {}),
              "extracted": record.get("extracted") or {}, "checks": record.get("checks") or [],
              "illustration": record.get("illustration"), "generation_id": record.get("generation_id"),
              "human_review_pending": list(record.get("human_review_pending") or []), "state": record.get("state"),
              "failure_code": record.get("failure_code"), "reason": record.get("reason")}
    return SimpleNamespace(**{**fields, **changes})


def _refusal(result) -> str | None:
    """The code the server refuses this result with, or None when it would be released."""
    from server.harness import _is_releasable_proof, _refuse_unreleasable
    from server.models import APIError
    try:
        _refuse_unreleasable(result, _is_releasable_proof(result))
    except APIError as error:
        return str(error.code)
    return None


def _page(task: dict, record: dict, result, frame: str, text: str, plan: dict, counts: Counter, flags: set) -> None:
    from quality_lint import lint_solution

    from server.harness import GenerationInput, LiveHarness, _is_releasable_proof
    path = result.selected_path
    is_proof = _is_releasable_proof(result)
    request = GenerationInput(_problem(task, text), "replay", frame,
                              policy_version=int(record.get("policy_version") or 1))
    checks = LiveHarness._checks(result, path, is_proof)
    solution = LiveHarness._solution(request, result, path, checks, is_proof).model_dump(mode="json")
    counts["assembled"] += 1
    lint = lint_solution(solution, {step["id"]: step for step in path["steps"]})
    for name in ("steps", "formula_only", "summary_is_step_labels", "summary_joins_headings", "empty_step"):
        counts[name] += lint[name]
    counts["raw_notation"] += lint["raw_in_prose"] + lint["raw_in_formula"] + lint["unbalanced_latex"]
    shown = sum(1 for block in solution["document"] if block["kind"] == "mistake" and block["edition"] != "teacher")
    written = len((result.document or {}).get("mistakes") or [])
    counts["cautions_planned"] += len(plan.get("cautions") or [])
    counts["cautions_written"] += written
    counts["cautions_shown"] += shown
    if written > shown:
        counts["cautions_dropped"] += written - shown
        flags.add("cautions_dropped")


def _page_then(task: dict, record: dict, counts: Counter) -> None:
    """What the recording's own page showed (the solution stored with the worksheet), for comparison only."""
    from quality_lint import lint_solution
    stored = (task.get("problem") or {}).get("solution") or {}
    if stored.get("generationId") != record.get("generation_id") or not stored.get("document"):
        return
    lint = lint_solution(stored, {step["id"]: step for step in record["selected_path"]["steps"]})
    counts["formula_only_then"] += lint["formula_only"]
    counts["cautions_shown_then"] += sum(1 for block in stored["document"]
                                         if block.get("kind") == "mistake" and block.get("edition") != "teacher")


# --------------------------------------------------------------------------------------------------------------
# Part 4: refused outputs


def _rejected(task: dict, record: dict, facts, audience: str, text: str | None, narrate, counts: Counter,
              why: Counter | None = None) -> None:
    from contracts import decode_wire
    for name, raw in task.get("rejected") or []:
        stage = name.split("-")[0]
        try:
            body = json.loads(raw)
            output = body.get("output")
            if stage == "explore":
                counts["rejected_explore"] += 1
                if not isinstance(output, dict) or facts is None:
                    raise LookupError("no output or facts")
                answers = [body["independent_answer"]] if isinstance(body.get("independent_answer"), str) else []
                *_, error = _grade(facts, decode_wire("explore", output), answers, audience, text or "",
                                   first_try=body.get("attempt") == 1)
                counts["rejected_explore_pass_now"] += error is None
            elif stage == "narrate":
                counts["rejected_narrate"] += 1
                if not isinstance(output, dict) or narrate is None:
                    raise LookupError("no output or selected path")
                narration, *_ = _validate(output, narrate["selected"], text or "", narrate["frame"],
                                          narrate["densities"], narrate["plan"], narrate["alternative"])
                counts["rejected_narrate_pass_now"] += narration is not None
        except Exception as error:  # noqa: BLE001 - an output the bench cannot read is counted, never fatal
            counts["rejected_unreadable"] += 1
            if why is not None:
                why[f"refused {stage} output: {type(error).__name__}"] += 1


# --------------------------------------------------------------------------------------------------------------
# One run


def replay(task: dict) -> dict:
    """Everything the bench says about one recorded run: counts, masked reasons, flags. Never raises."""
    counts: Counter = Counter()
    reasons = {"verify": Counter(), "narration": Counter(), "narration_recorded_plan": Counter(),
               "unreadable": Counter(), "rejected": Counter()}
    flags: set[str] = set()
    before = _STATE["timeouts"]

    def unreadable(part: str, error: BaseException) -> None:
        counts["unreadable"] += 1
        flags.add("unreadable")
        reasons["unreadable"][f"{part}: {type(error).__name__}"] += 1

    try:
        prepare(task.get("cas") or "inprocess")
        from contracts import ExtractedFacts
        record = json.loads(task["result_json"])
        provenance = record.get("provenance") or {}
        text = task.get("text")
        facts, narrate = None, None
        counts["runs"] += 1
        if provenance.get("operation"):
            counts["not_generation"] += 1
        elif not isinstance(record.get("selected_path"), dict):
            counts["no_solution"] += 1
            if record.get("extracted"):
                try:
                    facts = ExtractedFacts.from_dict(record["extracted"])
                except Exception:  # noqa: BLE001 - only the refused outputs need them
                    facts = None
        elif provenance.get("open_mode") is False:
            counts["catalog_skipped"] += 1
        else:
            narrate = _generation(task, record, text, counts, reasons, flags, unreadable)
            facts = narrate.pop("facts", None) if narrate else None
            narrate = narrate if narrate and narrate.get("plan") else None
        audience = provenance.get("audience_focus") or provenance.get("audience") or getattr(facts, "audience", "h1s1")
        _rejected(task, record, facts, audience, text, narrate, counts, reasons["rejected"])
    except (Exception, _CasTimeout) as error:  # noqa: BLE001 - one run never stops the bench
        unreadable("run", error)
    counts["cas_timeouts"] = _STATE["timeouts"] - before
    return {"id": str(task.get("run_id"))[:8], "counts": dict(counts), "flags": sorted(flags),
            "reasons": {name: dict(counter) for name, counter in reasons.items()}}


def _generation(task: dict, record: dict, text: str | None, counts: Counter, reasons: dict, flags: set,
                unreadable) -> dict | None:
    from contracts import ExtractedFacts
    from generation_steps import release_state
    provenance = record.get("provenance") or {}
    try:
        facts = ExtractedFacts.from_dict(record["extracted"])
        audience = provenance.get("audience_focus") or provenance.get("audience") or facts.audience
        selected, eligible, reports, level = _verify(record, facts, audience, text or "", counts, reasons["verify"],
                                                     flags)
    except Exception as error:  # noqa: BLE001
        unreadable("verification", error)
        return None
    counts["replayed"] += 1
    context = {"facts": facts, "selected": selected}
    if record.get("state") not in ("draft_ready", "needs_review"):
        counts["recorded_failed"] += 1  # stopped after its paths were graded: there is no explanation to check
        return context
    recorded_fallback = bool(provenance.get("narration_fallback"))
    # The page is built from the document under the plan it passes: today's, else the one it was written to
    page = {"narration": record.get("narration") or [], "document": record.get("document") or {},
            "densities": provenance.get("step_density"),
            "plan": (provenance.get("profile") or {}).get("explanation_plan")}
    if text is None:
        counts["no_source_text"] += 1  # the sentence checks read the problem's own numbers; without it they say nothing
    try:
        context.update(_plan(record, facts, selected, eligible, audience, text or "", counts))
        output = None if recorded_fallback or text is None else _narrate_output(record)
        counts["narration_recorded_fallback"] += recorded_fallback
        if output is not None:
            counts["narration_checked"] += 1
            narration, document, refusals, undecided = _validate(
                output, selected, text, context["frame"], context["densities"], context["plan"], context["alternative"])
            if undecided:
                counts["narration_undecided"] += 1
            elif narration is None:
                counts["narration_regressions"] += 1
                flags.add("narration_regressions")
                reasons["narration"].update(reason_key(item) for item in refusals)
            else:
                counts["narration_accepted"] += 1
                page = {"narration": narration, "document": document, "densities": context["densities"],
                        "plan": context["plan"]}
            then = _recorded_plan(record, [selected, *eligible])
            same = then is not None and (then[0], then[1]) == (context["densities"],
                                                               json.loads(json.dumps(context["plan"])))
            if then is not None and not same:
                again, document, refusals, undecided = _validate(output, selected, text, context["frame"], *then)
                if again is not None and narration is None:
                    page = {"narration": again, "document": document, "densities": then[0], "plan": then[1]}
            else:
                again = narration
            if then is not None and again is None and not undecided:
                counts["narration_regressions_recorded_plan"] += 1
                flags.add("narration_regressions_recorded_plan")
                reasons["narration_recorded_plan"].update(reason_key(item) for item in refusals)
    except Exception as error:  # noqa: BLE001
        unreadable("narration", error)
    try:
        then_refused = _refusal(_result(record))
        state = "failed" if level == "contradiction" else release_state(level)
        now = deepcopy(provenance)
        now["verification_level"] = level if level != "contradiction" else "needs_review"
        if page["densities"] is not None:
            now["step_density"] = page["densities"]
        if "depth" in context:
            now.setdefault("profile", {})["explain_depth"] = context["depth"]
        result = _result(record, selected_path=asdict(selected), provenance=now, state=state,
                         checks=[asdict(report) for report in reports],
                         failure_code="provider_failure" if state == "failed" else None,
                         narration=page["narration"], document=page["document"])
        refused = _refusal(result)
        counts["drafts_then"] += then_refused is None
        counts["drafts_now"] += refused is None
        if then_refused is None and refused is not None:
            counts["drafts_lost"] += 1
            flags.add("drafts_lost")
        if refused is None:
            _page(task, record, result, context.get("frame", "standard"), text or "", page["plan"] or {}, counts,
                  flags)
        _page_then(task, record, counts)
    except Exception as error:  # noqa: BLE001
        unreadable("page", error)
    return context


def replay_twice(task: dict) -> dict:
    """A run with a check that did not finish is tried once more, so a busy machine does not move the numbers."""
    outcome = replay(task)
    if outcome["counts"].get("cas_timeouts"):
        again = replay(task)
        if again["counts"].get("cas_timeouts", 0) <= outcome["counts"]["cas_timeouts"]:
            return again
    return outcome


# --------------------------------------------------------------------------------------------------------------
# Reading a data dir


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def problem_index(data: Path) -> dict[str, dict]:
    """sha256 of the text the pipeline was sent -> the worksheet problem it came from. A run stores that hash
    (ingestion.ingest), so the match is exact or absent."""
    path = data / "app.sqlite3"
    found: dict[str, dict] = {}
    if not path.exists():
        return found
    from server.harness import pipeline_text
    from server.models import Problem
    try:
        with _connect(path) as db:
            sheets = [row[0] for row in db.execute("SELECT document FROM worksheets")]
    except sqlite3.Error:
        return found
    for raw in sheets:
        try:
            problems = json.loads(raw).get("problems") or []
        except ValueError:
            continue
        for stored in problems:
            try:
                problem = Problem.model_validate_json(
                    json.dumps({k: v for k, v in stored.items() if k != "solution"}))
                text = pipeline_text(problem)
            except (ValueError, AttributeError, TypeError):
                continue
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            entry = found.setdefault(digest, {"text": text, "problem": stored, "by_run": {}})
            run = (stored.get("solution") or {}).get("generationId")
            if run:  # the same text in two worksheets: each run finds the problem that holds its own page
                entry["by_run"][run] = stored
    return found


def tasks_of(data: Path, cas: str, limit: int | None) -> tuple[list[dict], int]:
    index = problem_index(data)
    tasks, unfinished = [], 0
    with _connect(data / "runs.sqlite3") as db:
        rows = db.execute("SELECT run_id, result_json FROM runs ORDER BY created_at, run_id").fetchall()
    for run_id, raw in rows:
        if not raw:
            unfinished += 1
            continue
        try:
            record = json.loads(raw)
        except ValueError:
            record = {}
        match = index.get(str((record.get("source") or {}).get("document_hash")))
        folder = data / "harness" / "rejected" / run_id
        rejected = []
        if folder.is_dir():
            for file in sorted(folder.iterdir()):
                if file.suffix == ".json" and file.name.split("-")[0] in ("explore", "narrate"):
                    rejected.append((file.name, file.read_text(encoding="utf-8")))
        if limit is not None and (len(tasks) >= limit or not isinstance(record.get("selected_path"), dict)):
            continue
        tasks.append({"run_id": run_id, "result_json": raw, "cas": cas, "rejected": rejected,
                      "text": match["text"] if match else None,
                      "problem": (match["by_run"].get(record.get("generation_id")) or match["problem"]) if match
                      else None})
    return tasks, unfinished


def code_hash() -> str:
    """Every source file the numbers depend on: the engine, the server and this folder's two modules."""
    digest = hashlib.sha256(f"schema {SCHEMA}".encode())
    # The engine folder can hold a virtualenv of its own: its thousands of files are not our code
    engine = [path for path in (ROOT / "experiments/solution_space").rglob("*") if ".venv" not in path.parts]
    files = [*sorted(path for path in engine if path.suffix == ".py"),
             *sorted(path for path in engine if path.suffix == ".json"),
             *sorted(path for path in (ROOT / "server").rglob("*.py") if ".venv" not in path.parts),
             HERE / "quality_lint.py", HERE / "judge.py", Path(__file__).resolve()]
    for file in files:
        if "__pycache__" in file.parts or not file.is_file():
            continue
        digest.update(str(file.relative_to(ROOT)).encode())
        digest.update(file.read_bytes())
    return digest.hexdigest()


def run_tasks(tasks: list[dict], workers: int, memo: Path | None, code: str) -> list[dict]:
    outcomes: list[dict | None] = [None] * len(tasks)
    keys = [hashlib.sha256((code + json.dumps(task, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()
            for task in tasks] if memo else []
    todo = []
    for index, _task in enumerate(tasks):
        file = memo / keys[index][:2] / f"{keys[index]}.json" if memo else None
        if file is not None and file.exists():
            try:
                outcomes[index] = json.loads(file.read_text())
                continue
            except ValueError:
                pass
        todo.append(index)
    if workers <= 1:
        done = (replay_twice(tasks[index]) for index in todo)
        results = list(zip(todo, done))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = [(index, pool.submit(replay_twice, tasks[index])) for index in todo]
            results = []
            for index, future in futures:
                try:
                    results.append((index, future.result()))
                except Exception as error:  # noqa: BLE001 - a worker that died takes only its own run
                    results.append((index, {"id": str(tasks[index]["run_id"])[:8], "flags": ["unreadable"],
                                            "counts": {"runs": 1, "unreadable": 1},
                                            "reasons": {"unreadable": {f"worker: {type(error).__name__}": 1}}}))
    for index, outcome in results:
        outcomes[index] = outcome
        clean = not outcome["counts"].get("cas_timeouts") and not outcome["counts"].get("unreadable")
        if memo and clean:
            file = memo / keys[index][:2] / f"{keys[index]}.json"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(outcome))
    return [outcome for outcome in outcomes if outcome is not None]


# --------------------------------------------------------------------------------------------------------------
# Numbers, table, gates


def summarize(outcomes: list[dict], unfinished: int = 0) -> dict:
    counts: Counter = Counter({"unfinished": unfinished})
    reasons: dict[str, Counter] = {}
    offenders: dict[str, list[str]] = {flag: [] for flag in OFFENDER_FLAGS}
    for outcome in outcomes:
        counts.update(outcome["counts"])
        for name, found in outcome.get("reasons", {}).items():
            reasons.setdefault(name, Counter()).update(found)
        for flag in outcome.get("flags", []):
            offenders.setdefault(flag, []).append(outcome["id"])
    numbers = {name: counts[name] for _, names in ROWS for name in names if name != "formula_only_share"}
    numbers["formula_only_share"] = round(100 * counts["formula_only"] / counts["steps"], 1) if counts["steps"] else 0.0
    return {"numbers": numbers, "reasons": {name: dict(found) for name, found in reasons.items()},
            "offenders": {flag: sorted(ids) for flag, ids in offenders.items()}}


def merge(summaries: list[dict]) -> dict:
    counts: Counter = Counter()
    reasons: dict[str, Counter] = {}
    offenders: dict[str, list[str]] = {}
    for summary in summaries:
        counts.update({k: v for k, v in summary["numbers"].items() if k != "formula_only_share"})
        for name, found in summary["reasons"].items():
            reasons.setdefault(name, Counter()).update(found)
        for flag, ids in summary["offenders"].items():
            offenders.setdefault(flag, []).extend(ids)
    numbers = dict(counts)
    numbers["formula_only_share"] = round(100 * counts["formula_only"] / counts["steps"], 1) if counts["steps"] else 0.0
    return {"numbers": numbers, "reasons": {name: dict(found) for name, found in reasons.items()},
            "offenders": {flag: sorted(ids) for flag, ids in offenders.items()}}


def table(columns: dict[str, dict]) -> str:
    names = list(columns)
    width = max(36, *(len(name) for _, rows in ROWS for name in rows)) + 2
    lines = [" " * width + "".join(f"{name[-14:]:>15}" for name in names)]
    for section, rows in ROWS:
        lines.append(f"[{section}]")
        for row in rows:
            cells = "".join(f"{columns[name]['numbers'].get(row, 0):>15}" for name in names)
            lines.append(f"  {row:<{width - 2}}{cells}")
    return "\n".join(lines)


def top_reasons(summary: dict, limit: int = 8) -> str:
    lines = []
    for name, found in summary["reasons"].items():
        if not found:
            continue
        lines.append(f"[{name}]")
        lines += [f"  {count:>4}  {key}" for key, count in Counter(found).most_common(limit)]
    return "\n".join(lines)


def compare(now: dict, baseline: dict) -> list[str]:
    """The gates that are worse than the baseline, one line each. Empty when none is."""
    mine, theirs = now["numbers"], baseline["numbers"]
    failures = []

    def offenders(gate: str) -> str:
        flag = "drafts_lost" if gate == "drafts_now" else gate
        new = sorted(set(now.get("offenders", {}).get(flag, [])) - set(baseline.get("offenders", {}).get(flag, [])))
        return f" (new: {', '.join(new[:12])}{' ...' if len(new) > 12 else ''})" if new else ""

    for gate in LOWER_IS_BETTER:
        if mine.get(gate, 0) > theirs.get(gate, 0):
            failures.append(f"{gate}: {mine.get(gate, 0)} > baseline {theirs.get(gate, 0)}{offenders(gate)}")
    for gate in HIGHER_IS_BETTER:
        if mine.get(gate, 0) < theirs.get(gate, 0):
            failures.append(f"{gate}: {mine.get(gate, 0)} < baseline {theirs.get(gate, 0)}{offenders(gate)}")
    if mine.get("formula_only_share", 0) > theirs.get("formula_only_share", 0) + SHARE_SLACK:
        failures.append(f"formula_only_share: {mine.get('formula_only_share', 0)} > baseline "
                        f"{theirs.get('formula_only_share', 0)} + {SHARE_SLACK}")
    return failures


def _memo_dir(args) -> Path | None:
    if args.no_memo or args.limit is not None and args.memo is None:
        return None
    memo = args.memo or (args.baseline.parent / "memo" if args.baseline else None)
    if memo is None:
        return None
    memo = memo.resolve()
    inside = ROOT in memo.parents or memo == ROOT
    if inside and (len(memo.relative_to(ROOT).parts) < 2 or memo.relative_to(ROOT).parts[0] != "references"):
        raise SystemExit(f"--memo must be outside the repository (or under its ignored references/): {memo}")
    return memo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, action="append", required=True, help="a recorded server data dir")
    parser.add_argument("--baseline", type=Path, default=None, help="gate numbers to compare with (or to write)")
    parser.add_argument("--write-baseline", action="store_true", help="store this run's numbers as the baseline")
    parser.add_argument("--limit", type=int, default=None, help="only the first N solved runs of each data dir (no gate)")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 2))
    parser.add_argument("--cas", choices=("inprocess", "subprocess"), default="inprocess")
    parser.add_argument("--memo", type=Path, default=None, help="folder for per-run memo files")
    parser.add_argument("--no-memo", action="store_true")
    args = parser.parse_args(argv)
    if args.write_baseline and (args.baseline is None or args.limit is not None):
        parser.error("--write-baseline needs --baseline and no --limit")
    os.environ.setdefault("PYTHONHASHSEED", "0")  # workers and CAS children order their sets the same way each time
    started = time.monotonic()
    memo = _memo_dir(args)
    code = code_hash() if memo else ""
    columns: dict[str, dict] = {}
    for data in args.data:
        tasks, unfinished = tasks_of(data.resolve(), args.cas, args.limit)
        columns[data.resolve().name] = summarize(run_tasks(tasks, args.workers, memo, code), unfinished)
    total = merge(list(columns.values()))
    print(table({**columns, "total": total} if len(columns) > 1 else columns))
    reasons = top_reasons(total)
    if reasons:
        print("\nwhy (masked, all data dirs):\n" + reasons)
    print(f"\n{total['numbers'].get('runs', 0)} runs in {time.monotonic() - started:.0f}s "
          f"({args.cas} CAS, {args.workers} workers{', memo' if memo else ''})")
    if args.write_baseline:
        args.baseline.parent.mkdir(parents=True, exist_ok=True)
        args.baseline.write_text(json.dumps({
            "schema": SCHEMA, "data": sorted(columns), "numbers": total["numbers"], "offenders": total["offenders"],
            "per_data": {name: column["numbers"] for name, column in columns.items()}}, indent=1, sort_keys=True))
        print(f"baseline written: {args.baseline}")
        return 0
    if args.baseline is None or args.limit is not None:
        return 0
    baseline = json.loads(args.baseline.read_text())
    if baseline.get("schema") != SCHEMA or baseline["numbers"].get("runs") != total["numbers"].get("runs"):
        print(f"baseline does not match these recordings (schema {baseline.get('schema')}, "
              f"{baseline['numbers'].get('runs')} runs; now schema {SCHEMA}, {total['numbers'].get('runs')} runs)")
        return 2
    failures = compare(total, baseline)
    if failures:
        print("\nWORSE THAN BASELINE:\n" + "\n".join("  " + line for line in failures))
        return 1
    print("\nno gate is worse than the baseline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
