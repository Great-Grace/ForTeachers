"""Why a problem was left without a draft, in words the teacher can act on.

The engine reports a failure as a code and an English reason; this module turns each into an `APIError` with a
teacher-facing 해요체 message, groups the codes into a few kinds (causes) the screen shows as badges, and writes the
job's summary by kind ("12문항은 문항 글을 제대로 읽지 못했어요."). No engine or provider text ever passes through.
The verifier's evidence strings become the teacher's check messages here too (`check_message`), by the same rule.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from server.models import APIError, MissedProblem, Problem
from server.models import MissedCause as Cause


@dataclass(frozen=True, slots=True)
class CauseCopy:
    summary: str  # a predicate: "<문항들>은 {summary}."
    next: str  # what to do, one sentence


CAUSES: dict[Cause, CauseCopy] = {
    "figure": CauseCopy("그림 조건이 없어 해설을 만들 수 없었어요",
                        "문항 확인에서 그림 조건을 적고 확인하거나 '그림 없이 풀 수 있어요'를 골라 주세요."),
    "changed": CauseCopy("만드는 동안 문항이 바뀌어 새 해설을 넣지 않았어요", "바뀐 문항으로 다시 만들어 주세요."),
    "unverified": CauseCopy("검산을 통과한 풀이를 만들지 못했어요", "조건이 원문과 같은지 확인한 뒤 다시 만들어 보세요."),
    "source": CauseCopy("문항 글을 제대로 읽지 못했어요", "수식과 조건이 원본과 같은지 비교해 고친 뒤 다시 만들어 주세요."),
    "transient": CauseCopy("모델의 응답이 늦거나 끊겨 끝내지 못했어요", "잠시 뒤 다시 만들어 주세요."),
    "limit": CauseCopy("모델이 한 번에 처리할 수 있는 길이를 넘었어요",
                       "다른 문항 조각이나 안내 문구가 섞였는지 확인하고 줄인 뒤 다시 만들어 주세요."),
    "audience": CauseCopy("선택한 해설 대상이 아직 배우지 않은 방법이 필요했어요", "해설 대상을 바꾼 뒤 다시 만들어 주세요."),
    "narration": CauseCopy("해설 문장을 만들지 못했어요", "풀이 단계는 검증되었으니 직접 쓰기로 설명을 작성해 주세요."),
    "style": CauseCopy("내 해설 스타일의 풀이 방법 설정에 맞는 풀이를 찾지 못했어요",
                       "내 해설 스타일에서 풀이 방법 선호를 확인한 뒤 다시 만들어 주세요."),
    "unknown": CauseCopy("해설을 만드는 중 문제가 생겼어요", "다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요."),
}


def cause_message(cause: Cause) -> str:
    copy = CAUSES[cause]
    return f"{copy.summary}. {copy.next}"


@dataclass(frozen=True, slots=True)
class Failure:
    status: int
    cause: Cause
    message: str


# Every APIError code a generator may raise for one problem, with its kind and teacher-facing message. The generic
# message of a kind is used unless the code says something more specific.
FAILURES: dict[str, Failure] = {
    "source_mixed": Failure(422, "source", "문항 글에 다른 문항이나 안내 문구가 섞여 있는 것 같아요. "
                                           "이 문항의 글만 남기고 다시 만들어 주세요."),
    "source_unread": Failure(422, "source", cause_message("source")),
    "source_not_problem": Failure(422, "source", "문항 글이 수학 문제로 읽히지 않았어요. "
                                                 "원본과 비교해 문항 글을 고치거나, 문항이 아니면 삭제해 주세요."),
    "provider_failure": Failure(502, "transient", cause_message("transient")),
    "generation_timeout": Failure(504, "transient", "모델의 응답이 제한 시간 안에 오지 않았어요. 잠시 뒤 다시 만들어 주세요."),
    "generation_busy": Failure(409, "transient", "이 문항의 앞선 요청이 아직 끝나지 않았어요. 잠시 뒤 다시 만들어 주세요."),
    "input_limit": Failure(413, "limit", "문항 글이 모델이 한 번에 읽을 수 있는 길이를 넘었어요. "
                                         "다른 문항 조각이나 안내 문구가 섞였는지 확인하고 줄인 뒤 다시 만들어 주세요."),
    "output_limit": Failure(502, "limit", "풀이가 모델이 한 번에 쓸 수 있는 길이를 넘었어요. "
                                          "다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요."),
    "no_verified_path": Failure(422, "unverified", cause_message("unverified")),
    "unverified_solution": Failure(422, "unverified", "자동으로 검증할 수 있는 풀이를 만들지 못해 해설을 내지 않았어요. "
                                                      "조건이 원문과 같은지 확인한 뒤 다시 만들거나 직접 쓰기로 작성해 주세요."),
    "above_audience": Failure(422, "audience", cause_message("audience")),
    "narration_failed": Failure(422, "narration", "해설 문장을 만들지 못해 학생용 해설을 내지 않았어요. "
                                                  "풀이 단계는 검증되었으니 직접 쓰기로 설명을 작성해 주세요."),
    "style_conflict": Failure(422, "style", cause_message("style")),
    "generation_failed": Failure(502, "unknown", cause_message("unknown")),
    # The teacher's own agent does the model work (ADR-015). With none connected, or with its subscription at its
    # limit, every later problem would end the same way, so these end the whole job (jobs.FATAL).
    "agent_missing": Failure(503, "unknown", "연결된 에이전트가 없어 만들지 못했어요. 화면 위쪽의 연결 안내대로 "
                                             "에이전트를 켠 뒤 다시 눌러 주세요."),
    "agent_quota": Failure(429, "unknown", "AI 구독의 사용 한도에 닿아 멈췄어요. 한도가 풀린 뒤 남은 문항을 다시 "
                                           "만들어 주세요."),
    # The service's monthly budget ends the whole job (jobs.FATAL), so it is never a problem's own reason.
    "budget_blocked": Failure(429, "unknown", "이번 달 생성 예산을 모두 사용했어요."),
}

# Failures a job must not pay for twice even though their kind is retried (jobs.RETRIED): the request that was too
# long is the same request on the next try, so it would fail again for the same money. A too-long answer may come
# out shorter, and a dropped answer may arrive, so those two stay retried.
NOT_RETRIED: frozenset[str] = frozenset({"input_limit"})


def failure_error(code: str, message: str | None = None) -> APIError:
    failure = FAILURES[code]
    return APIError(failure.status, code, message or failure.message)


def cause_of(code: str) -> Cause:
    """The kind of a per-problem failure code; a code this module does not know is an unexplained failure."""
    failure = FAILURES.get(code)
    return failure.cause if failure is not None else "unknown"


# The ingestion worker's own failures (ingestion.IngestionError codes) are the server's trouble, not the text's.
INGESTION_FAULTS = {"processing_timeout": "generation_timeout", "processing_failed": "generation_failed",
                    "dependency_missing": "generation_failed"}
# Provider error codes (providers.ProviderError, ProviderResult.error_code) that a later try may not hit.
TRANSIENT = ("network", "quota", "timeout", "incomplete", "unavailable")
UNREAD = re.compile(r"Unresolved source conditions \((\d+)\)")


def agent_stop(error_code: str | None, provenance: object = "agent") -> str | None:
    """The job-ending failure a call's error code stands for, when the call was an agent's."""
    if provenance != "agent":
        return None
    return {"agent_missing": "agent_missing", "quota": "agent_quota"}.get(error_code or "")


def _provider_code(reason: str, result) -> str:
    """A provider_failure by what stopped it: every path failing its checks, a length limit, a late or dropped
    answer. A stage that stopped without an answer reports only "Provider did not complete"; its call says why."""
    if reason.startswith("All generated paths"):  # every path failed a check, none only for the grade
        return "no_verified_path"
    if reason == "Provider did not complete":
        calls = (getattr(result, "provenance", None) or {}).get("provider_results") or []
        reason = (calls[-1].get("error_code") if calls else None) or "incomplete"
        if calls and (stop := agent_stop(reason, calls[-1].get("provenance"))):
            return stop
    if reason.startswith("input_limit"):
        return "input_limit"
    if reason.startswith("output_limit"):
        return "output_limit"
    return "provider_failure" if reason in TRANSIENT else "generation_failed"


def engine_failure(result) -> APIError:
    """The APIError for an engine result that holds no releasable path, from its failure code and reason. A stop
    without its own code is stored as source_ambiguous (needs_clarification) or provider_failure, so the reasons
    that name their case are read first."""
    code, reason = getattr(result, "failure_code", None), str(getattr(result, "reason", None) or "")
    if reason.startswith("No path satisfies"):
        return failure_error("style_conflict")
    if reason.startswith(("Prior execution", "Concurrent execution")):
        return failure_error("generation_busy")
    match code:
        case "source_ambiguous":
            if reason.startswith("Multiple problems"):
                return failure_error("source_mixed")
            if reason.startswith("Not a mathematics problem"):
                return failure_error("source_not_problem")
            unread = UNREAD.fullmatch(reason)
            return failure_error("source_unread", f"문항 글에서 읽을 수 없는 조건이 {unread.group(1)}개 있어요. "
                                                  f"{CAUSES['source'].next}" if unread else None)
        case "source_invalid" | "source_semantic_mismatch":
            return failure_error(INGESTION_FAULTS.get(reason, "source_unread"))
        case "provider_failure":
            return failure_error(_provider_code(reason, result))
        case "timeout":
            return failure_error("generation_timeout")
        case "budget_blocked":
            if reason == "Input exceeds stage token cap":
                return failure_error("input_limit")
            # Only the service's monthly cap (ledger.BudgetExceeded) ends the job; the run's own call limit and the
            # ledger's bookkeeping errors are this problem's failure.
            return failure_error("budget_blocked" if reason == "budget_exceeded" else "generation_failed")
        case "unsupported_verification":
            return failure_error("no_verified_path")
        case "contradictory_constraints" | "unknown_forbidden_method" | "unsupported_method":
            return failure_error("style_conflict")
        case "narration_invalid":
            return failure_error("narration_failed")
    # revision_conflict here is the run store's (an idempotency key reused), not the worksheet's: never FATAL.
    return failure_error("generation_failed")


KOREAN = re.compile(r"[가-힣]")
ENGLISH_WORD = re.compile(r"[A-Za-z]{3,}")
_INLINE_MATH = re.compile(r"\$[^$]*\$")


def prose(text: str | None) -> str:
    """The text outside $...$ math: the part that is read as words."""
    return _INLINE_MATH.sub("", text or "")


def has_english(text: str) -> bool:
    """Whether teacher-facing text carries an English word outside $...$ math (an engine or provider string)."""
    return bool(ENGLISH_WORD.search(prose(text)))


CHECK_MESSAGES = {
    "Formula holds (CAS)": "이 단계의 식이 성립하는지 계산해서 확인했어요.",
    "Same solutions as the previous step (CAS)": "앞 단계와 해가 같은 식으로 바뀌었는지 계산해서 확인했어요.",
    "Same solutions as the previous step (CAS); the check was labelled identity":
        "앞 단계와 해가 같은 식으로 바뀌었는지 계산해서 확인했어요.",
    "Final answer matches an independent solution": "따로 푼 풀이의 답과 최종 답이 같아요.",
    "Answer keeps the problem's expressions defined": "답을 문제의 식에 넣어 분모가 0이 되거나 로그·근호 안이 음수가 되지 않음을 확인했어요.",
    ("Answer makes the problem's expression undefined (zero denominator, or log or root of a negative); "
     "it is an extraneous root"): "답을 문제의 식에 넣으면 분모가 0이 되거나 로그·근호 안이 음수가 돼요. 무연근이에요.",
    "Verbal reasoning is not auto-checked": "말로 설명한 추론 단계는 자동으로 확인하지 않아요. 직접 읽어 확인해 주세요.",
    "Step has no check": "자동으로 확인할 수 없는 단계예요. 직접 읽어 확인해 주세요.",
    "No earlier relation to compare with": "비교할 앞 단계 식이 없어 자동으로 확인하지 않았어요.",
    "Check timed out": "계산 확인이 시간 안에 끝나지 않았어요. 직접 확인해 주세요.",
    "All methods are registered and applicable": "이 문제에 사용할 수 있는 풀이 방법인지 확인했어요.",
    "Checked against authoritative extracted facts": "원문의 조건에 맞는 풀이 단계인지 확인했어요.",
    "Complete final answer independently recomputed": "원문의 조건으로 정답을 다시 계산해 일치하는지 확인했어요.",
    "Step has no independently supported check": "자동으로 확인할 수 없는 단계예요. 직접 읽어 확인해 주세요.",
}
STATUS_FALLBACK = {"pass": "자동 확인을 통과했어요.", "warning": "자동으로 확인하지 못한 부분이 있어요. 직접 확인해 주세요.",
                   "fail": "자동 확인에서 문제를 찾았어요. 해당 풀이를 고쳐 주세요."}
# Evidence that carries its own detail after a fixed opening (open_verification._status, catalog_checks).
CHECK_PREFIXES = {
    "Formula could not be decided": "이 단계의 식이 성립하는지 계산으로 판단하지 못했어요. 직접 확인해 주세요.",
    "Formula is false": "이 단계의 식이 성립하지 않아요. 식을 고쳐 주세요.",
    "Formula is outside the grammar": "이 단계의 식을 계산할 수 있는 형태로 읽지 못했어요. 직접 확인해 주세요.",
    "Solutions differ from the previous step": "앞 단계와 해가 달라졌어요. 이 단계의 식을 고쳐 주세요.",
    "Solution sets could not be compared": "앞 단계와 해가 같은지 계산으로 비교하지 못했어요. 직접 확인해 주세요.",
    "Final answer disagrees with an independent solution": "따로 푼 풀이의 답과 최종 답이 달라요. 계산을 다시 확인해 주세요.",
    "Final answer could not be compared": "따로 푼 풀이의 답과 비교하지 못했어요. 직접 확인해 주세요.",
    "A value assignment is not auto-checked": "값을 정하는 단계라 자동으로 확인하지 않았어요. 직접 확인해 주세요.",
    "The value the step states satisfies": "이 단계가 구한 값이 그 단계의 식을 만족하는지 계산해서 확인했어요.",
    "The value the step states does not satisfy": "이 단계가 구한 값이 그 단계의 식을 만족하지 않아요. 값을 고쳐 주세요.",
    "Claim contains an unchecked mathematical assertion": "단계 설명에 계산으로 확인하지 못한 주장이 있어요. 직접 확인해 주세요.",
}
# An English cause appended to a Korean sentence, as checks were stored before 2026-11-08: "(원인: Formula ...)".
ENGLISH_CAUSE = re.compile(r"\s*\(원인: [^가-힣]*\)\s*$")


def check_message(status: str, evidence: str) -> str:
    """Teacher-facing Korean text for a verifier evidence string. Evidence is English: a known one is translated,
    any other falls back to its status's sentence; no engine words reach the teacher."""
    if evidence in CHECK_MESSAGES:
        return CHECK_MESSAGES[evidence]
    if evidence.startswith("Unknown name"):
        token = evidence.split("'")[1] if "'" in evidence else ""
        shown = f"기호 {token!r}" if token and not has_english(token) else "기호"
        return f"풀이 식에 문법에 없는 {shown}가 있어요. + - * / ^, 괄호, 나열한 함수만 쓸 수 있어요."
    for opening, message in CHECK_PREFIXES.items():
        if evidence.startswith(opening):
            return message
    korean = ENGLISH_CAUSE.sub("", evidence)
    return korean if KOREAN.search(korean) and not has_english(korean) else STATUS_FALLBACK[status]


