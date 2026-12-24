"""Workspace plans, AI credits, processing-cost metering, and financial reports.

This module is a local-first billing ledger. It never charges a payment method:
paid plans are request-only until an operator configures a real payment provider.
All monetary values are estimates in USD and are stored as integer micro-dollars.
"""

from __future__ import annotations

import math
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

PLANS = {
    "free": {
        "name": "Free",
        "monthly_ai_credits": 100,
        "max_projects": 3,
        "max_members": 3,
        "monthly_render_minutes": 60,
        "price_minor": None,
        "features": ["Core project workflow", "Basic exports", "100 AI credits/month"],
    },
    "pro": {
        "name": "Professional",
        "monthly_ai_credits": 1000,
        "max_projects": 25,
        "max_members": 5,
        "monthly_render_minutes": 600,
        "price_minor": None,
        "features": [
            "Advanced AI allowance",
            "25 projects",
            "600 render minutes/month",
        ],
    },
    "team": {
        "name": "Team",
        "monthly_ai_credits": 5000,
        "max_projects": 100,
        "max_members": 10,
        "monthly_render_minutes": 3000,
        "price_minor": None,
        "features": ["Shared workspace", "Up to 10 members", "5,000 AI credits/month"],
    },
}


class EconomyError(ValueError):
    """Invalid plan, quota, credit, or financial-ledger operation."""


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _month(value: datetime | None = None) -> str:
    now = value or _now()
    return f"{now.year:04d}-{now.month:02d}"


def _money_micros(value: float) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EconomyError("cost must be a finite non-negative number")
    if not math.isfinite(value) or value < 0:
        raise EconomyError("cost must be a finite non-negative number")
    return round(value * 1_000_000)


