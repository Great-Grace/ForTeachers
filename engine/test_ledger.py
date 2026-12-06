import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from contracts import NARRATE_SCHEMA, CallSpec
from ledger import BudgetError, BudgetExceeded, BudgetLedger
from routing import ModelRouter


def spec(key="request", stage="explore"):
    return CallSpec(stage, ModelRouter().resolve(stage), {"input": "Prompt"}, NARRATE_SCHEMA, key)


def exact_usage(inputs=1000, outputs=50):
    return {"input_tokens": inputs, "input_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 200},
            "output_tokens": outputs, "output_tokens_details": {"reasoning_tokens": 20}, "total_tokens": inputs + outputs}


class LedgerTests(unittest.TestCase):
    def test_reservation_uses_highest_input_price_and_global_cap(self):
        ledger = BudgetLedger(":memory:")
        for number in range(5):
            ledger.reserve(f"run-{number}", spec(str(number)), 8000)
        self.assertEqual(ledger.summary()["committed_micro_usd"], 400000)
        with self.assertRaises(BudgetExceeded):
            ledger.reserve("another-run", spec("extra"), 0)
        self.assertEqual(ledger.summary("run-0")["committed_micro_usd"], 80000)
        self.assertEqual(ledger.summary("run-0")["global_committed_micro_usd"], 400000)

    def test_cache_write_is_replacement_price_and_reasoning_not_double_counted(self):
        ledger = BudgetLedger(":memory:")
        key = ledger.reserve("run", spec(), 1000)
        settled = ledger.settle(key, exact_usage())
        # 100 cached * .10 + 200 writes * 2.50 + 700 normal * 2 + 50 outputs * 10
        self.assertEqual(settled["cost_micro_usd"], 2410)
        summary = ledger.summary()
        self.assertEqual(summary["actual_micro_usd"], 2410)
        self.assertEqual(summary["reserved_micro_usd"], 0)
        self.assertTrue(summary["pricing_exact"])

    def test_missing_cache_details_is_truthful_conservative_bound(self):
        ledger = BudgetLedger(":memory:")
        key = ledger.reserve("run", spec(), 1000)
        usage = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 100}, "output_tokens": 50}
        settled = ledger.settle(key, usage)
        self.assertEqual(settled["cost_micro_usd"], 2760)
        self.assertFalse(settled["pricing_exact"])
        summary = ledger.summary()
        self.assertEqual(summary["actual_micro_usd"], 0)
        self.assertEqual(summary["conservative_micro_usd"], 2760)
        self.assertEqual(summary["committed_micro_usd"], 2760)
        self.assertFalse(summary["pricing_exact"])

    def test_unknown_retains_full_reservation_and_is_idempotent(self):
        ledger = BudgetLedger(":memory:")
        call = spec()
        key = ledger.reserve("run", call, 1000)
        before = ledger.summary()["committed_micro_usd"]
        ledger.retain_unknown(key)
        ledger.retain_unknown(key)
        self.assertEqual(ledger.reserve("run", call, 1000), key)
        self.assertEqual(ledger.summary()["committed_micro_usd"], before)
        self.assertEqual(ledger.summary()["calls"][0]["status"], "unknown")
        self.assertTrue(ledger.summary()["usage_unknown"])
        ledger.settle(key, exact_usage())
        ledger.settle(key, exact_usage())
        ledger.retain_unknown(key)
        self.assertEqual(ledger.reservation(key)["status"], "settled")
        self.assertEqual(ledger.summary()["committed_micro_usd"], 2410)
        changed_usage = exact_usage(outputs=51)
        with self.assertRaises(BudgetError):
            ledger.settle(key, changed_usage)

    def test_refused_call_releases_its_reservation(self):
        # Given: a call the provider turned away (HTTP 400) before running it
        ledger = BudgetLedger(":memory:")
        key = ledger.reserve("run", spec(), 1000)
        # When: it is released, twice
        ledger.release(key)
        ledger.release(key)
        # Then: it holds nothing against the cap and is not unknown spend
        summary = ledger.summary()
        self.assertEqual(summary["committed_micro_usd"], 0)
        self.assertFalse(summary["usage_unknown"])
        self.assertEqual(ledger.reservation(key)["cost_basis"], "refused")

    def test_same_request_key_never_means_dispatch_completed(self):
        ledger = BudgetLedger(":memory:")
        key = ledger.reserve("run", spec(), 1000)
        self.assertEqual(ledger.reserve("run", spec(), 1000), key)
        self.assertEqual(ledger.reservation(key)["status"], "reserved")
        with self.assertRaises(BudgetError):
            ledger.reserve("run", replace(spec(), payload={"input": "Different"}), 1000)
        with self.assertRaises(BudgetError):
            ledger.reserve("run", spec(), 1001)

    def test_integer_round_up_for_fractional_micro_usd(self):
        ledger = BudgetLedger(":memory:")
        call = spec(stage="narrate")
        call = replace(call, route=replace(call.route, max_output_tokens=1))
        key = ledger.reserve("run", call, 1)
        self.assertEqual(ledger.reservation(key)["reserved_micro_usd"], 1)
        ledger.settle(key, {"input_tokens": 1, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}, "output_tokens": 1})
        self.assertEqual(ledger.summary()["actual_micro_usd"], 1)

    def test_parallel_independent_connections_cannot_overspend(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "ledger.sqlite"
            ledger = BudgetLedger(db_path)

            def reserve(number):
                try:
                    return BudgetLedger(db_path).reserve(f"run-{number}", spec(str(number)), 8000)
                except BudgetExceeded:
                    return None

            with ThreadPoolExecutor(max_workers=12) as pool:
                keys = list(pool.map(reserve, range(30)))
            self.assertEqual(sum(key is not None for key in keys), 5)
            self.assertEqual(ledger.summary()["global_committed_micro_usd"], 400000)

    def test_existing_database_cap_cannot_be_raised(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "ledger.sqlite"
            BudgetLedger(db_path)
            with self.assertRaises(BudgetError):
                BudgetLedger(db_path, cap_micro_usd=800000)

    def test_bad_or_out_of_bounds_usage_keeps_full_reservation(self):
        cases = [
            {"input_tokens": 1000, "output_tokens": 6001},
            {"input_tokens": 1001, "output_tokens": 50},
            {"input_tokens": 1000, "output_tokens": True},
            {"input_tokens": 1000, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 1001}},
            {"input_tokens": 1000, "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 51}},
            {"input_tokens": 1000, "output_tokens": 50, "total_tokens": 999},
        ]
        ledger = BudgetLedger(":memory:")
        key = ledger.reserve("run", spec(), 1000)
        before = ledger.summary()["committed_micro_usd"]
        for usage in cases:
            with self.subTest(usage=usage), self.assertRaises(BudgetError):
                ledger.settle(key, usage)
            self.assertEqual(ledger.summary()["committed_micro_usd"], before)
            self.assertEqual(ledger.reservation(key)["status"], "reserved")

    def test_month_mode_with_injected_clock_resets_budget(self):
        current_time = datetime(2026, 10, 15, 10, 0, tzinfo=UTC)
        ledger = BudgetLedger(":memory:", period="month", clock=lambda: current_time)
        for number in range(5):
            ledger.reserve(f"run-{number}", spec(str(number)), 8000)
        self.assertEqual(ledger.summary()["committed_micro_usd"], 400000)
        self.assertEqual(ledger.summary()["global_committed_micro_usd"], 400000)
        with self.assertRaises(BudgetExceeded) as cm:
            ledger.reserve("another-run", spec("extra"), 0)
        self.assertEqual(str(cm.exception), "Service monthly budget would be exceeded")

        # Advance to the next month
        current_time = datetime(2026, 11, 1, 0, 0, tzinfo=UTC)
        self.assertEqual(ledger.summary()["global_committed_micro_usd"], 0)
        key = ledger.reserve("run-nov", spec("nov-0"), 8000)
        self.assertIsNotNone(key)
        self.assertEqual(ledger.summary()["global_committed_micro_usd"], 80000)

    def test_month_mode_reopen_with_different_cap_updates_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "ledger.sqlite"
            ledger1 = BudgetLedger(db_path, cap_micro_usd=400000, period="month")
            self.assertEqual(ledger1.cap_micro_usd, 400000)
            ledger2 = BudgetLedger(db_path, cap_micro_usd=800000, period="month")
            self.assertEqual(ledger2.cap_micro_usd, 800000)
            self.assertEqual(ledger2.summary()["cap_micro_usd"], 800000)

    def test_migration_and_legacy_rows_handling(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "legacy_ledger.sqlite"
            with sqlite3.connect(db_path) as conn:
                conn.execute("CREATE TABLE budget_meta (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
                conn.execute("INSERT INTO budget_meta VALUES ('cap_micro_usd', 400000)")
                conn.execute("""CREATE TABLE budget_reservations (
                    reservation_key TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                    request_key TEXT NOT NULL, input_hash TEXT NOT NULL,
                    route_json TEXT NOT NULL, input_tokens INTEGER NOT NULL,
                    reserved_micro_usd INTEGER NOT NULL, cost_micro_usd INTEGER,
                    pricing_exact INTEGER NOT NULL DEFAULT 0,
                    cost_basis TEXT, status TEXT NOT NULL, usage_json TEXT,
                    UNIQUE(run_id, request_key))""")
                conn.execute("""INSERT INTO budget_reservations
                    (reservation_key, run_id, request_key, input_hash, route_json, input_tokens, reserved_micro_usd, status)
                    VALUES ('old-key', 'old-run', 'old-req', 'hash', '{}', 8000, 400000, 'reserved')""")

            # Month mode migrates schema: old row has NULL reserved_at, so ignored in month mode
            month_ledger = BudgetLedger(db_path, period="month")
            self.assertEqual(month_ledger.summary()["global_committed_micro_usd"], 0)
            # Reserving in month mode succeeds because old row is ignored
            key = month_ledger.reserve("new-run", spec("new-req"), 8000)
            self.assertIsNotNone(key)
            self.assertEqual(month_ledger.summary()["global_committed_micro_usd"], 80000)

            # Total mode counts all rows including NULL reserved_at
            total_ledger = BudgetLedger(db_path, period="total")
            self.assertEqual(total_ledger.summary()["global_committed_micro_usd"], 480000)
            with self.assertRaises(BudgetExceeded) as cm:
                total_ledger.reserve("fail-run", spec("fail-req"), 0)
            self.assertEqual(str(cm.exception), "Experiment budget would be exceeded")

            # Total mode still raises on cap mismatch
            with self.assertRaises(BudgetError):
                BudgetLedger(db_path, cap_micro_usd=900000, period="total")

    def test_invalid_period_raises_budget_error(self):
        with self.assertRaises(BudgetError):
            BudgetLedger(":memory:", period="year")


if __name__ == "__main__":
    unittest.main()
