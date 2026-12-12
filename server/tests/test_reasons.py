"""Every way a problem can be left without a draft has a Korean reason and a next step, and no engine text reaches
the teacher."""

import re
import unittest
from types import SimpleNamespace

from server.models import APIError, MissedProblem, Problem
from server.reasons import (
    CAUSES,
    FAILURES,
    NOT_RETRIED,
    cause_of,
    engine_failure,
    failure_message,
    has_english,
    missed_problem,
    problem_label,
)


def result(failure_code=None, reason=None, state="failed", provider_error=None):
    provider_results = [{"stage": "explore", "error_code": provider_error}] if provider_error else []
    return SimpleNamespace(failure_code=failure_code, reason=reason, state=state,
                           provenance={"provider_results": provider_results})


class EngineFailureTests(unittest.TestCase):
    """The pilot's 96 failures: 83 source_ambiguous at extract, 9 narration, 2 contradiction, 1 timeout, 1 input_limit
    (and 4 unverified drafts). Each engine result is built the way pipeline.generate fills it."""

    def test_an_ambiguous_source_names_what_the_teacher_should_check(self):
        error = engine_failure(result("source_ambiguous", "Unresolved source conditions (2)", "needs_clarification"))
        self.assertEqual((error.code, cause_of(error.code)), ("source_unread", "source"))
        self.assertIn("읽을 수 없는 조건이 2개", error.message)
        self.assertIn("원본과 같은지 비교", error.message)
        mixed = engine_failure(result("source_ambiguous", "Multiple problems in one source text", "needs_clarification"))
        self.assertEqual((mixed.code, cause_of(mixed.code)), ("source_mixed", "source"))
        self.assertIn("다른 문항이나 안내 문구가 섞여", mixed.message)
        other = engine_failure(result("source_ambiguous", "Not a mathematics problem", "needs_clarification"))
        self.assertEqual((other.code, cause_of(other.code)), ("source_not_problem", "source"))
        self.assertIn("수학 문제로 읽히지 않았어요", other.message)

    def test_a_broken_source_fact_is_a_source_failure(self):
        for code in ("source_invalid", "source_semantic_mismatch"):
            self.assertEqual(cause_of(engine_failure(result(code, "Invalid facts")).code), "source", code)
        # The ingestion worker failing is the server's trouble, not the text's.
        self.assertEqual(cause_of(engine_failure(result("source_invalid", "processing_timeout")).code), "transient")
        self.assertEqual(cause_of(engine_failure(result("source_invalid", "dependency_missing")).code), "unknown")

    def test_a_late_or_broken_provider_is_a_transient_failure(self):
        self.assertEqual(cause_of(engine_failure(result("provider_failure", "Provider did not complete")).code), "transient")
        self.assertEqual(cause_of(engine_failure(result("provider_failure", "network")).code), "transient")
        self.assertEqual(cause_of(engine_failure(result("provider_failure", "quota")).code), "transient")
        timeout = engine_failure(result("timeout", "Provider did not finish within the stage deadline"))
        self.assertEqual((timeout.code, cause_of(timeout.code)), ("generation_timeout", "transient"))
        self.assertIn("잠시 뒤 다시", timeout.message)

    def test_an_input_or_output_limit_is_a_length_failure(self):
        error = engine_failure(result("provider_failure", "input_limit"))
        self.assertEqual((error.code, cause_of(error.code)), ("input_limit", "limit"))
        self.assertIn("길이", error.message)
        self.assertEqual(engine_failure(result("budget_blocked", "Input exceeds stage token cap", "budget_blocked")).code,
                         "input_limit")
        self.assertEqual(engine_failure(result("provider_failure", "output_limit: the answer ran out of room")).code,
                         "output_limit")
        # A stage that stopped at max_tokens reports only "did not complete"; the call's own code says why.
        cut = engine_failure(result("provider_failure", "Provider did not complete", provider_error="output_limit"))
        self.assertEqual((cut.code, cause_of(cut.code)), ("output_limit", "limit"))

    def test_only_a_too_long_input_is_never_tried_twice(self):
        # The same text is the same length on a second try, so input_limit is not repeated; a too-long answer may
        # come out shorter, so output_limit stays retried (jobs.RETRIED).
        self.assertEqual(NOT_RETRIED, frozenset({"input_limit"}))
        self.assertNotIn("output_limit", NOT_RETRIED)
        self.assertEqual(cause_of("input_limit"), "limit")
        self.assertIn("길이", FAILURES["input_limit"].message)

    def test_every_path_contradicting_itself_is_an_unverified_failure(self):
        error = engine_failure(result("provider_failure", "All generated paths contain a contradiction or use methods above the audience"))
        self.assertEqual((error.code, cause_of(error.code)), ("no_verified_path", "unverified"))
        self.assertEqual(cause_of(engine_failure(result("unsupported_verification", "The solved function's graph matches no single choice",
                                                        "needs_review")).code), "unverified")

    def test_teacher_constraints_without_a_path_are_a_style_failure(self):
        # A needs_clarification stop without its own code is stored as source_ambiguous; the reason tells it apart.
        self.assertEqual(cause_of(engine_failure(result("source_ambiguous", "No path satisfies all teacher constraints",
                                                        "needs_clarification")).code), "style")
        for code in ("contradictory_constraints", "unknown_forbidden_method", "unsupported_method"):
            self.assertEqual(cause_of(engine_failure(result(code, "x")).code), "style", code)

    def test_a_run_still_under_way_asks_to_try_again(self):
        # A needs_review stop without its own code is stored as provider_failure.
        error = engine_failure(result("provider_failure", "Prior execution is incomplete; automatic redispatch blocked", "needs_review"))
        self.assertEqual((error.code, cause_of(error.code)), ("generation_busy", "transient"))

    def test_only_the_service_budget_ends_the_job(self):
        self.assertEqual(engine_failure(result("budget_blocked", "budget_exceeded", "budget_blocked")).code, "budget_blocked")
        # The run's own call limit and a run-store conflict are this problem's failure, not the job's or the sheet's.
        self.assertEqual(engine_failure(result("budget_blocked", "Global call limit reached")).code, "generation_failed")
        self.assertEqual(engine_failure(result("revision_conflict", "A finished generation cannot be overwritten")).code,
                         "generation_failed")

    def test_an_unknown_failure_still_says_what_to_do(self):
        error = engine_failure(result("provider_failure", "Quality recovery exhausted"))
        self.assertEqual((error.code, cause_of(error.code)), ("generation_failed", "unknown"))
        self.assertIn("다시 만들어", error.message)
        self.assertEqual(cause_of(engine_failure(result(None, "Selected mathematical path was modified")).code), "unknown")
        self.assertEqual(cause_of("test_failure"), "unknown")

    def test_every_message_is_korean_prose_without_engine_words(self):
        for code, failure in FAILURES.items():
            self.assertRegex(failure.message, "[가-힣]", code)
            self.assertFalse(has_english(failure.message), (code, failure.message))
            self.assertTrue(failure.message.endswith("요."), (code, failure.message))
            self.assertNotRegex(failure.message, "(습니다|입니다)", code)
        for cause, copy in CAUSES.items():
            self.assertFalse(has_english(copy.summary) or has_english(copy.next), cause)
            self.assertTrue(copy.summary.endswith("요"), copy.summary)
            self.assertTrue(copy.next.endswith("요."), copy.next)