def missed_problem(problem_id: str, cause: Cause, error: APIError | None = None) -> MissedProblem:
    """The record of one problem a job left without a draft. A generator's message is kept only when it reads as
    Korean prose; anything else (a test double, a provider string) falls back to the kind's own sentence."""
    reason: Literal["figure", "unverified", "changed", "failed"] = (
        cause if cause in ("figure", "unverified", "changed") else "failed")  # type: ignore[assignment]
    message = error.message if error is not None else ""
    if not message or not KOREAN.search(message) or has_english(message):
        message = cause_message(cause)
    return MissedProblem(problemId=problem_id, reason=reason, cause=cause, message=message)


def problem_label(problem: Problem) -> str:
    """How a problem is named in messages: "24번", or "미적분 24번" when the source names its elective section
    (the screen's problemLabel in src/saas.ts follows the same rule)."""
    subject = (problem.subject or "").strip()
    return f"{subject} {problem.number}번" if subject else f"{problem.number}번"


MAX_LISTED = 4  # more problems of one kind are counted, not listed; the job's list names each one


def failure_message(missed: list[tuple[str, MissedProblem]]) -> str:
    """The job's summary of the problems it left without a draft, by kind: each kind names its problems (or counts
    them when there are many). One kind also says what to do next; several point to the problems, where each
    one's reason carries its next step."""
    if not missed:
        return ""
    groups: dict[Cause, list[str]] = {}
    for label, item in missed:
        groups.setdefault(item.cause, []).append(label)
    parts = [f"{len(missed)}문항은 만들지 못했어요."]
    for cause, labels in groups.items():
        subject = ", ".join(labels) if len(labels) <= MAX_LISTED else f"{len(labels)}문항"
        parts.append(f"{subject}은 {CAUSES[cause].summary}.")
    parts.append(CAUSES[next(iter(groups))].next if len(groups) == 1 else "문항을 열면 무엇을 하면 되는지 보여요.")
    return " ".join(parts)
