"""Open-curriculum explore, independent cross-check and narration formula checks (HarnessPipeline mixin)."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, replace

from audience import audience_reports, grade_rejection
from contracts import EXPLORE_SCHEMA, ContractError, GeneratedPath, object_schema
from contracts import rejected as _rejected
from doc_narration import step_order_problems
from method_names import explore_method_catalog, open_move_vocabulary
from open_checks import bounded

FIGURE_CHOICES = "[그림 선지]"  # the heading server.harness.pipeline_text writes when the choices are figures
from open_verification import (
    OPEN_CONTRACT,
    normalize_moves,
    number_choices,
    underived_quantities,
    unused_conditions,
    verify_open_path,
)
from prose_checks import _BARE_FUNCTION as _BARE_FUNCTION  # noqa: PLC0414 - explicit re-export
from prose_checks import _BARE_RUN as _BARE_RUN  # noqa: PLC0414 - explicit re-export
from prose_checks import _IRREGULAR_POLITE as _IRREGULAR_POLITE  # noqa: PLC0414 - explicit re-export
from prose_checks import _LEIBNIZ as _LEIBNIZ  # noqa: PLC0414 - explicit re-export
from prose_checks import _NAME_WORD as _NAME_WORD  # noqa: PLC0414 - explicit re-export
from prose_checks import _OPERATOR as _OPERATOR  # noqa: PLC0414 - explicit re-export
from prose_checks import _POLITE_END as _POLITE_END  # noqa: PLC0414 - explicit re-export
from prose_checks import _RAW_OPERATOR as _RAW_OPERATOR  # noqa: PLC0414 - explicit re-export
from prose_checks import _RELATION as _RELATION  # noqa: PLC0414 - explicit re-export
from prose_checks import _RELATION_NAMES as _RELATION_NAMES  # noqa: PLC0414 - explicit re-export
from prose_checks import _RUN as _RUN  # noqa: PLC0414 - explicit re-export
from prose_checks import _SHOWN_COMMANDS as _SHOWN_COMMANDS  # noqa: PLC0414 - explicit re-export
from prose_checks import _SHOWN_RAW as _SHOWN_RAW  # noqa: PLC0414 - explicit re-export
from prose_checks import _STATIVE as _STATIVE  # noqa: PLC0414 - explicit re-export
from prose_checks import _SUPERSCRIPT_TOKEN as _SUPERSCRIPT_TOKEN  # noqa: PLC0414 - explicit re-export
from prose_checks import _SYMBOLS as _SYMBOLS  # noqa: PLC0414 - explicit re-export
from prose_checks import _TEX_FUNCTIONS as _TEX_FUNCTIONS  # noqa: PLC0414 - explicit re-export
from prose_checks import _TEX_GREEK as _TEX_GREEK  # noqa: PLC0414 - explicit re-export
from prose_checks import _UNIT_RUN as _UNIT_RUN  # noqa: PLC0414 - explicit re-export
from prose_checks import _UPRIGHT as _UPRIGHT  # noqa: PLC0414 - explicit re-export
from prose_checks import _VARIABLE as _VARIABLE  # noqa: PLC0414 - explicit re-export
from prose_checks import _WORDS as _WORDS  # noqa: PLC0414 - explicit re-export
from prose_checks import BARE_OPERATOR as BARE_OPERATOR  # noqa: PLC0414 - explicit re-export
from prose_checks import DISPLAY_ONLY as DISPLAY_ONLY  # noqa: PLC0414 - explicit re-export
from prose_checks import FRAGMENT as FRAGMENT  # noqa: PLC0414 - explicit re-export
from prose_checks import MATH_SEGMENT as MATH_SEGMENT  # noqa: PLC0414 - explicit re-export
from prose_checks import NARRATION_MATH as NARRATION_MATH  # noqa: PLC0414 - explicit re-export
from prose_checks import REGISTER_ENDINGS as REGISTER_ENDINGS  # noqa: PLC0414 - explicit re-export
from prose_checks import SUPERSCRIPTS as SUPERSCRIPTS  # noqa: PLC0414 - explicit re-export
from prose_checks import TIMED_OUT, formula_problems, formula_results
from prose_checks import UNITS as UNITS  # noqa: PLC0414 - explicit re-export
from prose_checks import _as_latex as _as_latex  # noqa: PLC0414 - explicit re-export
from prose_checks import _in_grammar as _in_grammar  # noqa: PLC0414 - explicit re-export
from prose_checks import _jong as _jong  # noqa: PLC0414 - explicit re-export
from prose_checks import _plain as _plain  # noqa: PLC0414 - explicit re-export
from prose_checks import _prose_symbols as _prose_symbols  # noqa: PLC0414 - explicit re-export
from prose_checks import _readable as _readable  # noqa: PLC0414 - explicit re-export
from prose_checks import _rounded_values as _rounded_values  # noqa: PLC0414 - explicit re-export
from prose_checks import _run_pieces as _run_pieces  # noqa: PLC0414 - explicit re-export
from prose_checks import _sides as _sides  # noqa: PLC0414 - explicit re-export
from prose_checks import _trimmed as _trimmed  # noqa: PLC0414 - explicit re-export
from prose_checks import checkable as checkable  # noqa: PLC0414 - explicit re-export
from prose_checks import normalize_prose as normalize_prose  # noqa: PLC0414 - explicit re-export
from prose_checks import notation_jobs as notation_jobs  # noqa: PLC0414 - explicit re-export
from prose_checks import plain_register as plain_register  # noqa: PLC0414 - explicit re-export
from prose_checks import register_problems as register_problems  # noqa: PLC0414 - explicit re-export
from prose_checks import shown_as_written as shown_as_written  # noqa: PLC0414 - explicit re-export
from prose_checks import text_problems as text_problems  # noqa: PLC0414 - explicit re-export
from prose_checks import wrap_bare_formulas as wrap_bare_formulas  # noqa: PLC0414 - explicit re-export
from stage_records import PipelineStop

# The prose and notation checks live in prose_checks; every name that used to be defined here is still importable
# from this module (the server and the tests import them from here).
# The independent answer is a plain string, not a JSON-encoded one like explore's final_answer (contracts.JSON_VALUE)
CROSSCHECK_SCHEMA = object_schema({"final_answer": {"type": "string", "description": "The answer as plain text in "
                                                    "the grammar, without quotes around it: ② 800"},
                                   "shortcut": {"type": "string", "description": "Empty, unless your route is much "
                                                "shorter than the textbook's standard one (a graph's symmetry ends it): "
                                                "then its idea in one short Korean sentence"}})
SHORTCUT_LIMIT = 200  # characters of the independent solver's shortcut passed on to explore
MIN_STEPS_FOR_SHORTCUT = 4  # a solution already this short is not asked for a shorter route


# What the catalog grading (pipeline._check_paths) and the open grading (_open_explore below) of an explore output
# have in common: reading its paths, and what is left eligible once the method check has spoken. They differ in
# everything between: the move vocabulary the output is normalised with, the verifier (registered methods and the
# domain's allowed moves, or CAS step checks against an independent answer with a level per path), when a failing
# path counts as failing for the audience alone, the open grading's second independent answer, and the rejection's
# message.


def read_paths(output: dict) -> list[GeneratedPath]:
    if not isinstance(output.get("paths"), list) or not 1 <= len(output["paths"]) <= 3:
        raise ContractError("Expected one to three solution paths")
    paths = [GeneratedPath.from_dict(p) for p in output["paths"]]
    if len({p.id for p in paths}) != len(paths):
        raise ContractError("Duplicate path IDs")
    return paths


def still_eligible(eligible: list[GeneratedPath], reports: list, grade_only: set[str], failed: list,
                   message: str) -> list[GeneratedPath]:
    """The eligible paths without those the method check (`failed`) puts above the audience; its reports join
    `reports` and its paths join `grade_only`, both in place. No path left is a rejection with `message`, marked
    above_audience when some path failed for the audience alone."""
    reports.extend(failed)
    grade_only |= {p.id for p in eligible if any(c.target.startswith(f"{p.id}/") for c in failed)}
    eligible = [p for p in eligible if p.id not in grade_only]
    if not eligible:
        raise grade_rejection(message, reports, bool(grade_only))
    return eligible


class _CrosscheckStopped(Exception):
    """The background independent solve ended the generation; carried through explore's grading unchanged."""

    def __init__(self, error: BaseException):
        super().__init__(str(error))
        self.error = error