class MissedProblemTests(unittest.TestCase):
    def test_a_generator_message_in_korean_is_kept_and_english_is_replaced(self):
        kept = missed_problem("p1", "source", APIError(422, "source_mixed", FAILURES["source_mixed"].message))
        self.assertEqual((kept.reason, kept.cause, kept.message), ("failed", "source", FAILURES["source_mixed"].message))
        replaced = missed_problem("p1", "unknown", APIError(502, "test_failure", "Deterministic provider failure."))
        self.assertEqual(replaced.message, "해설을 만드는 중 문제가 생겼어요. 다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요.")
        # A message with Korean around an engine word is not teacher text either.
        self.assertFalse(has_english(missed_problem("p1", "unknown", APIError(502, "x", "원인: Formula could not be decided")).message))

    def test_the_coarse_reason_follows_the_cause_and_old_records_still_load(self):
        self.assertEqual(missed_problem("p1", "figure").reason, "figure")
        self.assertEqual(missed_problem("p1", "unverified").reason, "unverified")
        self.assertEqual(missed_problem("p1", "changed").reason, "changed")
        self.assertEqual(missed_problem("p1", "narration").reason, "failed")
        # Jobs stored before causes existed carry reason and an empty message; the cause follows the reason.
        old = MissedProblem.model_validate({"problemId": "p", "reason": "unverified", "message": ""})
        self.assertEqual(old.cause, "unverified")
        self.assertEqual(MissedProblem.model_validate({"problemId": "p", "reason": "failed", "message": ""}).cause, "unknown")
        self.assertEqual(MissedProblem.model_validate({"problemId": "p", "reason": "figure"}).cause, "figure")


