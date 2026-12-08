from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field
from vorantheus_rules import SchemaRegistry

from .db import AlarmRepository, build_repository
from .rules import evaluate_alarm_rules

_registry = SchemaRegistry()


class EvaluateTelemetryRequest(BaseModel):
    readings: list[dict[str, Any]] = Field(min_length=1)
    window_seconds: int = Field(default=300, ge=10, le=86400)


def create_app(repository: AlarmRepository | None = None) -> FastAPI:
    repo = repository or build_repository()
    app = FastAPI(
        title="Vorantheus Alarm Service",
        version="0.1.0",
        description="Evaluates threshold, delta-sigma, and window rules and emits Alarms.",
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "alarm-service"}

    @app.get("/v1/alarms")
    def list_alarms(
        asset_id: str | None = Query(default=None),
        alarm_status: str | None = Query(default=None, alias="status"),
        severity: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        items = repo.list_alarms(
            asset_id=asset_id,
            status=alarm_status,
            severity=severity,
            limit=limit,
        )
        return {"items": items, "count": len(items)}

    @app.post("/v1/alarms", status_code=status.HTTP_201_CREATED)
    def create_alarm(payload: dict[str, Any]) -> dict[str, Any]:
        errors = _registry.validate("alarm.v1.json", payload)
        if errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"message": "Alarm failed alarm.v1.json validation.", "errors": errors},
            )
        try:
            stored = repo.insert_alarm(payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return stored

    @app.post("/v1/alarms/evaluate", status_code=status.HTTP_200_OK)
    def evaluate_telemetry(request: EvaluateTelemetryRequest) -> dict[str, Any]:
        alarms = evaluate_alarm_rules(
            request.readings, window_seconds=request.window_seconds
        )
        persisted: list[dict[str, Any]] = []
        for alarm in alarms:
            errors = _registry.validate("alarm.v1.json", alarm)
            if errors:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={"message": "Generated alarm failed schema validation.", "errors": errors},
                )
            persisted.append(repo.insert_alarm(alarm))
        return {
            "evaluated_readings": len(request.readings),
            "triggered_count": len(persisted),
            "triggered_alarms": persisted,
        }

    return app


app = create_app()
