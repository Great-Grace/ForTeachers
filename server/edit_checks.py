"""CAS-based rechecks for teacher edits on solution steps and final answers."""
from __future__ import annotations

from typing import TYPE_CHECKING

from server.doc_blocks import solution_document
from server.latex_input import latex_to_open
from server.models import Check

if TYPE_CHECKING:
    from server.models import Solution

import open_checks  # an engine module: server/__init__.py puts the engine folder on the path


def _check_outcome(res: object) -> str | None:
    if isinstance(res, (list, tuple)) and res:
        return None if res[0] == "unchecked" else str(res[0])
    return str(res) if isinstance(res, str) else None


def _bool_outcome(res: object) -> bool | None:
    if isinstance(res, (list, tuple)) and res and res[0] == "unchecked":
        return None
    return res if isinstance(res, bool) else None


def recheck(candidate: Solution, original: Solution, timeout: float = 10.0) -> list[Check]:
    ref = original.reference
    candidate_doc = candidate.document if candidate.document else solution_document(candidate)
    orig_doc = original.document if original.document else solution_document(original)
    orig_blocks = {b.id: b for b in orig_doc}

    candidate_steps = [b for b in candidate_doc if b.kind == "step"]

    jobs: list[list[object]] = []
    step_tasks: list[dict[str, object]] = []

    for n, step in enumerate(candidate_steps, 1):
        if not step.latex:
            continue
        orig_step = orig_blocks.get(step.id)
        # Earlier saved edits stay rechecked: checks are replaced on every mathematical edit.
        if not step.edited and orig_step is not None and orig_step.latex == step.latex:
            continue

        conv = latex_to_open(step.latex)
        if conv is None:
            step_tasks.append({
                "n": n, "conv": None, "has_ref_step": False,
                "check_job_idx": None, "same_set_job_idx": None,
            })
        else:
            has_ref_step = (ref is not None) and (step.id in ref.steps)
            check_job_idx = len(jobs)
            jobs.append(["check", [conv, "closed"]])
            same_set_job_idx = unknowns_job_idx = None
            if has_ref_step:
                same_set_job_idx = len(jobs)
                jobs.append(["same_set", [ref.steps[step.id], conv]])
                unknowns_job_idx = len(jobs)
                jobs.append(["unknowns", [conv]])
            step_tasks.append({
                "n": n, "conv": conv, "has_ref_step": has_ref_step,
                "check_job_idx": check_job_idx, "same_set_job_idx": same_set_job_idx,
                "unknowns_job_idx": unknowns_job_idx,
            })

    ans_task: dict[str, object] | None = None
    if candidate.finalAnswer != original.finalAnswer or any(b.kind == "answer" and b.edited for b in candidate_doc):
        conv_ans = latex_to_open(candidate.finalAnswer)
        if conv_ans is None or ref is None or ref.answer is None:
            ans_task = {"conv": None, "job_idx": None}
        else:
            ans_job_idx = len(jobs)
            jobs.append(["same_answer", [conv_ans, ref.answer]])
            ans_task = {"conv": conv_ans, "job_idx": ans_job_idx}

    job_results = open_checks.bounded(jobs, timeout) if jobs else []
    timed_out = bool(jobs and job_results is None)

    raw_results: list[tuple[str, str]] = []

    for task in step_tasks:
        n = task["n"]
        if task["conv"] is None:
            raw_results.append(("warning", f"{n}단계 수식을 해석하지 못해 자동으로 검산하지 못했어요. 직접 확인해 주세요."))
        elif timed_out:
            raw_results.append(("warning", "검산 시간이 초과되어 자동으로 확인하지 못했어요. 직접 확인해 주세요."))
        else:
            check_res = job_results[task["check_job_idx"]]
            outcome = _check_outcome(check_res)
            if outcome == "fail":
                raw_results.append(("fail", f"{n}단계 식이 성립하지 않아요."))
            elif task["has_ref_step"]:
                ss_res = _bool_outcome(job_results[task["same_set_job_idx"]])
                if ss_res is True:
                    raw_results.append(("pass", f"{n}단계 수정 식은 원래 식과 해가 같아요."))
                elif ss_res is False:
                    raw_results.append(("fail", f"{n}단계 수정 식의 해가 원래 풀이와 달라요."))
                elif outcome == "pass" and job_results[task["unknowns_job_idx"]] == 0:
                    # A numeric identity has no solution set to compare; holding is the whole check.
                    raw_results.append(("pass", f"{n}단계 식의 계산이 맞아요."))
                else:
                    raw_results.append(("warning", f"{n}단계 수정 식을 원래 식과 비교하지 못했어요. 직접 확인해 주세요."))
            else:
                if outcome == "pass":
                    raw_results.append(("pass", f"{n}단계 식의 계산이 맞아요."))
                else:
                    raw_results.append(("warning", f"{n}단계는 새로 추가한 식이라 성립 여부만 확인했어요."))

    if ans_task is not None:
        if ans_task["job_idx"] is None:
            raw_results.append(("warning", "수정한 정답을 자동으로 검산하지 못했어요. 직접 확인해 주세요."))
        elif timed_out:
            raw_results.append(("warning", "검산 시간이 초과되어 자동으로 확인하지 못했어요. 직접 확인해 주세요."))
        else:
            ans_res = _bool_outcome(job_results[ans_task["job_idx"]])
            if ans_res is True:
                raw_results.append(("pass", "수정한 정답이 검증된 정답과 같아요."))
            elif ans_res is False:
                raw_results.append(("fail", "수정한 정답이 검증된 정답과 달라요."))
            else:
                raw_results.append(("warning", "수정한 정답을 자동으로 검산하지 못했어요. 직접 확인해 주세요."))

    raw_results.append(("warning", "설명 흐름과 학생 눈높이가 적절한지 직접 확인해 주세요."))

    seen: set[tuple[str, str]] = set()
    checks: list[Check] = []
    for status, message in raw_results:
        key = (status, message)
        if key not in seen:
            seen.add(key)
            checks.append(Check(status=status, message=message))
    return checks