class SummaryTests(unittest.TestCase):
    def problem(self, number, subject=None):
        return Problem(id=f"p{number}", number=str(number), text="x", subject=subject)

    def test_the_elective_section_is_named_before_the_number(self):
        self.assertEqual(problem_label(self.problem(24, "미적분")), "미적분 24번")
        self.assertEqual(problem_label(self.problem(24, "  ")), "24번")
        self.assertEqual(problem_label(self.problem(3)), "3번")

    def test_one_problem_gets_its_reason_and_next_step(self):
        message = failure_message([("미적분 24번", missed_problem("m24", "unknown"))])
        self.assertEqual(message, "1문항은 만들지 못했어요. 미적분 24번은 해설을 만드는 중 문제가 생겼어요. "
                                  "다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요.")

    def test_many_failures_are_summarised_by_kind(self):
        missed = [(f"{n}번", missed_problem(f"p{n}", "source")) for n in range(1, 13)]
        missed += [("미적분 24번", missed_problem("m24", "narration")), ("기하 24번", missed_problem("g24", "narration"))]
        missed += [("5번", missed_problem("p5", "figure"))]
        message = failure_message(missed)
        self.assertEqual(message, "15문항은 만들지 못했어요. 12문항은 문항 글을 제대로 읽지 못했어요. "
                                  "미적분 24번, 기하 24번은 해설 문장을 만들지 못했어요. 5번은 그림 조건이 없어 "
                                  "해설을 만들 수 없었어요. 문항을 열면 무엇을 하면 되는지 보여요.")
        self.assertFalse(has_english(message))
        self.assertFalse(re.search(r"(습니다|입니다)", message))

    def test_no_failures_mean_no_message(self):
        self.assertEqual(failure_message([]), "")


class NoEnglishTests(unittest.TestCase):
    """Verifier evidence is English; the teacher sees a Korean sentence or the status's own, never '(원인: ...)'."""

    EVIDENCE = (
        ("warning", "Formula could not be decided (unchecked)"),
        ("warning", "Formula could not be decided (timeout)"),
        ("fail", "Formula is false: x + 10 = 12 is a false relation: 22 (identity means true for every value)"),
        ("fail", "Formula is outside the grammar: Unknown name 'foo'"),
        ("fail", "Solutions differ from the previous step's math"),
        ("warning", "Solution sets could not be compared"),
        ("fail", "Final answer disagrees with an independent solution; recheck the computation"),
        ("warning", "Final answer could not be compared"),
        ("warning", "A value assignment is not auto-checked"),
        ("warning", "Claim contains an unchecked mathematical assertion"),
        ("fail", "Cite existing fact ids from ['f1', 'f2']"),
        ("fail", "Missing authoritative facts: expression"),
        ("fail", "Unknown name 'sqrtx'"),
        ("pass", "Some future evidence string"),
    )

    def test_verifier_evidence_reaches_the_teacher_only_in_korean(self):
        from server.presentation import check_message
        for status, evidence in self.EVIDENCE:
            message = check_message(status, evidence)
            self.assertRegex(message, "[가-힣]", evidence)
            self.assertFalse(has_english(message), (evidence, message))
            self.assertNotIn("원인:", message)
        self.assertIn("기호 '>'", check_message("fail", "Unknown name '>'"))
        self.assertIn("계산으로 판단하지 못했어요", check_message("warning", "Formula could not be decided (unchecked)"))

    def test_a_check_already_in_korean_with_an_english_cause_loses_the_cause(self):
        from server.presentation import check_message
        stored = "자동으로 확인하지 못한 부분이 있어요. 직접 확인해 주세요. (원인: Formula could not be decided (unchecked))"
        self.assertEqual(check_message("warning", stored), "자동으로 확인하지 못한 부분이 있어요. 직접 확인해 주세요.")

    def test_the_harness_check_list_carries_no_engine_words(self):
        from server.harness import LiveHarness
        checks = [{"target": "s1", "status": status if status != "warning" else "unsupported", "evidence": evidence}
                  for status, evidence in self.EVIDENCE]
        engine = SimpleNamespace(checks=checks, provenance={"verification_level": "needs_review"})
        listed = LiveHarness._checks(engine, {"id": "p", "steps": [{"id": "s1"}]}, False)
        self.assertTrue(listed)
        for check in listed:
            self.assertFalse(has_english(check.message), check.message)

    def test_a_path_not_shown_lends_no_check_to_the_shown_one(self):
        # 2022 수능 8번 (2026-12-13): both paths had an s3, and the unshown path's false s3 was listed under the shown one
        from server.solution_builder import check_list
        checks = [{"target": "p1/s3", "status": "fail", "evidence": "Formula is false: 3*k^2 = 18"},
                  {"target": "p2/s3", "status": "pass", "evidence": "Formula holds (CAS)"}]
        engine = SimpleNamespace(checks=checks, provenance={})
        listed = check_list(engine, {"id": "p2", "steps": [{"id": "s3"}]}, False)
        self.assertEqual([c.status for c in listed if c.status == "fail"], [])
        self.assertIn("pass", [c.status for c in listed])

    def test_edit_rechecks_speak_korean_polite_form(self):
        import inspect

        import server.edit_checks
        source = inspect.getsource(server.edit_checks)
        sentences = re.findall(r'"([^"]*[가-힣][^"]*)"', source)
        self.assertTrue(sentences)
        for sentence in sentences:
            self.assertFalse(has_english(sentence), sentence)
            self.assertNotRegex(sentence, "니다[.]?$", sentence)  # 해요체, not 합쇼체 (DESIGN 7)


if __name__ == "__main__":
    unittest.main()
