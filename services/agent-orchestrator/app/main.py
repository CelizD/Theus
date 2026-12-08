from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime
from typing import Any, Callable

import httpx
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field
from vorantheus_rules import SchemaRegistry

from .graph import build_work_order_payload, execute_diagnostic_pipeline

logger = logging.getLogger("agent-orchestrator")
_registry = SchemaRegistry()


class AgentRunRequest(BaseModel):
    alarm: dict[str, Any]
    asset_criticality: str = Field(default="CRITICAL", pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    has_redundancy: bool = False
    mode: str = Field(default="SUGGEST_ONLY", pattern="^(SUGGEST_ONLY|PENDING_APPROVAL|SHADOW)$")
    autonomy_level: int = Field(default=0, ge=0, le=2)
    reference_time: datetime | None = None


def resolve_effective_mode(
    requested_mode: str,
    alarm_id: str,
    shadow_mode: bool,
    canary_percentage: int,
) -> tuple[str, bool]:
    """
    Applies Sprint 6/7 SHADOW_MODE + Canary routing:
      - When shadow_mode=True and requested_mode=='PENDING_APPROVAL':
        only `canary_percentage`% of alarms (deterministic hash on alarm_id)
        enter PENDING_APPROVAL; the rest run in SHADOW (audit only, no QSS write).
    Returns (effective_mode, is_canary_selected).
    """
    if shadow_mode and requested_mode == "PENDING_APPROVAL":
        bucket = int(hashlib.sha256(alarm_id.encode("utf-8")).hexdigest()[:8], 16) % 100
        if bucket < max(0, min(canary_percentage, 100)):
            return "PENDING_APPROVAL", True
        return "SHADOW", False
    return requested_mode, False


def _persist_to_audit_service(decision: dict[str, Any]) -> bool:
    audit_url = os.getenv("AUDIT_SERVICE_URL")
    if not audit_url:
        return False
    try:
        resp = httpx.post(
            f"{audit_url.rstrip('/')}/v1/agent-decisions",
            json=decision,
            timeout=5.0,
        )
        resp.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        logger.warning("Failed to persist decision to audit-service: %s", exc)
        return False


def _submit_to_qss_connector(work_order: dict[str, Any]) -> dict[str, Any] | None:
    qss_url = os.getenv("QSS_CONNECTOR_URL")
    if not qss_url:
        return None
    try:
        resp = httpx.post(
            f"{qss_url.rstrip('/')}/v1/work-orders",
            json=work_order,
            timeout=5.0,
        )
        resp.raise_for_status()
        return resp.json().get("work_order")
    except httpx.HTTPError as exc:
        logger.warning("Failed to create WorkOrder in qss-connector: %s", exc)
        return None


def create_app(
    audit_persister: Callable[[dict[str, Any]], bool] | None = None,
    qss_submitter: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    pipeline_runner: Callable[..., Any] | None = None,
    shadow_mode: bool | None = None,
    canary_percentage: int | None = None,
) -> FastAPI:
    persist_fn = audit_persister if audit_persister is not None else _persist_to_audit_service
    qss_fn = qss_submitter if qss_submitter is not None else _submit_to_qss_connector
    run_pipeline = pipeline_runner if pipeline_runner is not None else execute_diagnostic_pipeline

    eff_shadow_mode = (
        shadow_mode
        if shadow_mode is not None
        else os.getenv("SHADOW_MODE", "false").lower() == "true"
    )
    eff_canary_pct = (
        canary_percentage
        if canary_percentage is not None
        else int(os.getenv("CANARY_PERCENTAGE", "0"))
    )

    app = FastAPI(
        title="Vorantheus Agent Orchestrator",
        version="0.3.0",
        description="5-agent reliability pipeline with Shadow Mode, Canary 5%, and Safe-Default chaos resilience.",
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "agent-orchestrator",
            "shadow_mode": eff_shadow_mode,
            "canary_percentage": eff_canary_pct,
        }

    @app.post("/v1/agent-runs", status_code=status.HTTP_201_CREATED)
    def trigger_agent_run(request: AgentRunRequest) -> dict[str, Any]:
        alarm_errors = _registry.validate("alarm.v1.json", request.alarm)
        if alarm_errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"message": "Invalid Alarm payload.", "errors": alarm_errors},
            )

        effective_mode, canary_selected = resolve_effective_mode(
            requested_mode=request.mode,
            alarm_id=str(request.alarm["alarm_id"]),
            shadow_mode=eff_shadow_mode,
            canary_percentage=eff_canary_pct,
        )

        # Chaos guard: if LLM or agent graph throws an exception, escalate to human & never write to QSS
        try:
            state = run_pipeline(
                alarm=request.alarm,
                asset_criticality=request.asset_criticality,
                has_redundancy=request.has_redundancy,
                mode=effective_mode,
                autonomy_level=request.autonomy_level,
                reference_time=request.reference_time,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Agent pipeline error; activating safe-default escalation: %s", exc)
            return {
                "run_id": None,
                "effective_mode": effective_mode,
                "canary_selected": canary_selected,
                "trace": ["safe_default_error_escalation"],
                "policy_notes": [],
                "scheduled_window": None,
                "audit_persisted": False,
                "escalate_to_human": True,
                "safe_default_reason": "AGENT_PIPELINE_ERROR",
                "decision": None,
                "validation": {
                    "schema_ok": False,
                    "business_rules_ok": False,
                    "validation_status": "BLOCKED",
                    "allow_qss_write": False,
                    "escalate_to_human": True,
                    "safe_default_action": "ESCALATE_TO_PLANNER_NO_QSS_WRITE",
                    "violations": [
                        {
                            "level": 3,
                            "rule_code": "AGENT_PIPELINE_ERROR",
                            "message": "Agent pipeline failed; escalated safely to human planner.",
                        }
                    ],
                },
                "work_order": None,
            }

        assert state.decision is not None and state.validation is not None
        safe_default_reason: str | None = None
        escalate_to_human = bool(state.validation["escalate_to_human"])

        # Chaos guard: audit persistence failure blocks QSS write (no unaudited WOs)
        try:
            state.audit_persisted = bool(persist_fn(state.decision))
        except Exception as exc:  # noqa: BLE001
            logger.error("Audit persistence failed; blocking QSS write: %s", exc)
            state.audit_persisted = False

        if state.validation["allow_qss_write"]:
            if not state.audit_persisted:
                escalate_to_human = True
                safe_default_reason = "AUDIT_SERVICE_UNAVAILABLE"
                state.trace.append("safe_default_audit_unavailable")
            else:
                # Chaos guard: QSS outage escalates cleanly without 500
                try:
                    wo_payload = build_work_order_payload(state)
                    state.qss_work_order = qss_fn(wo_payload)
                except Exception as exc:  # noqa: BLE001
                    logger.error("QSS connector failed; escalating to human planner: %s", exc)
                    state.qss_work_order = None

                if state.qss_work_order is not None:
                    state.trace.append("qss_connector")
                else:
                    escalate_to_human = True
                    safe_default_reason = "QSS_CONNECTOR_UNAVAILABLE"
                    state.trace.append("safe_default_qss_unavailable")

        return {
            "run_id": state.run_id,
            "effective_mode": effective_mode,
            "canary_selected": canary_selected,
            "trace": state.trace,
            "policy_notes": state.policy_notes,
            "scheduled_window": state.scheduled_window,
            "audit_persisted": state.audit_persisted,
            "escalate_to_human": escalate_to_human,
            "safe_default_reason": safe_default_reason,
            "decision": state.decision,
            "validation": state.validation,
            "work_order": state.qss_work_order,
        }

    return app


app = create_app()