class OpenStages:
    def _open_explore(self, request, run_id, runtime, explore_context, facts, problem_text, audience=None):
        """Returns paths, eligible paths, reports and a verification level per eligible path."""
        audience = audience or explore_context.get("audience_id") or getattr(facts, "audience", "h1s1")
        crosscheck_context = {"problem_text": problem_text, "facts": asdict(facts), "open_contract": OPEN_CONTRACT}
        if explore_context.get("graph_choice_task"):
            crosscheck_context["graph_choice_task"] = explore_context["graph_choice_task"]
        figure_image = None
        direction = getattr(request, "direction", None)
        if isinstance(direction, dict):
            fig_path = direction.get("figure_image")
            if isinstance(fig_path, str) and os.path.isfile(fig_path):
                figure_image = fig_path
                crosscheck_context["figure"] = "The attached image shows the figure of this problem; read conditions from it directly."

        def read_crosscheck(output):
            # A shorter route the independent solver took, offered to explore as a second path (2022 수능 dogfood)
            runtime["shortcut"] = str(output.get("shortcut") or "").strip()[:SHORTCUT_LIMIT]
            return output["final_answer"].strip().strip('"').strip() or None  # Opus quoted it

        def crosscheck(slots=runtime, **kwargs):
            return self._quality_call(request, run_id, "crosscheck", crosscheck_context, CROSSCHECK_SCHEMA, slots,
                                      read_crosscheck, image=figure_image, **kwargs)

        # The independent answer is never sent to explore, so both are asked at once; grading waits for it. The
        # background call has its own per-call slots (spec, response, reservation) and shares the result and counters.
        fork = {**runtime}
        calls_before = runtime["calls"]
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="crosscheck")
        pending = pool.submit(crosscheck, fork)
        pool.shutdown(wait=False)
        merged = []

        def merge_fork():
            """The background call's counters join the run once, whether grading waited for it or explore stopped first."""
            if not merged:
                merged.append(True)
                runtime["calls"] += fork["calls"] - calls_before
                runtime["repair_used"] = runtime["repair_used"] or fork["repair_used"]

        def independent_answer():
            if "independent_answer" not in runtime:
                try:
                    answer = pending.result()
                except BaseException as error:  # stopped the whole generation before; still does, as itself
                    raise _CrosscheckStopped(error) from error
                finally:
                    merge_fork()
                runtime["independent_answer"] = answer  # for rejected-explore diagnosis files and grading only
            return runtime["independent_answer"]

        levels: dict[str, str] = {}
        unshown: dict[str, list[str]] = {}
        unnumbered: list[str] = []

        def grade(paths):
            independent_answer()
            reports, eligible, grade_only = [], [], set()
            levels.clear()
            unshown.clear()
            for path in paths:
                checks, level = verify_open_path(facts, path, runtime["independent_answer"],
                                                 unshown.setdefault(path.id, []))
                # Paths number their steps alike (s1, s2, ...): a step's report names its path, or a path not shown
                # lends its false s3 to the shown path's notes (2026-12-13, 수능 8번: "이 단계의 식이 성립하지 않아요")
                steps = {step.id for step in path.steps}
                checks = [replace(c, target=f"{path.id}/{c.target}") if c.target in steps else c for c in checks]
                aud_checks = [replace(c, target=f"{path.id}/{c.target}") if c.target in steps else c
                              for c in audience_reports(path, audience)]
                checks.extend(aud_checks)
                reports.extend(checks)
                has_aud_fail = any(c.status == "fail" for c in aud_checks)
                if level != "contradiction" and not has_aud_fail:
                    levels[path.id] = level
                    eligible.append(path)
                elif level != "contradiction":
                    grade_only.add(path.id)
            return reports, eligible, grade_only

        def check(output):
            """A verified path that finds a value and never writes it (the step shows only an identity confirming
            it) is asked once to write it: the explanation can only show what a step's math holds. That repair
            must not cost a solution that was already verified, so it is asked only on the first try, and when the
            repair comes back rejected for any reason the first, verified output stands."""
            try:
                checked = graded(output)
            except ContractError:
                held = runtime.pop("unshown_fallback", None)
                if held is None:
                    raise
                # The stage's output is the one its result was graded from, so the record and the paths agree
                output.clear()
                output.update(held["output"])
                levels.clear()
                levels.update(held["levels"])
                return held["checked"]
            first_try = str(getattr(runtime.get("spec"), "request_key", "")).endswith(":initial")
            missing = [line for path in checked[1] for line in unshown.get(path.id, [])]
            # A multiple-choice answer that names no choice and matches none of the printed values: asked once too
            eligible_ids = {path.id for path in checked[1]}
            missing += [line for line in unnumbered if line.split(":", 1)[0] in eligible_ids]
            # A given relation no step cites: the problem may have been read wrongly (a condition run into the
            # question), with the independent solution agreeing on the same reading. Asked once, as above.
            unused = [f"Condition {fact.id} ({fact.evidence}) is never used: read the conditions and the question "
                      f"apart again and solve with every condition, citing it in the step that uses it"
                      for path in checked[1] for fact in unused_conditions(facts, path)]
            # A quantity a step brings in without the formula that makes it (a candidate only confirmed, a
            # substitution said in words): the explanation would skip the work. Asked once, as above.
            underived = [line for path in checked[1] for line in underived_quantities(facts, path, problem_text)]
            # The independent solver found a much shorter route that no path takes: asked once for it as a second
            # path, shown beside the standard one (problem_profile.alternative_for)
            shortcut = runtime.get("shortcut")
            routes = {frozenset(path.moves) for path in checked[1]}
            shorter = []
            if shortcut and len(routes) == 1 and min(len(path.steps) for path in checked[1]) >= MIN_STEPS_FOR_SHORTCUT:
                shorter.append(f"An independent solver used a shorter route: {shortcut} If it holds and the class "
                                 "knows it, add it as a second path; keep the existing paths exactly as they are")
            if (missing or unused or underived or shorter) and first_try:
                runtime["unshown_fallback"] = {"output": deepcopy(output), "checked": checked, "levels": dict(levels)}
                reasons = (["a value the solution finds, or the choice it answers, is never written"] if missing else []) + \
                    (["the solution never uses a condition the problem gives"] if unused else []) + \
                    (["a step brings in a quantity without the formula that makes it"] if underived else []) + \
                    (["a shorter route is not offered"] if shorter else [])
                reason = "; ".join(reasons).capitalize() + ("; change nothing else" if missing and len(reasons) == 1 else "")
                raise _rejected(reason, [*missing, *unused, *underived, *shorter])
            runtime.pop("unshown_fallback", None)
            return checked

        def graded(output):
            normalize_moves(output, open_move_vocabulary())
            unnumbered[:] = number_choices(output, problem_text)
            paths = read_paths(output)
            reports, eligible, grade_only = grade(paths)
            fails = [r for r in reports if r.status == "fail"]
            if (not eligible and not grade_only and fails and all(r.kind == "independent_answer" for r in fails)
                    and not runtime.get("crosscheck_tiebreak")):
                # Every path holds step by step and only disagrees with the one-shot independent answer, which was
                # the wrong side in all 3 E0 rejections (2026-10-22): ask once more on the repair route before
                # re-solving. The nested call reuses the runtime slots the enclosing explore call records from.

                runtime["crosscheck_tiebreak"] = True
                saved = {key: runtime.get(key) for key in ("spec", "response", "reservation")}
                try:
                    runtime["independent_answer"] = crosscheck(attempts=1, repair_from=2)
                except PipelineStop as stop:
                    if stop.state != "failed":
                        raise
                finally:
                    runtime.update(saved)
                reports, eligible, grade_only = grade(paths)
            failed = self._method_reports(request, run_id, runtime, problem_text, eligible, audience)
            eligible = still_eligible(eligible, reports, grade_only, failed,
                                      "All generated paths contain a contradiction or use methods above the audience")
            return paths, eligible, reports

        # The catalog goes only to explore: the step's move is what teacher preferences key on (ADR-012)
        context = {**explore_context, "open_contract": OPEN_CONTRACT, "method_catalog": explore_method_catalog()}
        try:
            # Explore works from the text and facts, crosscheck from the picture, so a misread figure shows as an
            # answer mismatch. Choices that are figures cannot be put in text at all, so only then explore looks too.
            explore_image = figure_image if figure_image and FIGURE_CHOICES in problem_text else None
            if explore_image:
                context["figure"] = crosscheck_context["figure"]
            paths, eligible, reports = self._quality_call(request, run_id, "explore", context, EXPLORE_SCHEMA,
                                                          runtime, check, image=explore_image)
        except _CrosscheckStopped as stopped:
            raise stopped.error from None
        finally:
            if not pending.done():  # explore stopped first: the independent call's cost is still recorded
                pending.exception()
            merge_fork()
        return paths, eligible, reports, levels

    @staticmethod
    def _narration(output, selected, source_text=""):
        items = output.get("steps")
        order = step_order_problems(items, selected)
        if order:
            raise _rejected("Narration step omission, duplication or reordering", order)
        problems, jobs, owners = [], [], []
        for index, row in enumerate(items):
            text = row.get("explanation")
            if not isinstance(text, str) or not text.strip():
                raise ContractError("Empty explanation")
            step_id = row["source_step_id"]
            seen = " ".join(f"{s.claim} {s.math}" for s in selected.steps[:index + 1])
            p, j, o = text_problems(step_id, text, seen, source_text)
            problems.extend(p)
            jobs.extend(j)
            owners.extend(o)
        results = formula_results(jobs, bounded)
        if results is None:
            # A timed-out check is not a pass: unverified formulas must not be released.
            raise _rejected("Narration formulas could not be checked", [TIMED_OUT])
        problems.extend(formula_problems(owners, results))
        if problems:
            raise _rejected("Narration formulas or numbers are invalid", problems)
        return items
