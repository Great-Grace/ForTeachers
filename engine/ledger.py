"""Atomic experiment budget reservations in integer millionths of a US dollar."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Literal

from contracts import CallSpec, canonical_json

PRICE_VERSION = "openai-standard-2026-10-13"
ANTHROPIC_PRICE_VERSION = "anthropic-standard-2026-10-21"
# Experiments only (routing.CLAUDE_MODELS, FORTEACHERS_CLAUDE_ROUTES): DeepSeek V4.1-Flash at its peak-hour rates
# (off-peak is half), checked 2026-10-18 (deepseek_provider.PRICE). It has no cache-write price: a write bills as input.
DEEPSEEK_PRICE_VERSION = "deepseek-peak-2026-10-18"
# GLM-5.3-Flash at OpenGateway's list rate (catalog GET /v1/models, 2026-11-21; no cache price listed, so a cached read
# is priced as input).
GLM_PRICE_VERSION = "zai-list-2026-11-21"
PRICE_VERSIONS = {"openai": PRICE_VERSION, "anthropic": ANTHROPIC_PRICE_VERSION, "deepseek": DEEPSEEK_PRICE_VERSION,
                  "zai": GLM_PRICE_VERSION}
# USD per million tokens equals micro-USD per token. Anthropic rates from platform.claude.com/docs/en/about-claude/pricing
# (2026-10-21): 5-minute cache writes; Haiku 5.5 is priced for prompts up to 100K tokens, which every route stays under.
PRICES = {
    "gpt-6-luna": {"input": Decimal("0.10"), "cached": Decimal("0.01"), "write": Decimal("0.125"), "output": Decimal("0.50")},
    "gpt-6.1-sol": {"input": Decimal("2.00"), "cached": Decimal("0.10"), "write": Decimal("2.50"), "output": Decimal("10.00")},
    "claude-sonnet-5-5": {"input": Decimal("2.00"), "cached": Decimal("0.10"), "write": Decimal("2.50"), "output": Decimal("10.00")},
    "claude-haiku-5-5": {"input": Decimal("0.10"), "cached": Decimal("0.01"), "write": Decimal("0.125"), "output": Decimal("0.50")},
    "claude-opus-5-5": {"input": Decimal("4.00"), "cached": Decimal("0.20"), "write": Decimal("5.00"), "output": Decimal("20.00")},
    "deepseek-flash": {"input": Decimal("0.30"), "cached": Decimal("0.006"), "write": Decimal("0.30"), "output": Decimal("1.20")},
    "glm-flash": {"input": Decimal("0.15"), "cached": Decimal("0.15"), "write": Decimal("0.15"), "output": Decimal("0.50")},
}


class BudgetError(ValueError):
    code = "budget_error"


class BudgetExceeded(BudgetError):
    code = "budget_exceeded"


def token_count(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BudgetError(f"Invalid {name}")
    return value


def ceil_micro(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def price_usage(model: str, usage: dict) -> dict:
    """Missing cache data is an upper bound, never an exact billing claim."""
    if not isinstance(usage, dict):
        raise BudgetError("Invalid usage")
    rates = PRICES[model]
    inputs = token_count(usage.get("input_tokens"), "usage input tokens")
    outputs = token_count(usage.get("output_tokens"), "usage output tokens")
    details = usage.get("input_tokens_details")
    if details is not None and not isinstance(details, dict):
        raise BudgetError("Invalid input token details")
    details = details or {}
    cached_present = "cached_tokens" in details
    write_present = "cache_write_tokens" in details
    cached = token_count(details.get("cached_tokens", 0), "cached tokens")
    writes = token_count(details.get("cache_write_tokens", 0), "cache write tokens")
    if cached + writes > inputs:
        raise BudgetError("Cache breakdown exceeds input tokens")
    output_details = usage.get("output_tokens_details")
    if output_details is not None:
        if not isinstance(output_details, dict):
            raise BudgetError("Invalid output token details")
        reasoning = token_count(output_details.get("reasoning_tokens", 0), "reasoning tokens")
        if reasoning > outputs:
            raise BudgetError("Reasoning tokens exceed output tokens")
    if "total_tokens" in usage and token_count(usage["total_tokens"], "total tokens") != inputs + outputs:
        raise BudgetError("Token totals disagree")
    normal = inputs - cached - writes
    exact = cached_present and write_present
    # Cache writes replace the normal input rate for those tokens; they are not
    # added on top of the input price. Reasoning is already part of outputs.
    normal_rate = rates["input"] if write_present else max(rates["input"], rates["write"])
    cost = ceil_micro(cached * rates["cached"] + writes * rates["write"] + normal * normal_rate + outputs * rates["output"])
    return {"cost_micro_usd": cost, "pricing_exact": exact,
            "cost_basis": "reported_cache_breakdown" if exact else "conservative_missing_cache_details"}


class BudgetLedger:
    def __init__(
        self,
        db_path,
        cap_micro_usd: int = 400000,
        *,
        period: Literal["total", "month"] = "total",
        clock: Callable[[], datetime] | None = None,
    ):
        if period not in ("total", "month"):
            raise BudgetError(f"Invalid budget period: {period!r}")
        self.cap_micro_usd = token_count(cap_micro_usd, "budget cap")
        self.period: Literal["total", "month"] = period
        self._clock: Callable[[], datetime] = clock if clock is not None else (lambda: datetime.now(UTC))
        self._anchor = None
        if str(db_path) == ":memory:":
            self.db_path = f"file:budget-{uuid.uuid4().hex}?mode=memory&cache=shared"
            self._uri = True
            self._anchor = self._connect()
        else:
            path = Path(db_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path)
            self._uri = False
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS budget_meta (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
            if self.period == "month":
                db.execute("INSERT OR REPLACE INTO budget_meta VALUES ('cap_micro_usd', ?)", (self.cap_micro_usd,))
                db.execute("INSERT OR REPLACE INTO budget_meta VALUES ('period', ?)", (self.period,))
            else:
                db.execute("INSERT OR IGNORE INTO budget_meta VALUES ('cap_micro_usd', ?)", (self.cap_micro_usd,))
                saved_cap = db.execute("SELECT value FROM budget_meta WHERE name='cap_micro_usd'").fetchone()[0]
                if saved_cap != self.cap_micro_usd:
                    raise BudgetError("Budget cap differs from the existing ledger")
            db.execute("""CREATE TABLE IF NOT EXISTS budget_reservations (
                reservation_key TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                request_key TEXT NOT NULL, input_hash TEXT NOT NULL,
                route_json TEXT NOT NULL, input_tokens INTEGER NOT NULL,
                reserved_micro_usd INTEGER NOT NULL, cost_micro_usd INTEGER,
                pricing_exact INTEGER NOT NULL DEFAULT 0,
                cost_basis TEXT, status TEXT NOT NULL, usage_json TEXT,
                reserved_at TEXT,
                UNIQUE(run_id, request_key))""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(budget_reservations)").fetchall()}
            if "reserved_at" not in columns:
                db.execute("ALTER TABLE budget_reservations ADD COLUMN reserved_at TEXT")

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=30, isolation_level=None, uri=self._uri)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        return db

    @contextmanager
    def _transaction(self):
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is not None:
            return now.astimezone(UTC)
        return now.replace(tzinfo=UTC)

    def _month_start_iso(self) -> str:
        now = self._now()
        return datetime(now.year, now.month, 1, tzinfo=UTC).isoformat()

    def reserve(self, run_id: str, spec: CallSpec, input_tokens: int) -> str:
        inputs = token_count(input_tokens, "input tokens")
        route = spec.route
        if not run_id or not isinstance(run_id, str) or not spec.request_key:
            raise BudgetError("Run and request keys are required")
        if (spec.stage != route.stage or route.provider not in PRICE_VERSIONS
                or route.price_version != PRICE_VERSIONS[route.provider] or route.model not in PRICES):
            raise BudgetError("Unsupported budget route")
        max_inputs = token_count(route.max_input_tokens, "input limit")
        max_outputs = token_count(route.max_output_tokens, "output limit")
        if max_inputs > 272000 or not max_inputs or not max_outputs:
            raise BudgetError("Unsupported token limits")
        if inputs > max_inputs:
            raise BudgetError("Input token limit exceeded")
        rates = PRICES[route.model]
        reserve = ceil_micro(inputs * max(rates["input"], rates["write"]) + max_outputs * rates["output"])
        route_json = canonical_json(asdict(route))
        with self._transaction() as db:
            old = db.execute("SELECT * FROM budget_reservations WHERE run_id=? AND request_key=?", (run_id, spec.request_key)).fetchone()
            if old:
                if old["input_hash"] != spec.input_hash or old["route_json"] != route_json or old["input_tokens"] != inputs:
                    raise BudgetError("Idempotency key belongs to a different call")
                # Reusing a reservation is not evidence that dispatch completed.
                return old["reservation_key"]
            if self.period == "month":
                committed = db.execute(
                    "SELECT COALESCE(SUM(COALESCE(cost_micro_usd,reserved_micro_usd)),0) FROM budget_reservations WHERE reserved_at >= ?",
                    (self._month_start_iso(),),
                ).fetchone()[0]
                if committed + reserve > self.cap_micro_usd:
                    raise BudgetExceeded("Service monthly budget would be exceeded")
            else:
                committed = db.execute("SELECT COALESCE(SUM(COALESCE(cost_micro_usd,reserved_micro_usd)),0) FROM budget_reservations").fetchone()[0]
                if committed + reserve > self.cap_micro_usd:
                    raise BudgetExceeded("Experiment budget would be exceeded")
            key = uuid.uuid4().hex
            db.execute("""INSERT INTO budget_reservations
                (reservation_key,run_id,request_key,input_hash,route_json,input_tokens,reserved_micro_usd,status,reserved_at)
                VALUES (?,?,?,?,?,?,?,'reserved',?)""", (key, run_id, spec.request_key, spec.input_hash, route_json, inputs, reserve, self._now().isoformat()))
            return key

    def settle(self, key: str, usage: dict | None) -> dict:
        if usage is None:
            return self.retain_unknown(key)
        with self._transaction() as db:
            row = self._row(db, key)
            usage_json = canonical_json(usage)
            if row["status"] == "settled":
                if row["usage_json"] != usage_json:
                    raise BudgetError("Reservation already settled with different usage")
                return self._record(row)
            route = json.loads(row["route_json"])
            priced = price_usage(route["model"], usage)
            if usage["input_tokens"] > row["input_tokens"] or usage["output_tokens"] > route["max_output_tokens"]:
                raise BudgetError("Reported usage exceeds the reserved token limits")
            if priced["cost_micro_usd"] > row["reserved_micro_usd"]:
                raise BudgetError("Reported cost exceeds reservation")
            db.execute("""UPDATE budget_reservations SET status='settled', cost_micro_usd=?,
                pricing_exact=?,cost_basis=?,usage_json=? WHERE reservation_key=?""",
                (priced["cost_micro_usd"], int(priced["pricing_exact"]), priced["cost_basis"], usage_json, key))
            return self._record(self._row(db, key))

    def release(self, key: str) -> dict:
        """Settle at zero a call the provider refused before running it: nothing was generated or charged."""
        with self._transaction() as db:
            row = self._row(db, key)
            if row["status"] != "settled":
                db.execute("""UPDATE budget_reservations SET status='settled', cost_micro_usd=0, pricing_exact=1,
                    cost_basis='refused', usage_json=? WHERE reservation_key=?""",
                    (canonical_json({"input_tokens": 0, "output_tokens": 0}), key))
            return self._record(self._row(db, key))

    def retain_unknown(self, key: str) -> dict:
        with self._transaction() as db:
            row = self._row(db, key)
            if row["status"] != "settled":
                db.execute("UPDATE budget_reservations SET status='unknown',cost_basis='usage_unknown' WHERE reservation_key=?", (key,))
            return self._record(self._row(db, key))

    @staticmethod
    def _row(db, key):
        row = db.execute("SELECT * FROM budget_reservations WHERE reservation_key=?", (key,)).fetchone()
        if row is None:
            raise BudgetError("Unknown reservation key")
        return row

    @staticmethod
    def _record(row) -> dict:
        result = dict(row)
        result["route"] = json.loads(result.pop("route_json"))
        result["usage"] = json.loads(result.pop("usage_json")) if row["usage_json"] is not None else None
        result["pricing_exact"] = bool(result["pricing_exact"])
        return result

    def reservation(self, key: str) -> dict:
        with self._transaction() as db:
            return self._record(self._row(db, key))

    def summary(self, run_id: str | None = None) -> dict:
        with self._transaction() as db:
            if self.period == "month":
                global_committed = db.execute(
                    "SELECT COALESCE(SUM(COALESCE(cost_micro_usd,reserved_micro_usd)),0) FROM budget_reservations WHERE reserved_at >= ?",
                    (self._month_start_iso(),),
                ).fetchone()[0]
            else:
                global_committed = db.execute("SELECT COALESCE(SUM(COALESCE(cost_micro_usd,reserved_micro_usd)),0) FROM budget_reservations").fetchone()[0]
            query = "SELECT * FROM budget_reservations"
            params = ()
            if run_id is not None:
                query += " WHERE run_id=?"
                params = (run_id,)
            rows = db.execute(query + " ORDER BY rowid", params).fetchall()
        exact = sum(r["cost_micro_usd"] for r in rows if r["status"] == "settled" and r["pricing_exact"])
        conservative = sum(r["cost_micro_usd"] for r in rows if r["status"] == "settled" and not r["pricing_exact"])
        reserved = sum(r["reserved_micro_usd"] for r in rows if r["status"] != "settled")
        return {"currency": "USD", "price_version": PRICE_VERSION, "cap_micro_usd": self.cap_micro_usd,
                "actual_micro_usd": exact, "conservative_micro_usd": conservative,
                "reserved_micro_usd": reserved, "committed_micro_usd": exact + conservative + reserved,
                "global_committed_micro_usd": global_committed,
                "remaining_micro_usd": self.cap_micro_usd - global_committed,
                "usage_unknown": any(r["status"] != "settled" for r in rows),
                "pricing_exact": all(r["status"] == "settled" and r["pricing_exact"] for r in rows),
                "calls": [self._record(r) for r in rows]}
