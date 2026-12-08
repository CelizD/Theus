from __future__ import annotations

import json
import os
from typing import Any, Protocol


class AuditRepository(Protocol):
    def append_decision(self, decision: dict[str, Any], outcome: dict[str, Any]) -> dict[str, Any]: ...
    def list_decisions(
        self,
        alarm_id: str | None = None,
        asset_id: str | None = None,
        validation_status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]: ...
    def get_decision(self, decision_id: str) -> dict[str, Any] | None: ...
    def append_shadow_comparison(self, comparison: dict[str, Any]) -> dict[str, Any]: ...
    def list_shadow_comparisons(self, risk_tier: str | None = None) -> list[dict[str, Any]]: ...


class InMemoryAuditRepository:
    """Append-only in-memory repository used for unit tests when Postgres is not attached."""

    def __init__(self) -> None:
        self._records: dict[str, dict[str, Any]] = {}
        self._shadow_comparisons: list[dict[str, Any]] = []

    def append_decision(self, decision: dict[str, Any], outcome: dict[str, Any]) -> dict[str, Any]:
        decision_id = decision["decision_id"]
        if decision_id in self._records:
            raise ValueError(f"Decision {decision_id} already exists (append-only log).")
        record = {
            "decision_id": decision_id,
            "schema_version": decision["schema_version"],
            "run_id": decision["run_id"],
            "alarm_id": decision["alarm_id"],
            "asset_id": decision["asset_id"],
            "asset_criticality": decision["asset_criticality"],
            "mode": decision["mode"],
            "autonomy_level": decision["autonomy_level"],
            "agent_name": decision["agent_name"],
            "failure_mode_code": decision["diagnosis"]["failure_mode_code"],
            "confidence": decision["confidence"],
            "requires_shutdown": decision["requires_shutdown"],
            "schema_ok": outcome["schema_ok"],
            "validation_status": outcome["validation_status"],
            "validation_errors": outcome["violations"],
            "payload": decision,
            "created_at": decision["created_at"],
        }
        self._records[decision_id] = record
        return record

    def list_decisions(
        self,
        alarm_id: str | None = None,
        asset_id: str | None = None,
        validation_status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        results = list(self._records.values())
        if alarm_id:
            results = [r for r in results if r["alarm_id"] == alarm_id]
        if asset_id:
            results = [r for r in results if r["asset_id"] == asset_id]
        if validation_status:
            results = [r for r in results if r["validation_status"] == validation_status]
        return results[:limit]

    def get_decision(self, decision_id: str) -> dict[str, Any] | None:
        return self._records.get(decision_id)

    def append_shadow_comparison(self, comparison: dict[str, Any]) -> dict[str, Any]:
        self._shadow_comparisons.append(dict(comparison))
        return dict(comparison)

    def list_shadow_comparisons(self, risk_tier: str | None = None) -> list[dict[str, Any]]:
        if risk_tier:
            return [c for c in self._shadow_comparisons if c["risk_tier"] == risk_tier]
        return list(self._shadow_comparisons)


class PostgresAuditRepository:
    """Append-only Postgres repository backed by the immutable agent_decisions table."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.database_url, row_factory=dict_row)

    def append_decision(self, decision: dict[str, Any], outcome: dict[str, Any]) -> dict[str, Any]:
        sql = """
            INSERT INTO agent_decisions (
                decision_id, schema_version, run_id, alarm_id, asset_id,
                asset_criticality, mode, autonomy_level, agent_name,
                failure_mode_code, confidence, requires_shutdown,
                schema_ok, validation_status, validation_errors, payload, created_at
            ) VALUES (
                %(decision_id)s, %(schema_version)s, %(run_id)s, %(alarm_id)s, %(asset_id)s,
                %(asset_criticality)s, %(mode)s, %(autonomy_level)s, %(agent_name)s,
                %(failure_mode_code)s, %(confidence)s, %(requires_shutdown)s,
                %(schema_ok)s, %(validation_status)s, %(validation_errors)s::jsonb,
                %(payload)s::jsonb, %(created_at)s
            )
            RETURNING
                decision_id::text, schema_version, run_id::text, alarm_id::text, asset_id::text,
                asset_criticality, mode, autonomy_level, agent_name,
                failure_mode_code, confidence::float, requires_shutdown,
                schema_ok, validation_status, validation_errors, payload, created_at::text
        """
        params = {
            "decision_id": decision["decision_id"],
            "schema_version": decision["schema_version"],
            "run_id": decision["run_id"],
            "alarm_id": decision["alarm_id"],
            "asset_id": decision["asset_id"],
            "asset_criticality": decision["asset_criticality"],
            "mode": decision["mode"],
            "autonomy_level": decision["autonomy_level"],
            "agent_name": decision["agent_name"],
            "failure_mode_code": decision["diagnosis"]["failure_mode_code"],
            "confidence": decision["confidence"],
            "requires_shutdown": decision["requires_shutdown"],
            "schema_ok": outcome["schema_ok"],
            "validation_status": outcome["validation_status"],
            "validation_errors": json.dumps(outcome["violations"]),
            "payload": json.dumps(decision),
            "created_at": decision["created_at"],
        }
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
            conn.commit()
        return dict(row)

    def list_decisions(
        self,
        alarm_id: str | None = None,
        asset_id: str | None = None,
        validation_status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: dict[str, Any] = {"limit": limit}
        if alarm_id:
            clauses.append("alarm_id = %(alarm_id)s")
            params["alarm_id"] = alarm_id
        if asset_id:
            clauses.append("asset_id = %(asset_id)s")
            params["asset_id"] = asset_id
        if validation_status:
            clauses.append("validation_status = %(validation_status)s")
            params["validation_status"] = validation_status

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT
                decision_id::text, schema_version, run_id::text, alarm_id::text, asset_id::text,
                asset_criticality, mode, autonomy_level, agent_name,
                failure_mode_code, confidence::float, requires_shutdown,
                schema_ok, validation_status, validation_errors, payload, created_at::text
            FROM agent_decisions
            {where}
            ORDER BY created_at DESC
            LIMIT %(limit)s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        return [dict(r) for r in rows]

    def get_decision(self, decision_id: str) -> dict[str, Any] | None:
        sql = """
            SELECT
                decision_id::text, schema_version, run_id::text, alarm_id::text, asset_id::text,
                asset_criticality, mode, autonomy_level, agent_name,
                failure_mode_code, confidence::float, requires_shutdown,
                schema_ok, validation_status, validation_errors, payload, created_at::text
            FROM agent_decisions
            WHERE decision_id = %(decision_id)s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"decision_id": decision_id})
                row = cur.fetchone()
        return dict(row) if row else None

    def append_shadow_comparison(self, comparison: dict[str, Any]) -> dict[str, Any]:
        sql = """
            INSERT INTO shadow_comparisons (
                comparison_id, decision_id, asset_id, agent_failure_mode, human_failure_mode,
                agent_would_create_wo, human_created_wo, risk_tier, matched, notes, recorded_by
            ) VALUES (
                %(comparison_id)s, %(decision_id)s, %(asset_id)s, %(agent_failure_mode)s,
                %(human_failure_mode)s, %(agent_would_create_wo)s, %(human_created_wo)s,
                %(risk_tier)s, %(matched)s, %(notes)s, %(recorded_by)s
            )
            RETURNING
                comparison_id::text, decision_id::text, asset_id::text,
                agent_failure_mode, human_failure_mode, agent_would_create_wo,
                human_created_wo, risk_tier, matched, notes, recorded_by, created_at::text
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, comparison)
                row = cur.fetchone()
            conn.commit()
        return dict(row)

    def list_shadow_comparisons(self, risk_tier: str | None = None) -> list[dict[str, Any]]:
        where = "WHERE risk_tier = %(risk_tier)s" if risk_tier else ""
        sql = f"""
            SELECT
                comparison_id::text, decision_id::text, asset_id::text,
                agent_failure_mode, human_failure_mode, agent_would_create_wo,
                human_created_wo, risk_tier, matched, notes, recorded_by, created_at::text
            FROM shadow_comparisons
            {where}
            ORDER BY created_at DESC
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"risk_tier": risk_tier} if risk_tier else {})
                rows = cur.fetchall()
        return [dict(r) for r in rows]


def build_repository() -> AuditRepository:
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return PostgresAuditRepository(database_url)
    return InMemoryAuditRepository()
