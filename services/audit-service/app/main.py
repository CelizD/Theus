from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Query, status
from pydantic import BaseModel, Field
from vorantheus_rules import SchemaRegistry, run_validation_pipeline

from .db import AuditRepository, build_repository

_registry = SchemaRegistry()
SHADOW_ACCEPTANCE_THRESHOLD = 0.80


class ShadowComparisonRequest(BaseModel):
    decision_id: str
    asset_id: str
    agent_failure_mode: str
    human_failure_mode: str
    agent_would_create_wo: bool
    human_created_wo: bool
    risk_tier: str = Field(default="LOW", pattern="^(LOW|MEDIUM|HIGH)$")
    notes: str | None = None
    recorded_by: str = Field(min_length=2, max_length=120)


def _validate_decision(payload: dict[str, Any]) -> dict[str, Any]:
    validation_url = os.getenv("VALIDATION_SERVICE_URL")
    if validation_url:
        try:
            resp = httpx.post(
                f"{validation_url.rstrip('/')}/v1/validate/agent-decision",
                json=payload,
                timeout=5.0,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError:
            # Safe fallback to in-process deterministic validation
            pass
    return run_validation_pipeline(payload, registry=_registry).to_dict()


def create_app(repository: AuditRepository | None = None) -> FastAPI:
    repo = repository or build_repository()
    app = FastAPI(
        title="Vorantheus Audit Service",
        version="0.1.0",
        description="Append-only immutable audit trail for AgentDecision records.",
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "audit-service"}

    @app.post("/v1/agent-decisions", status_code=status.HTTP_201_CREATED)
    def create_agent_decision(payload: dict[str, Any]) -> dict[str, Any]:
        outcome = _validate_decision(payload)
        if not outcome["schema_ok"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "message": "AgentDecision failed Level 1 JSON Schema validation.",
                    "validation": outcome,
                },
            )

        try:
            stored = repo.append_decision(payload, outcome)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        return {
            "decision": stored,
            "validation": outcome,
        }

    @app.get("/v1/agent-decisions")
    def list_agent_decisions(
        alarm_id: str | None = Query(default=None),
        asset_id: str | None = Query(default=None),
        validation_status: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        items = repo.list_decisions(
            alarm_id=alarm_id,
            asset_id=asset_id,
            validation_status=validation_status,
            limit=limit,
        )
        return {"items": items, "count": len(items)}

    @app.get("/v1/agent-decisions/{decision_id}")
    def get_agent_decision(decision_id: str) -> dict[str, Any]:
        record = repo.get_decision(decision_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Decision '{decision_id}' not found.",
            )
        return record

    @app.post("/v1/shadow-comparisons", status_code=status.HTTP_201_CREATED)
    def record_shadow_comparison(body: ShadowComparisonRequest) -> dict[str, Any]:
        matched = (
            body.agent_failure_mode == body.human_failure_mode
            and body.agent_would_create_wo == body.human_created_wo
        )
        record = {
            "comparison_id": str(uuid4()),
            "decision_id": body.decision_id,
            "asset_id": body.asset_id,
            "agent_failure_mode": body.agent_failure_mode,
            "human_failure_mode": body.human_failure_mode,
            "agent_would_create_wo": body.agent_would_create_wo,
            "human_created_wo": body.human_created_wo,
            "risk_tier": body.risk_tier,
            "matched": matched,
            "notes": body.notes,
            "recorded_by": body.recorded_by,
            "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        return repo.append_shadow_comparison(record)

    @app.get("/v1/shadow-report")
    def get_shadow_report(risk_tier: str | None = Query(default=None)) -> dict[str, Any]:
        items = repo.list_shadow_comparisons(risk_tier=risk_tier)
        total = len(items)
        matched_count = sum(1 for i in items if i["matched"])
        agreement_rate = round(matched_count / total, 4) if total > 0 else 0.0

        low_risk = [i for i in items if i["risk_tier"] == "LOW"]
        low_total = len(low_risk)
        low_matched = sum(1 for i in low_risk if i["matched"])
        low_risk_rate = round(low_matched / low_total, 4) if low_total > 0 else 0.0

        return {
            "total_comparisons": total,
            "matched_comparisons": matched_count,
            "agreement_rate": agreement_rate,
            "low_risk_total": low_total,
            "low_risk_agreement_rate": low_risk_rate,
            "acceptance_threshold": SHADOW_ACCEPTANCE_THRESHOLD,
            "ready_for_canary": low_total > 0 and low_risk_rate >= SHADOW_ACCEPTANCE_THRESHOLD,
        }

    return app


app = create_app()