class EconomyStore:
    """Transactional workspace plan and metering store."""

    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS workspace_plans (
                    workspace_id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL CHECK(plan_id IN ('free','pro','team')),
                    status TEXT NOT NULL CHECK(status IN ('active','pending')),
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plan_requests (
                    request_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    requested_plan TEXT NOT NULL CHECK(
                        requested_plan IN ('pro','team')
                    ),
                    requested_by TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(
                        status IN ('pending','approved','rejected')
                    ),
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_plan_requests_workspace
                    ON plan_requests(workspace_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS economy_events (
                    event_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    event_type TEXT NOT NULL CHECK(event_type IN
                        ('ai_credit','processing')),
                    category TEXT NOT NULL,
                    quantity INTEGER NOT NULL CHECK(quantity >= 0),
                    credits INTEGER NOT NULL DEFAULT 0 CHECK(credits >= 0),
                    cost_micros INTEGER NOT NULL DEFAULT 0 CHECK(cost_micros >= 0),
                    status TEXT NOT NULL CHECK(status IN
                        ('reserved','completed','released')),
                    month TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_economy_workspace_month
                    ON economy_events(workspace_id, month, event_type, status);
                """
            )
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _workspace(workspace_id: str) -> str:
        if (
            not isinstance(workspace_id, str)
            or not workspace_id.strip()
            or len(workspace_id) > 128
        ):
            raise EconomyError("invalid workspace identifier")
        return workspace_id.strip()

    def _ensure_plan(self, db: sqlite3.Connection, workspace_id: str) -> sqlite3.Row:
        db.execute(
            "INSERT OR IGNORE INTO workspace_plans VALUES (?, 'free', 'active', ?)",
            (workspace_id, _stamp()),
        )
        return db.execute(
            "SELECT * FROM workspace_plans WHERE workspace_id=?", (workspace_id,)
        ).fetchone()

    def catalog(self) -> list[dict]:
        return [{"plan_id": key, **value} for key, value in PLANS.items()]

    def summary(self, workspace_id: str) -> dict:
        workspace_id = self._workspace(workspace_id)
        month = _month()
        with self._connect() as db:
            stale_before = _stamp(_now() - timedelta(hours=24))
            db.execute(
                """UPDATE economy_events SET status='released',credits=0,updated_at=?
                WHERE workspace_id=? AND status='reserved' AND updated_at<?
                AND event_type IN ('ai_credit','processing')""",
                (_stamp(), workspace_id, stale_before),
            )
            plan = self._ensure_plan(db, workspace_id)
            totals = db.execute(
                """SELECT
                    COALESCE(SUM(CASE WHEN event_type='ai_credit'
                        AND status IN ('reserved','completed')
                        THEN credits ELSE 0 END),0)
                        AS ai_credits_used,
                    COALESCE(SUM(CASE WHEN event_type='processing'
                        AND status='completed' THEN quantity ELSE 0 END),0)
                        AS processing_seconds,
                    COALESCE(
                        SUM(CASE WHEN status='completed' THEN cost_micros ELSE 0 END),0
                    )
                        AS estimated_cost_micros,
                    COALESCE(SUM(CASE WHEN event_type='processing'
                        AND category='render' AND status IN ('reserved','completed')
                        THEN quantity ELSE 0 END),0) AS render_seconds_used
                FROM economy_events WHERE workspace_id=? AND month=?""",
                (workspace_id, month),
            ).fetchone()
            pending = db.execute(
                """SELECT request_id,requested_plan,status,created_at
                FROM plan_requests WHERE workspace_id=? AND status='pending'
                ORDER BY created_at DESC LIMIT 1""",
                (workspace_id,),
            ).fetchone()
        definition = PLANS[plan["plan_id"]]
        used = int(totals["ai_credits_used"])
        return {
            "workspace_id": workspace_id,
            "plan_id": plan["plan_id"],
            "plan_name": definition["name"],
            "status": plan["status"],
            "month": month,
            "limits": {
                "monthly_ai_credits": definition["monthly_ai_credits"],
                "max_projects": definition["max_projects"],
                "max_members": definition["max_members"],
                "monthly_render_minutes": definition["monthly_render_minutes"],
            },
            "usage": {
                "ai_credits_used": used,
                "ai_credits_remaining": max(0, definition["monthly_ai_credits"] - used),
                "processing_seconds": int(totals["processing_seconds"]),
                "render_seconds_used": int(totals["render_seconds_used"]),
                "render_minutes_used": math.ceil(
                    int(totals["render_seconds_used"]) / 60
                ),
                "render_minutes_remaining": max(
                    0,
                    definition["monthly_render_minutes"]
                    - math.ceil(int(totals["render_seconds_used"]) / 60),
                ),
                "estimated_cost_usd": round(
                    int(totals["estimated_cost_micros"]) / 1_000_000, 6
                ),
            },
            "pending_plan_request": dict(pending) if pending else None,
            "paid_plan_activation": "disabled_until_payment_provider_is_configured",
        }

    def request_plan(self, workspace_id: str, plan_id: str, requested_by: str) -> dict:
        workspace_id = self._workspace(workspace_id)
        if plan_id not in {"pro", "team"}:
            raise EconomyError("only Pro or Team plans can be requested")
        if not isinstance(requested_by, str) or not requested_by.strip():
            raise EconomyError("requesting user is required")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._ensure_plan(db, workspace_id)
            existing = db.execute(
                """SELECT request_id,requested_plan,status,created_at
                FROM plan_requests WHERE workspace_id=? AND status='pending'
                ORDER BY created_at DESC LIMIT 1""",
                (workspace_id,),
            ).fetchone()
            if existing:
                if existing["requested_plan"] == plan_id:
                    return dict(existing)
                raise EconomyError("resolve the existing plan request first")
            request_id = str(uuid4())
            created_at = _stamp()
            db.execute(
                """INSERT INTO plan_requests
                (request_id,workspace_id,requested_plan,requested_by,status,created_at)
                VALUES (?,?,?,?,'pending',?)""",
                (request_id, workspace_id, plan_id, requested_by.strip(), created_at),
            )
        return {
            "request_id": request_id,
            "requested_plan": plan_id,
            "status": "pending",
            "created_at": created_at,
        }

    def set_plan(self, workspace_id: str, plan_id: str) -> None:
        """Operator-only assignment hook; API routes must not expose this to users."""
        workspace_id = self._workspace(workspace_id)
        if plan_id not in PLANS:
            raise EconomyError("unknown plan")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO workspace_plans VALUES (?,?, 'active', ?)
                ON CONFLICT(workspace_id) DO UPDATE SET
                    plan_id=excluded.plan_id,status='active',
                    updated_at=excluded.updated_at""",
                (workspace_id, plan_id, _stamp()),
            )
            db.execute(
                """UPDATE plan_requests SET
                    status=CASE WHEN requested_plan=? THEN 'approved'
                    ELSE 'rejected' END,
                    resolved_at=?
                WHERE workspace_id=? AND status='pending'""",
                (plan_id, _stamp(), workspace_id),
            )

    def reserve_ai_credits(self, workspace_id: str, estimated_tokens: int) -> str:
        workspace_id = self._workspace(workspace_id)
        if type(estimated_tokens) is not int or estimated_tokens < 1:
            raise EconomyError("estimated_tokens must be a positive integer")
        credits = max(1, math.ceil(estimated_tokens / 1000))
        event_id = str(uuid4())
        month = _month()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            stale_before = _stamp(_now() - timedelta(hours=24))
            db.execute(
                """UPDATE economy_events SET status='released',credits=0,updated_at=?
                WHERE workspace_id=? AND event_type='ai_credit'
                AND status='reserved' AND updated_at<?""",
                (_stamp(), workspace_id, stale_before),
            )
            plan = self._ensure_plan(db, workspace_id)
            allowance = PLANS[plan["plan_id"]]["monthly_ai_credits"]
            row = db.execute(
                """SELECT COALESCE(SUM(credits),0) AS used FROM economy_events
                WHERE workspace_id=? AND month=? AND event_type='ai_credit'
                AND status IN ('reserved','completed')""",
                (workspace_id, month),
            ).fetchone()
            if row["used"] + credits > allowance:
                raise EconomyError("monthly AI credit allowance exceeded")
            now = _stamp()
            db.execute(
                """INSERT INTO economy_events
                (event_id,workspace_id,event_type,category,quantity,credits,cost_micros,
                 status,month,metadata_json,created_at,updated_at)
                VALUES (?,?,'ai_credit','model_tokens',?,?,0,'reserved',?,'{}',?,?)""",
                (event_id, workspace_id, estimated_tokens, credits, month, now, now),
            )
        return event_id

    def settle_ai_credits(
        self,
        event_id: str,
        *,
        actual_tokens: int,
        estimated_cost_usd: float | None = None,
    ) -> dict:
        if type(actual_tokens) is not int or actual_tokens < 0:
            raise EconomyError("actual_tokens must be a non-negative integer")
        cost = (
            _money_micros(estimated_cost_usd) if estimated_cost_usd is not None else 0
        )
        cost_known = estimated_cost_usd is not None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM economy_events WHERE event_id=?", (event_id,)
            ).fetchone()
            if (
                row is None
                or row["status"] != "reserved"
                or row["event_type"] != "ai_credit"
            ):
                raise EconomyError("AI credit reservation is not active")
            actual_credits = min(
                row["credits"], max(1, math.ceil(actual_tokens / 1000))
            )
            db.execute(
                """UPDATE economy_events SET quantity=?,credits=?,cost_micros=?,
                    metadata_json=?,status='completed',updated_at=? WHERE event_id=?""",
                (
                    actual_tokens,
                    actual_credits,
                    cost,
                    '{"cost_known":true}' if cost_known else '{"cost_known":false}',
                    _stamp(),
                    event_id,
                ),
            )
        return {
            "credits_charged": actual_credits,
            "estimated_cost_usd": cost / 1_000_000 if cost_known else None,
        }

    def release_ai_credits(self, event_id: str) -> None:
        with self._connect() as db:
            db.execute(
                """UPDATE economy_events SET status='released',credits=0,updated_at=?
                WHERE event_id=? AND event_type='ai_credit' AND status='reserved'""",
                (_stamp(), event_id),
            )

    def reserve_render_minutes(self, workspace_id: str, seconds: int) -> str:
        """Reserve estimated output duration against the workspace monthly quota."""
        workspace_id = self._workspace(workspace_id)
        if type(seconds) is not int or seconds < 1:
            raise EconomyError("render duration must be a positive integer")
        event_id = str(uuid4())
        month = _month()
        now = _stamp()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            stale_before = _stamp(_now() - timedelta(hours=24))
            db.execute(
                """UPDATE economy_events SET status='released',updated_at=?
                WHERE workspace_id=? AND event_type='processing' AND category='render'
                AND status='reserved' AND updated_at<?""",
                (_stamp(), workspace_id, stale_before),
            )
            plan = self._ensure_plan(db, workspace_id)
            allowance_seconds = (
                PLANS[plan["plan_id"]]["monthly_render_minutes"] * 60
            )
            used = db.execute(
                """SELECT COALESCE(SUM(quantity),0) AS seconds
                FROM economy_events WHERE workspace_id=? AND month=?
                AND event_type='processing' AND category='render'
                AND status IN ('reserved','completed')""",
                (workspace_id, month),
            ).fetchone()["seconds"]
            if int(used) + seconds > allowance_seconds:
                raise EconomyError("monthly render-minute allowance exceeded")
            db.execute(
                """INSERT INTO economy_events
                (event_id,workspace_id,event_type,category,quantity,credits,cost_micros,
                 status,month,metadata_json,created_at,updated_at)
                VALUES (?,?,'processing','render',?,0,0,'reserved',?,'{}',?,?)""",
                (event_id, workspace_id, seconds, month, now, now),
            )
        return event_id

    def complete_render_minutes(self, event_id: str) -> None:
        with self._connect() as db:
            cursor = db.execute(
                """UPDATE economy_events SET status='completed',updated_at=?
                WHERE event_id=? AND event_type='processing' AND category='render'
                AND status='reserved'""",
                (_stamp(), event_id),
            )
            if cursor.rowcount != 1:
                raise EconomyError("render-minute reservation is not active")

    def release_render_minutes(self, event_id: str) -> None:
        with self._connect() as db:
            db.execute(
                """UPDATE economy_events SET status='released',updated_at=?
                WHERE event_id=? AND event_type='processing' AND category='render'
                AND status='reserved'""",
                (_stamp(), event_id),
            )

    def record_processing(
        self, workspace_id: str, *, category: str, seconds: int, cost_usd: float = 0
    ) -> dict:
        workspace_id = self._workspace(workspace_id)
        if not isinstance(category, str) or not category.strip() or len(category) > 80:
            raise EconomyError("processing category is required")
        if type(seconds) is not int or seconds < 0:
            raise EconomyError("processing seconds must be a non-negative integer")
        cost = _money_micros(cost_usd)
        event_id = str(uuid4())
        now = _stamp()
        with self._connect() as db:
            db.execute(
                """INSERT INTO economy_events
                (event_id,workspace_id,event_type,category,quantity,credits,cost_micros,
                 status,month,metadata_json,created_at,updated_at)
                VALUES (?,?,'processing',?,?,0,?,'completed',?,'{}',?,?)""",
                (
                    event_id,
                    workspace_id,
                    category.strip(),
                    seconds,
                    cost,
                    _month(),
                    now,
                    now,
                ),
            )
        return {"event_id": event_id, "category": category.strip(), "seconds": seconds}

    def financial_report(self, workspace_id: str, month: str | None = None) -> dict:
        workspace_id = self._workspace(workspace_id)
        selected_month = month or _month()
        try:
            datetime.strptime(selected_month, "%Y-%m")
        except (TypeError, ValueError) as exc:
            raise EconomyError("month must use YYYY-MM") from exc
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_type,category,COUNT(*) AS events,
                    COALESCE(SUM(quantity),0) AS quantity,
                    COALESCE(SUM(credits),0) AS credits,
                    COALESCE(SUM(cost_micros),0) AS cost_micros,
                    COALESCE(SUM(CASE WHEN metadata_json='{"cost_known":false}'
                        THEN 1 ELSE 0 END),0) AS unpriced_events
                FROM economy_events
                WHERE workspace_id=? AND month=? AND status='completed'
                GROUP BY event_type,category ORDER BY event_type,category""",
                (workspace_id, selected_month),
            ).fetchall()
        entries = [
            {
                "type": row["event_type"],
                "category": row["category"],
                "events": int(row["events"]),
                "quantity": int(row["quantity"]),
                "credits": int(row["credits"]),
                "estimated_cost_usd": round(int(row["cost_micros"]) / 1_000_000, 6),
                "unpriced_events": int(row["unpriced_events"]),
            }
            for row in rows
        ]
        return {
            "workspace_id": workspace_id,
            "month": selected_month,
            "currency": "USD",
            "cost_basis": (
                "operator-supplied estimates; not invoices or payment records"
            ),
            "entries": entries,
            "cost_complete": sum(item["unpriced_events"] for item in entries) == 0,
            "unpriced_events": sum(item["unpriced_events"] for item in entries),
            "total_estimated_cost_usd": round(
                sum(item["estimated_cost_usd"] for item in entries), 6
            ),
        }
