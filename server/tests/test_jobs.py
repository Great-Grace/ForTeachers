"""Generation lifecycle, edit races and approval through real HTTP."""

import threading
import time
import unittest

from server.models import APIError, Job
from server.reasons import failure_error
from server.testing import ControlledGenerator, RunningServer, draft, event, terminal


class JobTests(unittest.TestCase):
    def setUp(self):
        self.generator = ControlledGenerator()
        self.running = RunningServer(self.generator)
        self.addCleanup(self.running.close)
        self.addCleanup(self.generator.release.set)
        self.browser = self.running.browser

    def ready(self, body=b"1. x=2"):
        worksheet = self.browser.source(self.browser.worksheet(), body)
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        return self.browser.patch(worksheet).data

    def start(self, worksheet):
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                        {"revision": worksheet["revision"], "problemIds": [p["id"] for p in worksheet["problems"]]})
        self.assertEqual(response.status, 202, response.data)
        return response.data["jobId"]

    def complete(self, worksheet):
        identifier = self.start(worksheet)
        response = self.browser.events(identifier)
        try:
            self.generator.release.set()
            return identifier, terminal(response)
        finally:
            response.close()

    def test_unexpected_failure_of_one_problem_does_not_stop_the_job(self):
        # Given: the first problem crashes with a non-API error, the second succeeds
        worksheet = self.ready(b"1. crash\n2. x=2")
        # When
        _identifier, events = self.complete(worksheet)
        # Then: the job reports the failure but still drafts the second problem
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual(events[-1]["completed"], 2)
        problems = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data["problems"]
        self.assertIsNone(problems[0]["solution"])
        self.assertIsNotNone(problems[1]["solution"])

    def test_generation_when_source_is_unconfirmed(self):
        # Given
        worksheet = self.browser.source(self.browser.worksheet(), b"x=2")
        # When
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                        {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        # Then
        self.assertEqual(response.status, 422)
        self.assertFalse(self.generator.started.is_set())

    def test_generation_when_source_is_empty_but_confirmed(self):
        # Given
        worksheet = self.ready(b" ")
        # When
        response = self.browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                        {"revision": worksheet["revision"], "problemIds": [worksheet["problems"][0]["id"]]})
        # Then
        self.assertEqual(response.status, 422)
        self.assertFalse(self.generator.started.is_set())

    def test_events_when_subscribed_before_provider_completion(self):
        # Given
        worksheet = self.ready()
        identifier = self.start(worksheet)
        self.assertTrue(self.generator.started.wait(5))
        response = self.browser.events(identifier)
        self.addCleanup(response.close)
        initial = event(response)
        # When
        self.generator.release.set()
        notifications = terminal(response)
        # Then
        self.assertEqual(initial["state"], "running")
        self.assertEqual(notifications[-1]["state"], "completed")
        self.assertTrue(all(n["state"] == "running" for n in notifications[:-1]))
        self.assertEqual(notifications[-1]["completed"], 1)
        saved = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual(saved["jobId"], identifier)
        self.assertEqual(saved["problems"][0]["solution"]["status"], "draft")
        self.assertIsNone(saved["problems"][0]["solution"]["model"])
        self.assertEqual(saved["problems"][0]["solution"]["checks"][0]["status"], "warning")

    def test_events_reconnect_when_the_job_outlives_the_event_timeout(self):
        # Given: a provider blocked on an Event, so the first stream must hit the 2 s server deadline
        worksheet = self.ready()
        identifier = self.start(worksheet)
        self.assertTrue(self.generator.started.wait(5))
        stream = self.browser.events(identifier)
        self.addCleanup(stream.close)
        self.assertEqual(event(stream)["state"], "running")
        # When: the server closes the stream at the deadline before any terminal state
        self.assertEqual(stream.read(), b"")
        self.assertEqual(self.browser.request("GET", f"/api/jobs/{identifier}").data["state"], "running")
        self.generator.release.set()
        # Then: the client reconnects and receives the completion the first stream missed
        self.assertEqual(terminal(stream)[-1]["state"], "completed")
        self.assertGreaterEqual(stream.reconnects, 1)

    def test_reconnect_when_job_already_terminal(self):
        # Given
        worksheet = self.ready()
        identifier, notifications = self.complete(worksheet)
        # When
        response = self.browser.events(identifier)
        self.addCleanup(response.close)
        snapshot = event(response)
        # Then
        self.assertEqual(snapshot, notifications[-1])
        self.assertEqual(response.read(), b"")
        self.assertEqual(self.browser.request("GET", f"/api/jobs/{identifier}").data, snapshot)

    def test_persistence_when_another_problem_fails(self):
        # Given
        worksheet = self.ready(b"1. x=2\n2. fail\n3. y=2")
        # When
        _identifier, events = self.complete(worksheet)
        # Then
        self.assertEqual(events[-1]["state"], "failed")
        self.assertEqual(events[-1]["completed"], 3)
        saved = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual([p["solution"] is not None for p in saved["problems"]], [True, False, True])
        # The test double's English message never reaches the teacher; the kind's Korean sentence stands in.
        self.assertEqual(events[-1]["missed"], [{"problemId": saved["problems"][1]["id"], "reason": "failed", "cause": "unknown",
                                                 "message": "해설을 만드는 중 문제가 생겼어요. 다시 만들어 보고, "
                                                            "되풀이되면 직접 쓰기로 작성해 주세요."}])
        self.assertEqual(events[-1]["message"], "1문항은 만들지 못했어요. 2번은 해설을 만드는 중 문제가 생겼어요. "
                                                "다시 만들어 보고, 되풀이되면 직접 쓰기로 작성해 주세요.")

    def test_a_failed_problem_is_on_the_job_as_soon_as_it_fails(self):
        # Given: an elective problem whose text the engine cannot read fails at once; another waits at the provider
        blocked = threading.Event()
        self.addCleanup(blocked.set)

        class FailsOneBlocksAnother:
            def generate(self, user, request):
                if request.problem.text == "fail":
                    raise failure_error("source_mixed")
                if not blocked.wait(10):
                    raise APIError(504, "test_timeout", "Test provider was not released.")
                return draft()

        running = RunningServer(FailsOneBlocksAnother())
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"1. x=1\n24. fail\n3. x=3\n4. x=4\n5. x=5\n6. x=6")
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        worksheet["problems"][1]["subject"] = "미적분"
        worksheet = browser.patch(worksheet).data
        failed_id = worksheet["problems"][1]["id"]
        response = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                   {"revision": worksheet["revision"], "problemIds": [p["id"] for p in worksheet["problems"]]})
        self.assertEqual(response.status, 202, response.data)
        identifier = response.data["jobId"]
        stream = browser.events(identifier)
        self.addCleanup(stream.close)
        # When: the stream is read while the others are still at the provider
        update = event(stream)
        while not update["missed"]:
            self.assertEqual(update["state"] in ("queued", "running"), True, update)
            update = event(stream)
        # Then: the failure and its reason arrive while the job runs, and a reload (GET) sees the same
        expected = {"problemId": failed_id, "reason": "failed", "cause": "source",
                    "message": failure_error("source_mixed").message}
        self.assertEqual((update["state"], update["completed"], update["missed"]), ("running", 1, [expected]))
        reloaded = browser.request("GET", f"/api/jobs/{identifier}").data
        self.assertEqual((reloaded["state"], reloaded["missed"]), ("running", [expected]))
        # And: a stop asked for now (the last problem waits for a worker) keeps the failure and names it after the stop
        self.assertEqual(browser.request("POST", f"/api/jobs/{identifier}/cancel").status, 200)
        blocked.set()
        final = terminal(stream)[-1]
        self.assertEqual((final["state"], final["missed"]), ("failed", [expected]))
        self.assertLess(final["completed"], final["total"])
        self.assertEqual(final["message"], "작업을 중단했어요. 지금까지 만든 해설은 그대로 남아요. 1문항은 만들지 못했어요. "
                                           "미적분 24번은 문항 글을 제대로 읽지 못했어요. "
                                           "수식과 조건이 원본과 같은지 비교해 고친 뒤 다시 만들어 주세요.")
        saved = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual([p["solution"] is not None for p in saved["problems"][:2]], [True, False])

    def test_output_when_teacher_edits_during_generation(self):
        # Given
        worksheet = self.ready()
        identifier = self.start(worksheet)
        self.assertTrue(self.generator.started.wait(5))
        response = self.browser.events(identifier)
        self.addCleanup(response.close)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        current["problems"][0]["text"] = "intervening teacher edit"
        saved = self.browser.patch(current).data
        # When
        self.generator.release.set()
        events = terminal(response)
        # Then
        self.assertEqual(events[-1]["state"], "failed")
        after = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual(after["revision"], saved["revision"])
        self.assertEqual(after["problems"][0]["text"], "intervening teacher edit")
        self.assertIsNone(after["problems"][0]["solution"])
        prior = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{worksheet['revision']}").data
        self.assertIsNotNone(prior)

    def test_problems_of_one_job_are_made_at_the_same_time(self):
        # Given: a generator that only answers once three problems are in progress together
        together = threading.Barrier(3, timeout=5)
        self.generator.generate = lambda user, request: (together.wait(), draft())[1]
        worksheet = self.ready(b"1. x=1\n2. x=2\n3. x=3")
        # When
        _identifier, events = self.complete(worksheet)
        # Then
        self.assertEqual(events[-1]["state"], "completed", events[-1]["message"])
        saved = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertTrue(all(p["solution"] for p in saved["problems"]))

    def test_teacher_approves_a_finished_draft_while_the_rest_are_made(self):
        # Given: problem 1 is drafted at once, problem 2 waits
        slow = threading.Event()
        self.addCleanup(slow.set)
        self.generator.generate = lambda user, request: (request.problem.text != "x=2" or slow.wait(10), draft())[1]
        worksheet = self.ready(b"1. x=1\n2. x=2")
        identifier = self.start(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        for _ in range(100):
            if current["problems"][0]["solution"]:
                break
            time.sleep(0.05)
            current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        # When: the teacher approves it from the revision on screen, then the second draft arrives
        current["problems"][0]["solution"]["status"] = "approved"
        approved = self.browser.patch(current)
        response = self.browser.events(identifier)
        self.addCleanup(response.close)
        slow.set()
        events = terminal(response)
        # Then
        self.assertEqual(approved.status, 200, approved.data)
        self.assertEqual(events[-1]["state"], "completed", events[-1]["message"])
        saved = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual([p["solution"]["status"] for p in saved["problems"]], ["approved", "draft"])

    def test_save_from_before_a_draft_arrived_keeps_the_draft(self):
        # Given: the teacher's screen is from before problem 1's draft was saved
        self.generator.generate = lambda user, request: draft()
        worksheet = self.ready(b"1. x=1\n2. x=2")
        stale = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.complete(stale)
        # When: a memo is saved from that screen
        stale["problems"][1]["memo"] = "teacher memo"
        saved = self.browser.patch(stale)
        # Then: the memo invalidates only problem 2's draft; problem 1's draft stays
        self.assertEqual(saved.status, 200, saved.data)
        self.assertIsNotNone(saved.data["problems"][0]["solution"])
        self.assertIsNone(saved.data["problems"][1]["solution"])

    def test_save_conflicts_when_the_worksheet_changed_otherwise(self):
        # Given: another tab renamed the worksheet
        worksheet = self.ready()
        renamed = dict(worksheet, title="another tab")
        self.assertEqual(self.browser.patch(renamed).status, 200)
        # When
        response = self.browser.patch(dict(worksheet, title="this tab"))
        # Then
        self.assertEqual(response.status, 409)

    def test_drafts_start_while_the_teacher_checks_and_the_job_takes_them(self):
        # Given: a generator that names its identity (so drafts can be matched) and counts its calls
        calls: list[str] = []
        lock = threading.Lock()

        class Counting:
            cache_identity = "test-generator"

            def generate(self, user, request):
                with lock:
                    calls.append(request.problem.text)
                return draft()

        running = RunningServer(Counting())
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"1. x=1\n2. x=2\n3. x=3")
        # When: the teacher picks the audience (drafts start), then edits problem 3 and confirms all
        worksheet["audience"] = "m1s1"
        worksheet = browser.patch(worksheet).data
        for _ in range(100):
            if len(calls) == 3:
                break
            time.sleep(0.05)
        self.assertEqual(sorted(calls), ["x=1", "x=2", "x=3"])
        worksheet["problems"][2]["text"] = "x=33"
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        for _ in range(100):
            if len(calls) == 4:
                break
            time.sleep(0.05)
        response = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                   {"revision": worksheet["revision"], "problemIds": [p["id"] for p in worksheet["problems"]]})
        stream = browser.events(response.data["jobId"])
        self.addCleanup(stream.close)
        events = terminal(stream)
        # Then: every draft was made once, before the job; the edited problem from its new text
        self.assertEqual(events[-1]["state"], "completed", events[-1]["message"])
        self.assertEqual(sorted(calls), ["x=1", "x=2", "x=3", "x=33"])
        saved = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertTrue(all(p["solution"] for p in saved["problems"]))

    def test_cancel_stops_the_job_between_problems_and_keeps_the_finished_drafts(self):
        # Given: five problems; the first batch is at the provider, the rest wait for a free worker
        worksheet = self.ready(b"1. x=1\n2. x=2\n3. x=3\n4. x=4\n5. x=5")
        identifier = self.start(worksheet)
        self.assertTrue(self.generator.started.wait(5))
        stream = self.browser.events(identifier)
        self.addCleanup(stream.close)
        # When: the teacher stops the job, then the provider answers the problems already under way
        stopped = self.browser.request("POST", f"/api/jobs/{identifier}/cancel")
        self.assertEqual(stopped.status, 200, stopped.data)
        self.assertEqual(stopped.data["state"], "running")
        self.assertIn("중단", stopped.data["message"])
        self.generator.release.set()
        final = terminal(stream)[-1]
        # Then: the problems under way were finished and kept, the waiting ones were skipped, and the job says why
        in_flight = self.running.config.problem_workers
        self.assertEqual((final["state"], final["completed"]), ("failed", in_flight), final)
        self.assertIn("중단했어요", final["message"])
        self.assertIn("그대로 남아요", final["message"])
        saved = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertEqual(sum(1 for p in saved["problems"] if p["solution"]), in_flight)
        # And: a finished job cannot be stopped again, and a job that does not exist is not found
        self.assertEqual(self.browser.request("POST", f"/api/jobs/{identifier}/cancel").status, 409)
        self.assertEqual(self.browser.request("POST", "/api/jobs/missing/cancel").status, 404)

    def test_a_save_during_generation_does_not_make_the_job_problems_again(self):
        # Given: drafts started when the audience was chosen, and the job took them while problem 2's is still made
        calls: list[str] = []
        lock = threading.Lock()
        slow = threading.Event()
        self.addCleanup(slow.set)

        class Counting:
            cache_identity = "test-generator"

            def generate(self, user, request):
                with lock:
                    calls.append(request.problem.text)
                if request.problem.text == "x=2":
                    slow.wait(10)
                return draft()

        running = RunningServer(Counting())
        self.addCleanup(running.close)
        browser = running.browser
        worksheet = browser.source(browser.worksheet(), b"1. x=1\n2. x=2")
        worksheet["audience"] = "m1s1"
        for problem in worksheet["problems"]:
            problem["confirmed"] = True
        worksheet = browser.patch(worksheet).data
        response = browser.request("POST", f"/api/worksheets/{worksheet['id']}/generate",
                                   {"revision": worksheet["revision"], "problemIds": [p["id"] for p in worksheet["problems"]]})
        self.assertEqual(response.status, 202, response.data)
        current = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        for _ in range(100):
            if current["problems"][0]["solution"] and not running.app.jobs.prepared:
                break
            time.sleep(0.05)
            current = browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        # When: the teacher approves problem 1 while problem 2 is still being made
        current["problems"][0]["solution"]["status"] = "approved"
        approved = browser.patch(current)
        # Then: the save starts no second draft of problem 2; the job's own draft arrives
        self.assertEqual(approved.status, 200, approved.data)
        self.assertEqual(running.app.jobs.prepared, {})
        stream = browser.events(response.data["jobId"])
        self.addCleanup(stream.close)
        slow.set()
        events = terminal(stream)
        self.assertEqual(events[-1]["state"], "completed", events[-1]["message"])
        self.assertEqual(sorted(calls), ["x=1", "x=2"])

    def test_job_that_does_not_exist(self):
        # When
        results = [self.browser.request("GET", f"/api/jobs/{'0' * 32}{suffix}") for suffix in ("", "/events")]
        # Then
        self.assertEqual([r.status for r in results], [404, 404])

    def test_approval_when_draft_has_no_failing_checks(self):
        # Given
        worksheet = self.ready()
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        step_id = current["problems"][0]["solution"]["steps"][0]["id"]
        check_id = current["problems"][0]["solution"]["checks"][0]["id"]
        current["problems"][0]["solution"]["status"] = "approved"
        # When
        saved = self.browser.patch(current)
        # Then
        self.assertEqual(saved.status, 200)
        self.assertEqual(saved.data["problems"][0]["solution"]["status"], "approved")
        self.assertEqual(saved.data["problems"][0]["solution"]["steps"][0]["id"], step_id)
        self.assertEqual(saved.data["problems"][0]["solution"]["checks"][0]["id"], check_id)

    def test_approval_when_client_removes_failing_checks(self):
        # Given
        worksheet = self.ready(b"fail-check")
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        current["problems"][0]["solution"]["status"] = "approved"
        current["problems"][0]["solution"]["checks"] = []
        # When
        saved = self.browser.patch(current)
        # Then
        self.assertEqual(saved.status, 422)
        self.assertEqual(saved.data["error"]["code"], "approval_blocked")

    def test_approval_when_final_answer_is_empty(self):
        # Given
        worksheet = self.ready()
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        current["problems"][0]["solution"]["finalAnswer"] = ""
        current = self.browser.patch(current).data
        current["problems"][0]["solution"]["status"] = "approved"
        # When
        saved = self.browser.patch(current)
        # Then
        self.assertEqual(saved.status, 422)

    def test_invalidation_when_problem_input_changes(self):
        # Given
        worksheet = self.ready()
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        current["problems"][0]["memo"] = "new direction"
        # When
        saved = self.browser.patch(current)
        # Then
        self.assertIsNone(saved.data["problems"][0]["solution"])
        prior = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{current['revision']}").data
        self.assertIsNotNone(prior["problems"][0]["solution"])

    def test_invalidation_when_frame_changes(self):
        # Given
        worksheet = self.ready()
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        current["frame"] = "lesson"
        # When
        saved = self.browser.patch(current)
        # Then
        self.assertIsNone(saved.data["problems"][0]["solution"])
        prior = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{current['revision']}").data
        self.assertIsNotNone(prior["problems"][0]["solution"])

    def test_recovery_when_persisted_job_was_interrupted(self):
        # Given
        worksheet = self.ready()
        user = self.browser.request("GET", "/api/session").data["user"]
        interrupted = Job(id="interrupted", state="running", completed=0, total=1,
                          message="", worksheetId=worksheet["id"])
        with self.running.app.db.transaction() as db:
            db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?)",
                       (interrupted.id, user["id"], worksheet["id"], interrupted.model_dump_json(),
                        worksheet["revision"], "{}"))
        # When
        self.running.restart(self.generator)
        # Then
        result = self.running.browser.request("GET", "/api/jobs/interrupted")
        self.assertEqual(result.data["state"], "failed")
        self.assertEqual(result.data["completed"], 0)

    def test_version_history_and_separate_approvals(self):
        # Given: worksheet with solution approved as version A
        worksheet = self.ready()
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        current["problems"][0]["solution"]["status"] = "approved"
        approved_a = self.browser.patch(current).data
        rev_a = approved_a["revision"]
        self.assertEqual(approved_a["problems"][0]["solution"]["status"], "approved")

        # When: memo is changed to B
        current_b = dict(approved_a)
        current_b["problems"][0]["memo"] = "modified teacher memo"
        saved_b = self.browser.patch(current_b).data
        # Then: head revision invalidates solution applicability
        self.assertIsNone(saved_b["problems"][0]["solution"])

        # And: prior revision A is intact with approval and checks
        prior_a = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{rev_a}").data
        self.assertEqual(prior_a["revision"], rev_a)
        self.assertIsNotNone(prior_a["problems"][0]["solution"])
        self.assertEqual(prior_a["problems"][0]["solution"]["status"], "approved")

        # And: candidate B can generate, store draft, and be approved separately
        self.complete(saved_b)
        head_b = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        self.assertIsNotNone(head_b["problems"][0]["solution"])
        head_b["problems"][0]["solution"]["status"] = "approved"
        approved_b = self.browser.patch(head_b).data
        self.assertEqual(approved_b["problems"][0]["solution"]["status"], "approved")
        self.assertNotEqual(approved_b["revision"], rev_a)

    def test_version_access_when_missing(self):
        # Given
        worksheet = self.ready()
        self.complete(worksheet)
        # When / Then: missing revision gets 404
        response_missing = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/9999")
        self.assertEqual(response_missing.status, 404)

    def test_mathematical_edit_clears_failing_checks_and_allows_approval(self):
        # Given: worksheet generated with fail-check
        worksheet = self.ready(b"fail-check")
        self.complete(worksheet)
        current = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}").data
        # Prior check has fail status
        self.assertTrue(any(c["status"] == "fail" for c in current["problems"][0]["solution"]["checks"]))
        rev_fail = current["revision"]

        # When: teacher edits mathematics (finalAnswer or steps)
        current["problems"][0]["solution"]["finalAnswer"] = "x=10"
        edited = self.browser.patch(current).data
        # Then: failing checks are cleared in current edit, replaced with review warning
        self.assertFalse(any(c["status"] == "fail" for c in edited["problems"][0]["solution"]["checks"]))
        self.assertTrue(any(c["status"] == "warning" for c in edited["problems"][0]["solution"]["checks"]))

        # And: past failing check remains preserved in prior version
        prior = self.browser.request("GET", f"/api/worksheets/{worksheet['id']}/versions/{rev_fail}").data
        self.assertTrue(any(c["status"] == "fail" for c in prior["problems"][0]["solution"]["checks"]))

        # And: teacher can approve the edited mathematics without permanent blockage
        edited["problems"][0]["solution"]["status"] = "approved"
        approved = self.browser.patch(edited)
        self.assertEqual(approved.status, 200)
        self.assertEqual(approved.data["problems"][0]["solution"]["status"], "approved")

    def test_frozen_policy_snapshot_during_batch_generation(self):
        # Given: worksheet with 2 problems
        worksheet = self.ready(b"1. x=2\n2. y=3")
        self.assertEqual(len(worksheet["problems"]), 2)
        self.generator.policy_version = 1
        self.generator.requests.clear()

        # When: batch job starts under policy_version=1
        identifier = self.start(worksheet)
        self.assertTrue(self.generator.started.wait(5))

        # Teacher policy head advances to version 2 while job is running
        self.generator.policy_version = 2

        # Release generator and complete batch
        response = self.browser.events(identifier)
        try:
            self.generator.release.set()
            terminal(response)
        finally:
            response.close()

        # Then: both problems in the batch used frozen policy_version=1
        self.assertEqual(len(self.generator.requests), 2)
        self.assertEqual(self.generator.requests[0].policy_version, 1)
        self.assertEqual(self.generator.requests[1].policy_version, 1)

        # When: a new job starts after policy head changed to 2
        worksheet2 = self.ready(b"1. z=5")
        self.generator.requests.clear()
        self.generator.started.clear()
        self.generator.release.clear()
        identifier2 = self.start(worksheet2)
        self.assertTrue(self.generator.started.wait(5))
        response2 = self.browser.events(identifier2)
        try:
            self.generator.release.set()
            terminal(response2)
        finally:
            response2.close()

        # Then: new job uses new policy_version=2
        self.assertEqual(len(self.generator.requests), 1)
        self.assertEqual(self.generator.requests[0].policy_version, 2)
