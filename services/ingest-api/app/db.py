from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from .models import TelemetryReading


class TelemetryRepository(Protocol):
    def insert_readings(self, readings: list[TelemetryReading]) -> int: ...
    def recent_readings(
        self, asset_id: str, window_seconds: int = 300
    ) -> list[dict[str, Any]]: ...


class InMemoryTelemetryRepository:
    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []

    def insert_readings(self, readings: list[TelemetryReading]) -> int:
        for r in readings:
            self._rows.append(
                {
                    "recorded_at": r.recorded_at,
                    "asset_id": str(r.asset_id),
                    "sensor_id": r.sensor_id,
                    "metric": r.metric,
                    "value": r.value,
                    "unit": r.unit,
                    "quality": r.quality,
                }
            )
        return len(readings)

    def recent_readings(
        self, asset_id: str, window_seconds: int = 300
    ) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
        return [
            {**row, "recorded_at": row["recorded_at"].isoformat()}
            for row in self._rows
            if row["asset_id"] == asset_id and row["recorded_at"] >= cutoff
        ]


class PostgresTelemetryRepository:
    """Writes telemetry batches into the TimescaleDB telemetry_readings hypertable."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.database_url, row_factory=dict_row)

    def insert_readings(self, readings: list[TelemetryReading]) -> int:
        sql = """
            INSERT INTO telemetry_readings (
                recorded_at, asset_id, sensor_id, metric, value, unit, quality
            ) VALUES (
                %(recorded_at)s, %(asset_id)s, %(sensor_id)s, %(metric)s,
                %(value)s, %(unit)s, %(quality)s
            )
        """
        rows = [
            {
                "recorded_at": r.recorded_at,
                "asset_id": str(r.asset_id),
                "sensor_id": r.sensor_id,
                "metric": r.metric,
                "value": r.value,
                "unit": r.unit,
                "quality": r.quality,
            }
            for r in readings
        ]
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.executemany(sql, rows)
            conn.commit()
        return len(rows)

    def recent_readings(
        self, asset_id: str, window_seconds: int = 300
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT
                recorded_at::text, asset_id::text, sensor_id, metric, value, unit, quality
            FROM telemetry_readings
            WHERE asset_id = %(asset_id)s
              AND recorded_at >= NOW() - (%(window_seconds)s * INTERVAL '1 second')
            ORDER BY recorded_at DESC
            LIMIT 500
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, {"asset_id": asset_id, "window_seconds": window_seconds})
                rows = cur.fetchall()
        return [dict(r) for r in rows]


def build_repository() -> TelemetryRepository:
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        return PostgresTelemetryRepository(database_url)
    return InMemoryTelemetryRepository()
