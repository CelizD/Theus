from __future__ import annotations

import json
import os
from typing import Any, Protocol


class AlarmRepository(Protocol):
    def insert_alarm(self, alarm: dict[str, Any]) -> dict[str, Any]: ...
    def list_alarms(
        self,
        asset_id: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]: ...


class InMemoryAlarmRepository:
    def __init__(self) -> None:
        self._alarms: dict[str, dict[str, Any]] = {}

    def insert_alarm(self, alarm: dict[str, Any]) -> dict[str, Any]:
        alarm_id = alarm["alarm_id"]
        if alarm_id in self._alarms:
            raise ValueError(f"Alarm {alarm_id} already exists.")
        self._alarms[alarm_id] = alarm
        return alarm

    def list_alarms(
        self,
        asset_id: str | None = None,
        status: str | None = None,
        severity: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        results = list(self._alarms.values())
        if asset_id:
            results = [a for a in results if a["asset_id"] == asset_id]
        if status:
            results = [a for a in results if a["status"] == status]
        if severity:
            results = [a for a in results if a["severity"] == severity]
        return results[:limit]


class PostgresAlarmRepository:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.database_url, row_factory=dict_row)

    def insert_alarm(self, alarm: dict[str, Any]) -> dict[str, Any]:
        sql = """
            INSERT INTO alarms (
                alarm_id, asset_id, severity, rule_type, rule_name,
                status, signal_snapshot, triggered_at
            ) VALUES (
                %(alarm_id)s, %(asset_id)s, %(severity)s, %(rule_type)s, %(rule_name)s,
                %(status)s, %(signal_snapshot)s::jsonb, %(triggered_at)s
            )
            RETURNING
                '1.0.0' AS schema_version, alarm_id::text, asset_id::text,
                severity, rule_type, rule_name, status, signal_snapshot,
                triggered_at::text
        """
        params = {
            "alarm_id": alarm["alarm_id"],
            "asset_id": alarm["asset_id"],
            "severity": alarm["severity"],
            "rule_type": alarm["rule_type"],
            "rule_name": alarm["rule_name"],
            "status": alarm["status"],
            "signal_snapshot": json.dumps(alarm["signal_snapshot"]),
            "triggered_at": alarm["triggered_at"],
        }
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
            conn.commit()
        return dict(row)

    def list_alarms(
        self,
        asset_id: str | None = None,
        status: str | None = None,
        severity: str | None = None,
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
        if severity:
            clauses.append("severity = %(severity)s")
            params["severity"] = severity

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT
                '1.0.0' AS schema_version, alarm_id::text, asset_id::text,
                severity, rule_type, rule_name, status, signal_snapshot,
                triggered_at::text
            FROM alarms
            {where}
            ORDER BY triggered_at DESC
            LIMIT %(limit)s
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        return [dict(r) for r in rows]


def build_repository() -> AlarmRepository:
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return PostgresAlarmRepository(database_url)
    return InMemoryAlarmRepository()
