from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Protocol


class WorkOrderRepository(Protocol):
    def create_or_get_idempotent(self, work_order: dict[str, Any]) -> tuple[dict[str, Any], bool]: ...
    def list_work_orders(
        self,
        asset_id: str | None = None,
        status: str | None = None,
        decision_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]: ...
    def approve_by_decision(self, decision_id: str, approved_by: str) -> dict[str, Any] | None: ...
    def reject_by_decision(
        self, decision_id: str, rejected_by: str, reason: str
    ) -> dict[str, Any] | None: ...


class InMemoryWorkOrderRepository:
    def __init__(self) -> None:
        self._by_id: dict[str, dict[str, Any]] = {}
        self._by_idempotency: dict[str, str] = {}
        self._by_decision: dict[str, str] = {}

    def create_or_get_idempotent(self, work_order: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        key = work_order["idempotency_key"]
        if key in self._by_idempotency:
            return self._by_id[self._by_idempotency[key]], False

        # Mirror DB security trigger in-memory as well
        if work_order["created_by_actor"] == "AGENT" and work_order["status"] != "PENDING_APPROVAL":
            raise PermissionError(
                "Security policy violation: AGENT can only create WorkOrders in PENDING_APPROVAL."
            )

        record = dict(work_order)
        record.setdefault("qss_external_id", f"QSS-WO-{record['work_order_id'][:8].upper()}")
        self._by_id[record["work_order_id"]] = record
        self._by_idempotency[key] = record["work_order_id"]
        self._by_decision[record["decision_id"]] = record["work_order_id"]
        return record, True

    def list_work_orders(
        self,
        asset_id: str | None = None,
        status: str | None = None,
        decision_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        items = list(self._by_id.values())
        if asset_id:
            items = [w for w in items if w["asset_id"] == asset_id]
        if status:
            items = [w for w in items if w["status"] == status]
        if decision_id:
            items = [w for w in items if w["decision_id"] == decision_id]
        return items[:limit]

    def approve_by_decision(self, decision_id: str, approved_by: str) -> dict[str, Any] | None:
        wo_id = self._by_decision.get(decision_id)
        if not wo_id:
            return None
        wo = self._by_id[wo_id]
        if wo["status"] != "PENDING_APPROVAL":
            raise ValueError(f"WorkOrder is in status '{wo['status']}', expected PENDING_APPROVAL.")
        wo["status"] = "APPROVED"
        wo["approved_by"] = approved_by
        wo["approved_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        wo["rejection_reason"] = None
        return wo

    def reject_by_decision(
        self, decision_id: str, rejected_by: str, reason: str
    ) -> dict[str, Any] | None:
        wo_id = self._by_decision.get(decision_id)
        if not wo_id:
            return None
        wo = self._by_id[wo_id]
        if wo["status"] != "PENDING_APPROVAL":
            raise ValueError(f"WorkOrder is in status '{wo['status']}', expected PENDING_APPROVAL.")
        wo["status"] = "REJECTED"
        wo["approved_by"] = rejected_by
        wo["approved_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        wo["rejection_reason"] = reason
        return wo


class PostgresWorkOrderRepository:
    """Persists WorkOrders in Postgres with DB-enforced PENDING_APPROVAL trigger & idempotency."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.database_url, row_factory=dict_row)

    def create_or_get_idempotent(self, work_order: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        qss_ext_id = work_order.get("qss_external_id") or f"QSS-WO-{work_order['work_order_id'][:8].upper()}"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        '1.0.0' AS schema_version, work_order_id::text, qss_external_id,
                        idempotency_key, asset_id::text, alarm_id::text, decision_id::text,
                        status, created_by_actor, priority, title, description,
                        failure_mode_code, requires_shutdown, spare_parts, scheduled_window,
                        approved_by, approved_at::text, rejection_reason, created_at::text
                    FROM work_orders
                    WHERE idempotency_key = %(idempotency_key)s
                    """,
                    {"idempotency_key": work_order["idempotency_key"]},
                )
                existing = cur.fetchone()
                if existing:
                    return dict(existing), False

                cur.execute(
                    """
                    INSERT INTO work_orders (
                        work_order_id, qss_external_id, idempotency_key, asset_id, alarm_id,
                        decision_id, status, created_by_actor, priority, title, description,
                        failure_mode_code, requires_shutdown, spare_parts, scheduled_window,
                        created_at
                    ) VALUES (
                        %(work_order_id)s, %(qss_external_id)s, %(idempotency_key)s, %(asset_id)s,
                        %(alarm_id)s, %(decision_id)s, %(status)s, %(created_by_actor)s,
                        %(priority)s, %(title)s, %(description)s, %(failure_mode_code)s,
                        %(requires_shutdown)s, %(spare_parts)s::jsonb, %(scheduled_window)s::jsonb,
                        %(created_at)s
                    )
                    RETURNING
                        '1.0.0' AS schema_version, work_order_id::text, qss_external_id,
                        idempotency_key, asset_id::text, alarm_id::text, decision_id::text,
                        status, created_by_actor, priority, title, description,
                        failure_mode_code, requires_shutdown, spare_parts, scheduled_window,
                        approved_by, approved_at::text, rejection_reason, created_at::text
                    """,
                    {
                        "work_order_id": work_order["work_order_id"],
                        "qss_external_id": qss_ext_id,
                        "idempotency_key": work_order["idempotency_key"],
                        "asset_id": work_order["asset_id"],
                        "alarm_id": work_order["alarm_id"],
                        "decision_id": work_order["decision_id"],
                        "status": work_order["status"],
                        "created_by_actor": work_order["created_by_actor"],
                        "priority": work_order["priority"],
                        "title": work_order["title"],
                        "description": work_order["description"],
                        "failure_mode_code": work_order["failure_mode_code"],
                        "requires_shutdown": work_order["requires_shutdown"],
                        "spare_parts": json.dumps(work_order.get("spare_parts", [])),
                        "scheduled_window": json.dumps(work_order.get("scheduled_window")),
                        "created_at": work_order["created_at"],
                    },
                )
                row = cur.fetchone()
            conn.commit()
        return dict(row), True

    def list_work_orders(
        self,
        asset_id: str | None = None,
        status: str | None = None,
        decision_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: dict[str, Any] = {"limit": limit}
        if asset_id:
            clauses.append("asset_id = %(asset_id)s")
            params["asset_id"] = asset_id
        if status:
            clauses.append("status = %(status)s")
            params["status"] = status
        if decision_id:
            clauses.append("decision_id = %(decision_id)s")
            params["decision_id"] = decision_id
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT
                '1.0.0' AS schema_version, work_order_id::text, qss_external_id,
                idempotency_key, asset_id::text, alarm_id::text, decision_id::text,
                status, created_by_actor, priority, title, description,
                failure_mode_code, requires_shutdown, spare_parts, scheduled_window,
                approved_by, approved_at::text, rejection_reason, created_at::text
            FROM work_orders
            {where}
            ORDER BY created_at DESC
            LIMIT %(limit)s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        return [dict(r) for r in rows]

    def approve_by_decision(self, decision_id: str, approved_by: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE work_orders
                    SET status = 'APPROVED',
                        approved_by = %(approved_by)s,
                        approved_at = NOW(),
                        rejection_reason = NULL,
                        updated_at = NOW()
                    WHERE decision_id = %(decision_id)s
                      AND status = 'PENDING_APPROVAL'
                    RETURNING
                        '1.0.0' AS schema_version, work_order_id::text, qss_external_id,
                        idempotency_key, asset_id::text, alarm_id::text, decision_id::text,
                        status, created_by_actor, priority, title, description,
                        failure_mode_code, requires_shutdown, spare_parts, scheduled_window,
                        approved_by, approved_at::text, rejection_reason, created_at::text
                    """,
                    {"decision_id": decision_id, "approved_by": approved_by},
                )
                row = cur.fetchone()
            conn.commit()
        return dict(row) if row else None

    def reject_by_decision(
        self, decision_id: str, rejected_by: str, reason: str
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE work_orders
                    SET status = 'REJECTED',
                        approved_by = %(rejected_by)s,
                        approved_at = NOW(),
                        rejection_reason = %(reason)s,
                        updated_at = NOW()
                    WHERE decision_id = %(decision_id)s
                      AND status = 'PENDING_APPROVAL'
                    RETURNING
                        '1.0.0' AS schema_version, work_order_id::text, qss_external_id,
                        idempotency_key, asset_id::text, alarm_id::text, decision_id::text,
                        status, created_by_actor, priority, title, description,
                        failure_mode_code, requires_shutdown, spare_parts, scheduled_window,
                        approved_by, approved_at::text, rejection_reason, created_at::text
                    """,
                    {"decision_id": decision_id, "rejected_by": rejected_by, "reason": reason},
                )
                row = cur.fetchone()
            conn.commit()
        return dict(row) if row else None


def build_repository() -> WorkOrderRepository:
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return PostgresWorkOrderRepository(database_url)
    return InMemoryWorkOrderRepository()
