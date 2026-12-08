from __future__ import annotations

import os
from typing import Any, Callable

import httpx
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


class ApproveDecisionRequest(BaseModel):
    approved_by: str = Field(min_length=2, max_length=120)


class RejectDecisionRequest(BaseModel):
    rejected_by: str = Field(min_length=2, max_length=120)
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


def _http_post_json(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        resp = httpx.post(url, json=payload, timeout=5.0)
        if resp.status_code in (404, 409, 422):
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
    work_order_approver: Callable[[str, str], dict[str, Any]] | None = None,
    work_order_rejecter: Callable[[str, str, str], dict[str, Any]] | None = None,
) -> FastAPI:
    audit_url = os.getenv("AUDIT_SERVICE_URL", "http://audit-service:8002").rstrip("/")
    alarm_url = os.getenv("ALARM_SERVICE_URL", "http://alarm-service:8004").rstrip("/")
    qss_url = os.getenv("QSS_CONNECTOR_URL", "http://qss-connector:8007").rstrip("/")
    cors_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")

    fetch_decisions = decisions_fetcher or (
        lambda params: _http_get_json(f"{audit_url}/v1/agent-decisions", params=params)
    )
    fetch_alarms = alarms_fetcher or (
        lambda params: _http_get_json(f"{alarm_url}/v1/alarms", params=params)
    )
    fetch_work_orders = work_orders_fetcher or (
        lambda params: _http_get_json(f"{qss_url}/v1/work-orders", params=params)
    )
    approve_wo = work_order_approver or (
        lambda decision_id, approved_by: _http_post_json(
            f"{qss_url}/v1/work-orders/by-decision/{decision_id}/approve",
            {"approved_by": approved_by},
        )
    )
    reject_wo = work_order_rejecter or (
        lambda decision_id, rejected_by, reason: _http_post_json(
            f"{qss_url}/v1/work-orders/by-decision/{decision_id}/reject",
            {"rejected_by": rejected_by, "reason": reason},
        )
    )

    app = FastAPI(
        title="Vorantheus Dashboard API",
        version="0.2.0",
        description="Planner Dashboard API: decisions, evidence, WorkOrders, and exclusive human approval.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in cors_origins if o.strip()],
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "dashboard-api"}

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
        decision_id: str, body: ApproveDecisionRequest
    ) -> dict[str, Any]:
        """Hard rule: ONLY this planner endpoint may move a WorkOrder from PENDING_APPROVAL to APPROVED."""
        return approve_wo(decision_id, body.approved_by)

    @app.post("/v1/agent-decisions/{decision_id}/reject")
    def reject_decision_work_order(
        decision_id: str, body: RejectDecisionRequest
    ) -> dict[str, Any]:
        return reject_wo(decision_id, body.rejected_by, body.reason)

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

    return app


app = create_app()
