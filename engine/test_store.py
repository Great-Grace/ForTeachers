"""Persistence boundaries for runs, feedback approval, and teacher policies."""

import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contracts import GenerationResult
from store import RunStore, StoreConflictError, StoreValidationError


class TestRunStore(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "runs.sqlite3"
        self.store = RunStore(self.path)
        self.initial = {
            "teacher_id": "teacher-a", "version": 1,
            "rules": [{"predicate": {"problem_family": "quadratic"}, "must_not_use": ["derivative"]}],
            "move_preferences": {"factor": 1.0}, "granularity": "fine", "raw_instructions": "Show all steps",
            "must_use": [], "must_not_use": ["derivative"],
        }
        self.store.get_policy("teacher-a", self.initial)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def finish_run(self, run_id="generation-a", teacher_id="teacher-a", version=1, state="draft_ready"):
        self.store.get_policy(teacher_id)
        self.store.begin_run(run_id, teacher_id, version, f"hash-{run_id}", f"key-{run_id}")
        result = GenerationResult(
            generation_id=run_id, state=state, teacher_id=teacher_id, policy_version=version,
            candidates=[{"id": "factor-path", "moves": ["factor"]}, {"id": "square-path", "moves": ["square"]}],
            selected_path={"id": "factor-path", "moves": ["factor"]},
            provenance={"provider": "replay"},
        )
        self.store.save_result(result)
        return result

    def feedback(self, event_id="event-a", generation_id="generation-a", teacher_id="teacher-a", version=1, **extra):
        event = {
            "event_id": event_id, "generation_id": generation_id, "teacher_id": teacher_id,
            "policy_version": version, "chosen": "square", "rejected": ["factor"],
            "rewrite": "Use complete square first", "reason": "Easier for this class",
        }
        event.update(extra)
        return event

    def test_teacher_bound_idempotency_reuses_run_and_rejects_other_request(self):
        first = self.store.begin_run("first", "teacher-a", 1, "hash-a", "shared-key")
        self.assertTrue(first["created"])
        self.assertEqual(first["state"], "in_progress")
        duplicate = self.store.begin_run("unused-new-id", "teacher-a", 1, "hash-a", "shared-key")
        self.assertFalse(duplicate["created"])
        self.assertEqual(duplicate["run_id"], "first")
        self.assertIsNone(duplicate["result"])
        with self.assertRaises(StoreConflictError):
            self.store.find_request("teacher-a", "shared-key", "different-hash")
        with self.assertRaises(StoreConflictError):
            self.store.begin_run("other", "teacher-a", 1, "different-hash", "shared-key")
        self.store.get_policy("teacher-b")
        other = self.store.begin_run("other-teacher", "teacher-b", 1, "hash-a", "shared-key")
        self.assertTrue(other["created"])
        self.assertEqual(other["teacher_id"], "teacher-b")

    def test_finished_result_round_trip_and_immutable_run_snapshot(self):
        result = self.finish_run()
        self.assertEqual(self.store.get_result(result.generation_id).to_dict(), result.to_dict())
        self.store.save_result(result)
        request = self.store.find_request("teacher-a", "key-generation-a", "hash-generation-a")
        self.assertEqual(request["state"], "finished")
        self.assertEqual(request["result"].to_dict(), result.to_dict())
        self.store.propose_feedback(self.feedback())
        self.store.approve_feedback("event-a", "teacher-a")
        saved = self.store.find_request("teacher-a", "key-generation-a", "hash-generation-a")
        self.assertEqual(saved["policy_snapshot"], self.initial)
        self.assertEqual(saved["result"].policy_version, 1)
        result.reason = "Attempt to overwrite"
        with self.assertRaises(StoreConflictError):
            self.store.save_result(result)

    def test_in_progress_request_survives_reopen_without_fake_resume(self):
        self.store.begin_run("interrupted", "teacher-a", 1, "hash", "retry")
        self.store.close()
        self.store = RunStore(self.path)
        request = self.store.find_request("teacher-a", "retry", "hash")
        self.assertEqual(request["state"], "in_progress")
        self.assertIsNone(request["result"])
        self.assertFalse(self.store.begin_run("replacement", "teacher-a", 1, "hash", "retry")["created"])

    def test_result_cannot_change_run_teacher_or_policy(self):
        self.store.begin_run("run", "teacher-a", 1, "hash", "key")
        with self.assertRaises(StoreValidationError):
            self.store.save_result(GenerationResult("run", "draft_ready", "teacher-b", 1))
        with self.assertRaises(StoreValidationError):
            self.store.save_result(GenerationResult("run", "draft_ready", "teacher-a", 2))
        with self.assertRaises(KeyError):
            self.store.save_result(GenerationResult("missing", "draft_ready", "teacher-a", 1))
        self.assertIsNone(self.store.get_result("run"))

    def test_pathlike_teacher_ids_are_values_in_one_database(self):
        teacher_id = "../../outside'; DROP TABLE runs; --"
        policy = self.store.get_policy(teacher_id)
        self.assertEqual(policy["teacher_id"], teacher_id)
        self.finish_run("pathlike-run", teacher_id)
        self.store.propose_feedback(self.feedback("pathlike-event", "pathlike-run", teacher_id))
        updated = self.store.approve_feedback("pathlike-event", teacher_id)
        self.assertEqual(updated["move_preferences"]["square"], 0.5)
        self.assertEqual(self.store.get_policy("teacher-a"), self.initial)
        self.assertEqual({item.name for item in Path(self.temp.name).iterdir()},
                         {"runs.sqlite3", "runs.sqlite3-wal", "runs.sqlite3-shm"})

    def test_teacher_isolation_for_runs_feedback_and_rollback(self):
        self.finish_run()
        self.store.get_policy("teacher-b")
        with self.assertRaises(KeyError):
            self.store.propose_feedback(self.feedback(teacher_id="teacher-b"))
        self.store.propose_feedback(self.feedback())
        with self.assertRaises(KeyError):
            self.store.approve_feedback("event-a", "teacher-b")
        self.store.approve_feedback("event-a", "teacher-a")
        self.assertEqual(self.store.list_feedback("teacher-b"), [])
        self.assertEqual(self.store.get_policy("teacher-b")["version"], 1)
        with self.assertRaises(KeyError):
            self.store.rollback_policy("teacher-b", 2)

    def test_proposal_requires_owned_finished_generation_and_original_policy(self):
        with self.assertRaises(KeyError):
            self.store.propose_feedback(self.feedback())
        self.store.begin_run("generation-a", "teacher-a", 1, "hash", "key")
        with self.assertRaises(StoreValidationError):
            self.store.propose_feedback(self.feedback())
        self.store.save_result(GenerationResult("generation-a", "failed", "teacher-a", 1))
        with self.assertRaises(StoreValidationError):
            self.store.propose_feedback(self.feedback())
        self.finish_run("complete")
        with self.assertRaises(StoreValidationError):
            self.store.propose_feedback(self.feedback(generation_id="complete", version=2))

    def test_proposal_does_not_update_policy_or_trust_approval_fields(self):
        self.finish_run(state="needs_review")
        event = self.feedback(approved_at="2000-01-01", state="approved", applied_policy_version=99,
                              conditional_rule={"must_use": ["square"]})
        proposed = self.store.propose_feedback(event)
        self.assertEqual(proposed["state"], "proposed")
        self.assertIsNone(proposed["approved_at"])
        self.assertIsNone(proposed["applied_policy_version"])
        self.assertEqual(self.store.get_policy("teacher-a"), self.initial)
        self.assertEqual(self.store.propose_feedback(event), proposed)
        updated = self.store.approve_feedback("event-a", "teacher-a")
        self.assertEqual(updated["move_preferences"], {"factor": 0.75, "square": 0.5})
        self.assertEqual(updated["version"], 2)
        for key in ("rules", "granularity", "raw_instructions", "must_use", "must_not_use"):
            self.assertEqual(updated[key], self.initial[key])
        approved = self.store.list_feedback("teacher-a")[0]
        self.assertEqual(approved["reason"], "Easier for this class")
        self.assertEqual(approved["rewrite"], event["rewrite"])
        self.assertEqual(approved["conditional_rule"], event["conditional_rule"])
        self.assertEqual(approved["state"], "approved")
        self.assertNotEqual(approved["approved_at"], "2000-01-01")
        self.assertEqual(approved["applied_policy_version"], 2)

    def test_duplicate_approval_is_no_op_even_after_policy_advances(self):
        self.finish_run()
        self.store.propose_feedback(self.feedback())
        approved_policy = self.store.approve_feedback("event-a", "teacher-a")
        approved_at = self.store.list_feedback("teacher-a")[0]["approved_at"]
        self.assertEqual(self.store.approve_feedback("event-a", "teacher-a"), approved_policy)
        self.store.rollback_policy("teacher-a", 1)
        self.assertEqual(self.store.approve_feedback("event-a", "teacher-a"), approved_policy)
        self.assertEqual(self.store.get_policy("teacher-a")["version"], 3)
        self.assertEqual(self.store.list_feedback("teacher-a")[0]["approved_at"], approved_at)

    def test_feedback_approved_after_the_policy_moved_adds_to_the_current_head(self):
        # ADR-012 §4: preference changes are sums, so a proposal made on version 1 still applies on top of later
        # versions, including settings saves that touched other keys
        self.finish_run()
        self.store.propose_feedback(self.feedback("first"))
        self.store.propose_feedback(self.feedback("second"))
        self.store.approve_feedback("first", "teacher-a")
        self.store.save_policy("teacher-a", 2, {"granularity": "coarse"}, "settings")
        policy = self.store.approve_feedback("second", "teacher-a")
        self.assertEqual(policy["version"], 4)
        self.assertEqual(policy["granularity"], "coarse")
        self.assertEqual(policy["move_preferences"], {"factor": 0.5, "square": 1.0})
        self.assertEqual(self.store.get_policy("teacher-a"), policy)
        second = next(event for event in self.store.list_feedback("teacher-a") if event["event_id"] == "second")
        self.assertEqual((second["state"], second["policy_version"], second["applied_policy_version"]), ("approved", 1, 4))
        self.assertEqual([v["source"] for v in self.store.list_policy_versions("teacher-a")],
                         ["method", "settings", "method", "initial"])

    def test_save_policy_replaces_only_the_given_keys(self):
        saved = self.store.save_policy("teacher-a", 1, {"emphasis": ["검산"], "raw_instructions": "짧게"}, "settings")
        self.assertEqual(saved, {**self.initial, "version": 2, "emphasis": ["검산"], "raw_instructions": "짧게"})
        self.assertEqual(self.store.get_policy("teacher-a"), saved)
        self.assertEqual(self.store.get_policy_snapshot("teacher-a", 1), self.initial)
        again = self.store.save_policy("teacher-a", 2, {"move_preferences": {"square": 2, "factor": -2.0}}, "method")
        self.assertEqual(again["move_preferences"], {"square": 2, "factor": -2.0})
        self.assertEqual((again["emphasis"], again["raw_instructions"], again["version"]), (["검산"], "짧게", 3))
        versions = self.store.list_policy_versions("teacher-a")
        self.assertEqual([(v["version"], v["source"]) for v in versions], [(3, "method"), (2, "settings"), (1, "initial")])
        self.assertTrue(all(set(v) == {"version", "created_at", "source"} and v["created_at"] for v in versions))
        self.assertGreaterEqual(versions[0]["created_at"], versions[2]["created_at"])

    def test_save_policy_conflicts_and_validates_without_writing(self):
        with self.assertRaises(StoreConflictError):
            self.store.save_policy("teacher-a", 2, {"granularity": "fine"}, "settings")
        with self.assertRaises(KeyError):
            self.store.save_policy("nobody", 1, {"granularity": "fine"}, "settings")
        for changes, source in (({"granularity": "verbose"}, "settings"), ({"emphasis": "검산"}, "settings"),
                                ({"emphasis": [1]}, "settings"), ({"raw_instructions": None}, "settings"),
                                ({"move_preferences": [1]}, "settings"), ({"move_preferences": {"square": "2"}}, "settings"),
                                ({"move_preferences": {"square": float("inf")}}, "settings"),
                                ({"move_preferences": {"square": True}}, "settings"), ({"rules": []}, "settings"),
                                ({"must_use": ["square"]}, "settings"), ({"granularity": "fine"}, "screen"),
                                ("fine", "settings")):
            with self.subTest(changes=changes, source=source), self.assertRaises(StoreValidationError):
                self.store.save_policy("teacher-a", 1, changes, source)
        self.assertEqual(self.store.get_policy("teacher-a"), self.initial)
        self.assertEqual(len(self.store.list_policy_versions("teacher-a")), 1)

    def test_version_sources_cover_rollback_and_rows_saved_before_the_source_column(self):
        self.finish_run()
        self.store.propose_feedback(self.feedback())
        self.store.approve_feedback("event-a", "teacher-a")
        self.store.rollback_policy("teacher-a", 1)
        self.store.save_policy("teacher-a", 3, {}, "proposal")
        versions = self.store.list_policy_versions("teacher-a")
        self.assertEqual([(v["version"], v["source"]) for v in versions],
                         [(4, "proposal"), (3, "rollback"), (2, "method"), (1, "initial")])
        self.assertEqual(self.store.get_policy("teacher-a")["version"], 4)
        # Rows from before ADR-012 carry no source: read it from what else the row says
        self.store._db.execute("UPDATE policy_snapshots SET source = NULL WHERE teacher_id = 'teacher-a'")
        self.assertEqual([v["source"] for v in self.store.list_policy_versions("teacher-a")],
                         ["settings", "rollback", "method", "initial"])
        self.assertEqual(self.store.list_policy_versions("teacher-b"), [])

    def test_old_database_without_the_source_column_is_migrated_on_open(self):
        import sqlite3
        old_path = Path(self.temp.name) / "old.sqlite3"
        old = sqlite3.connect(old_path)
        old.executescript("""
            CREATE TABLE policy_snapshots (teacher_id TEXT NOT NULL, version INTEGER NOT NULL, policy_json TEXT NOT NULL,
                created_at TEXT NOT NULL, source_event_id TEXT, source_version INTEGER, PRIMARY KEY (teacher_id, version));
            CREATE TABLE policy_heads (teacher_id TEXT PRIMARY KEY, version INTEGER NOT NULL);
            INSERT INTO policy_snapshots VALUES ('t', 1, '{"teacher_id": "t", "version": 1, "rules": [],
                "move_preferences": {}, "granularity": "normal", "raw_instructions": "", "must_use": [], "must_not_use": []}',
                '2026-01-01T00:00:00+00:00', NULL, NULL);
            INSERT INTO policy_snapshots VALUES ('t', 2, '{"teacher_id": "t", "version": 2, "rules": [],
                "move_preferences": {"square": 0.5}, "granularity": "normal", "raw_instructions": "", "must_use": [],
                "must_not_use": []}', '2026-01-02T00:00:00+00:00', 'event-old', NULL);
            INSERT INTO policy_heads VALUES ('t', 2);
        """)
        old.close()
        store = RunStore(old_path)
        try:
            columns = {row[1] for row in store._db.execute("PRAGMA table_info(policy_snapshots)")}
            self.assertIn("source", columns)
            self.assertEqual([(v["version"], v["source"]) for v in store.list_policy_versions("t")],
                             [(2, "method"), (1, "initial")])
            saved = store.save_policy("t", 2, {"granularity": "fine"}, "settings")
            self.assertEqual((saved["version"], saved["move_preferences"]), (3, {"square": 0.5}))
            self.assertEqual(store.list_policy_versions("t")[0]["source"], "settings")
            store.close()
            store = RunStore(old_path)  # the migration is idempotent
            self.assertEqual(store.get_policy("t")["version"], 3)
            self.assertEqual(store.delete_teacher("t"), [])
            self.assertEqual(store.list_policy_versions("t"), [])
        finally:
            store.close()

    def test_candidate_moves_accept_open_path_catalog_ids(self):
        self.store.begin_run("open-run", "teacher-a", 1, "hash-open", "key-open")
        self.store.save_result(GenerationResult(
            "open-run", "draft_ready", "teacher-a", 1,
            candidates=[{"id": "p1", "moves": ["linear_equation", "routine_calculation"], "steps": []},
                        {"id": "p2", "moves": ["vieta_relations"], "steps": []}]))
        proposed = self.store.propose_feedback(self.feedback("open-event", "open-run", chosen="vieta_relations",
                                                             rejected=["linear_equation"]))
        self.assertTrue(proposed["can_apply"])
        self.assertEqual(self.store.approve_feedback("open-event", "teacher-a")["move_preferences"],
                         {"factor": 1.0, "vieta_relations": 0.5, "linear_equation": -0.25})

    def test_unknown_move_and_rewrite_only_feedback_stay_proposals(self):
        self.finish_run()
        proposed = self.store.propose_feedback(self.feedback(chosen="teacher-new-move"))
        self.assertEqual(proposed["unsupported_moves"], ["teacher-new-move"])
        self.assertFalse(proposed["can_apply"])
        with self.assertRaises(StoreValidationError):
            self.store.approve_feedback("event-a", "teacher-a")
        self.store.propose_feedback(self.feedback("rewrite-only", chosen=None, rejected=[], new_move={"id": "new"}))
        with self.assertRaises(StoreValidationError):
            self.store.approve_feedback("rewrite-only", "teacher-a")
        self.assertEqual(self.store.get_policy("teacher-a"), self.initial)
        self.assertTrue(all(event["state"] == "proposed" for event in self.store.list_feedback("teacher-a")))

    def test_duplicate_event_id_cannot_change_audited_proposal(self):
        self.finish_run()
        self.store.propose_feedback(self.feedback())
        with self.assertRaises(StoreConflictError):
            self.store.propose_feedback(self.feedback(reason="Different reason"))
        self.assertEqual(self.store.list_feedback("teacher-a")[0]["reason"], "Easier for this class")

    def test_rollback_creates_new_version_and_preserves_snapshots(self):
        self.finish_run()
        self.store.propose_feedback(self.feedback())
        second = self.store.approve_feedback("event-a", "teacher-a")
        rollback = self.store.rollback_policy("teacher-a", 1)
        self.assertEqual(rollback, {**self.initial, "version": 3})
        self.assertEqual(self.store.get_policy_snapshot("teacher-a", 1), self.initial)
        self.assertEqual(self.store.get_policy_snapshot("teacher-a", 2), second)
        self.assertEqual(self.store.get_policy("teacher-a"), rollback)
        with self.assertRaises(KeyError):
            self.store.rollback_policy("teacher-a", 999)
        self.assertEqual(self.store.get_policy("teacher-a")["version"], 3)

    def test_concurrent_approvals_both_apply_in_sequence(self):
        # Each approval reads the head inside its own write transaction, so two connections serialize and both
        # changes land; the head never skips or loses a version
        self.finish_run()
        self.store.propose_feedback(self.feedback("first"))
        self.store.propose_feedback(self.feedback("second"))
        other_store = RunStore(self.path)
        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(self.store.approve_feedback, "first", "teacher-a")
                second = executor.submit(other_store.approve_feedback, "second", "teacher-a")
                versions = sorted([first.result()["version"], second.result()["version"]])
            self.assertEqual(versions, [2, 3])
            self.assertEqual(self.store.get_policy("teacher-a")["version"], 3)
            self.assertEqual(self.store.get_policy("teacher-a")["move_preferences"], {"factor": 0.5, "square": 1.0})
        finally:
            other_store.close()

    def test_stage_events_preserve_safe_metadata_and_reject_hidden_reasoning(self):
        self.store.begin_run("run", "teacher-a", 1, "hash", "key")
        event = {"stage": "explore", "status": "completed", "usage": {"output_tokens": 10},
                 "route": {"reasoning_effort": "low"}}
        saved = self.store.add_event("run", event)
        self.assertEqual(self.store.list_events("run"), [saved])
        for sensitive in ({"reasoning": "private"}, {"nested": {"api_key": "credential"}},
                          {"stage": "extract", "source_body": "source-sentinel"},
                          {"stage": "extract", "usage": {"api_key": "credential-sentinel"}},
                          {"stage": "extract", "route": {"authorization": "credential-sentinel"}}):
            with self.assertRaises(StoreValidationError):
                self.store.add_event("run", sensitive)
        self.assertEqual(self.store.list_events("run"), [saved])

    def test_initial_policy_is_saved_once_and_returned_as_independent_data(self):
        returned = self.store.get_policy("teacher-a")
        returned["move_preferences"]["factor"] = 100
        self.assertEqual(self.store.get_policy("teacher-a", {"version": 100}), self.initial)
        self.assertEqual(self.store.get_policy_snapshot("teacher-a", 1), self.initial)
        with self.assertRaises(StoreValidationError):
            self.store.get_policy("new-teacher", {"teacher_id": "teacher-a"})


if __name__ == "__main__":
    unittest.main()
