from __future__ import annotations

import os
from typing import Any, Callable

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .auth import verify_planner_jwt


class ApproveDecisionRequest(BaseModel):
    approved_by: str | None = Field(default=None, min_length=2, max_length=120)


class RejectDecisionRequest(BaseModel):
    rejected_by: str | None = Field(default=None, min_length=2, max_length=120)
    reason: str = Field(min_length=5, max_length=1000)


def _http_get_json(url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        resp = httpx.get(url, params=params, timeout=5.0)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream service unavailable: {url} ({exc})",
        ) from exc


def _http_post_json(
    url: str, payload: dict[str, Any], headers: dict[str, str] | None = None
) -> dict[str, Any]:
    try:
        resp = httpx.post(url, json=payload, headers=headers, timeout=5.0)
        if resp.status_code in (403, 404, 409, 422):
            raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail"))
        resp.raise_for_status()
        return resp.json()
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream service unavailable: {url} ({exc})",
        ) from exc


def create_app(
    decisions_fetcher: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    alarms_fetcher: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    work_orders_fetcher: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    shadow_report_fetcher: Callable[[], dict[str, Any]] | None = None,
    work_order_approver: Callable[[str, str], dict[str, Any]] | None = None,
    work_order_rejecter: Callable[[str, str, str], dict[str, Any]] | None = None,
    jwt_secret: str | None = None,
    auth_required: bool | None = None,
) -> FastAPI:
    audit_url = os.getenv("AUDIT_SERVICE_URL", "http://audit-service:8002").rstrip("/")
    alarm_url = os.getenv("ALARM_SERVICE_URL", "http://alarm-service:8004").rstrip("/")
    qss_url = os.getenv("QSS_CONNECTOR_URL", "http://qss-connector:8007").rstrip("/")
    planner_svc_token = os.getenv("QSS_PLANNER_SERVICE_TOKEN")
    cors_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")

    eff_jwt_secret = jwt_secret if jwt_secret is not None else os.getenv("PLANNER_JWT_SECRET", "")
    eff_auth_required = (
        auth_required
        if auth_required is not None
        else os.getenv("AUTH_REQUIRED", "false").lower() == "true"
    )

    qss_headers = {"X-Service-Token": planner_svc_token} if planner_svc_token else None

    fetch_decisions = decisions_fetcher or (
        lambda params: _http_get_json(f"{audit_url}/v1/agent-decisions", params=params)
    )
    fetch_alarms = alarms_fetcher or (
        lambda params: _http_get_json(f"{alarm_url}/v1/alarms", params=params)
    )
    fetch_work_orders = work_orders_fetcher or (
        lambda params: _http_get_json(f"{qss_url}/v1/work-orders", params=params)
    )
    fetch_shadow_report = shadow_report_fetcher or (
        lambda: _http_get_json(f"{audit_url}/v1/shadow-report")
    )
    approve_wo = work_order_approver or (
        lambda decision_id, approved_by: _http_post_json(
            f"{qss_url}/v1/work-orders/by-decision/{decision_id}/approve",
            {"approved_by": approved_by},
            headers=qss_headers,
        )
    )
    reject_wo = work_order_rejecter or (
        lambda decision_id, rejected_by, reason: _http_post_json(
            f"{qss_url}/v1/work-orders/by-decision/{decision_id}/reject",
            {"rejected_by": rejected_by, "reason": reason},
            headers=qss_headers,
        )
    )

    def _resolve_planner_identity(
        authorization: str | None, fallback_actor: str | None
    ) -> str:
        if eff_auth_required:
            claims = verify_planner_jwt(authorization, eff_jwt_secret)
            return str(claims["sub"])
        if authorization and eff_jwt_secret:
            claims = verify_planner_jwt(authorization, eff_jwt_secret)
            return str(claims["sub"])
        if not fallback_actor:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Planner identity required (Bearer JWT or actor field in dev mode).",
            )
        return fallback_actor

    app = FastAPI(
        title="Vorantheus Dashboard API",
        version="0.3.0",
        description="Planner Dashboard API with JWT RBAC, WorkOrder approval, and Sprint 8 pilot metrics.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in cors_origins if o.strip()],
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "dashboard-api", "auth_required": eff_auth_required}

    @app.get("/v1/agent-decisions")
    def list_decisions(
        alarm_id: str | None = Query(default=None),
        asset_id: str | None = Query(default=None),
        validation_status: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        params = {
            k: v
            for k, v in {
                "alarm_id": alarm_id,
                "asset_id": asset_id,
                "validation_status": validation_status,
                "limit": limit,
            }.items()
            if v is not None
        }
        return fetch_decisions(params)

    @app.post("/v1/agent-decisions/{decision_id}/approve")
    def approve_decision_work_order(
        decision_id: str,
        body: ApproveDecisionRequest,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        """Hard rule: ONLY this planner endpoint may move a WorkOrder from PENDING_APPROVAL to APPROVED."""
        actor = _resolve_planner_identity(authorization, body.approved_by)
        return approve_wo(decision_id, actor)

    @app.post("/v1/agent-decisions/{decision_id}/reject")
    def reject_decision_work_order(
        decision_id: str,
        body: RejectDecisionRequest,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        actor = _resolve_planner_identity(authorization, body.rejected_by)
        return reject_wo(decision_id, actor, body.reason)

    @app.get("/v1/alarms")
    def list_alarms(
        asset_id: str | None = Query(default=None),
        alarm_status: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        params = {
            k: v
            for k, v in {
                "asset_id": asset_id,
                "status": alarm_status,
                "limit": limit,
            }.items()
            if v is not None
        }
        return fetch_alarms(params)

    @app.get("/v1/work-orders")
    def list_work_orders(
        asset_id: str | None = Query(default=None),
        wo_status: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        params = {
            k: v
            for k, v in {
                "asset_id": asset_id,
                "status": wo_status,
                "limit": limit,
            }.items()
            if v is not None
        }
        return fetch_work_orders(params)

    @app.get("/v1/summary")
    def get_summary() -> dict[str, Any]:
        decisions = fetch_decisions({"limit": 200}).get("items", [])
        alarms = fetch_alarms({"limit": 200}).get("items", [])
        try:
            work_orders = fetch_work_orders({"limit": 200}).get("items", [])
        except HTTPException:
            work_orders = []

        return {
            "total_decisions": len(decisions),
            "passed_decisions": sum(1 for d in decisions if d.get("validation_status") == "PASSED"),
            "blocked_decisions": sum(1 for d in decisions if d.get("validation_status") == "BLOCKED"),
            "open_alarms": sum(1 for a in alarms if a.get("status") == "OPEN"),
            "pending_work_orders": sum(1 for w in work_orders if w.get("status") == "PENDING_APPROVAL"),
            "approved_work_orders": sum(1 for w in work_orders if w.get("status") == "APPROVED"),
        }

    @app.get("/v1/pilot-metrics")
    def get_pilot_metrics() -> dict[str, Any]:
        """Sprint 8 pilot metrics: acceptance rate, shadow agreement, estimated downtime avoided."""
        work_orders = fetch_work_orders({"limit": 200}).get("items", [])
        try:
            shadow = fetch_shadow_report()
        except HTTPException:
            shadow = {
                "total_comparisons": 0,
                "low_risk_agreement_rate": 0.0,
                "ready_for_canary": False,
            }

        approved = sum(1 for w in work_orders if w.get("status") == "APPROVED")
        rejected = sum(1 for w in work_orders if w.get("status") == "REJECTED")
        reviewed = approved + rejected
        acceptance_rate = round(approved / reviewed, 4) if reviewed > 0 else 0.0

        # Conservative estimate: each approved preventive WO avoids ~4.5h of unplanned downtime
        estimated_downtime_hours_saved = round(approved * 4.5, 1)

        return {
            "reviewed_work_orders": reviewed,
            "approved_work_orders": approved,
            "rejected_work_orders": rejected,
            "planner_acceptance_rate": acceptance_rate,
            "estimated_downtime_hours_saved": estimated_downtime_hours_saved,
            "shadow_total_comparisons": shadow.get("total_comparisons", 0),
            "shadow_low_risk_agreement_rate": shadow.get("low_risk_agreement_rate", 0.0),
            "ready_for_canary": shadow.get("ready_for_canary", False),
        }

    return app


app = create_app()
