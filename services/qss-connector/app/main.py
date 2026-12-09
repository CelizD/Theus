from __future__ import annotations

import os
from typing import Any, Callable

from fastapi import FastAPI, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from vorantheus_rules import SchemaRegistry

from .db import WorkOrderRepository, build_repository
from .notifier import notify_planner_event

_registry = SchemaRegistry()


class ApproveRequest(BaseModel):
    approved_by: str = Field(min_length=2, max_length=120)


class RejectRequest(BaseModel):
    rejected_by: str = Field(min_length=2, max_length=120)
    reason: str = Field(min_length=5, max_length=1000)


def create_app(
    repository: WorkOrderRepository | None = None,
    agent_service_token: str | None = None,
    planner_service_token: str | None = None,
    notifier: Callable[[str, dict[str, Any]], bool] | None = None,
) -> FastAPI:
    repo = repository or build_repository()
    req_agent_token = (
        agent_service_token
        if agent_service_token is not None
        else os.getenv("QSS_AGENT_SERVICE_TOKEN")
    )
    req_planner_token = (
        planner_service_token
        if planner_service_token is not None
        else os.getenv("QSS_PLANNER_SERVICE_TOKEN")
    )
    notify_fn = notifier if notifier is not None else notify_planner_event

    app = FastAPI(
        title="Vorantheus QSS Connector",
        version="0.2.0",
        description="Creates PENDING_APPROVAL WorkOrders in QSS with idempotency_key and scoped service tokens.",
    )

    def _require_planner_token(x_service_token: str | None) -> None:
        if req_planner_token and x_service_token != req_planner_token:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: planner service token required for approval/rejection.",
            )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "qss-connector"}

    @app.get("/v1/work-orders")
    def list_work_orders(
        asset_id: str | None = Query(default=None),
        wo_status: str | None = Query(default=None, alias="status"),
        decision_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        items = repo.list_work_orders(
            asset_id=asset_id, status=wo_status, decision_id=decision_id, limit=limit
        )
        return {"items": items, "count": len(items)}

    @app.post("/v1/work-orders", status_code=status.HTTP_201_CREATED)
    def create_work_order(
        payload: dict[str, Any],
        response: Response,
        x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
    ) -> dict[str, Any]:
        if req_agent_token and x_service_token not in {req_agent_token, req_planner_token}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: valid scoped service token required.",
            )

        errors = _registry.validate("work-order.v1.json", payload)
        if errors:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"message": "WorkOrder failed work-order.v1.json validation.", "errors": errors},
            )

        # Hard security guard: AGENT may only create WorkOrders in PENDING_APPROVAL
        if payload.get("created_by_actor") == "AGENT" and payload.get("status") != "PENDING_APPROVAL":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Security policy violation: AGENT can only create WorkOrders in PENDING_APPROVAL.",
            )

        try:
            record, created = repo.create_or_get_idempotent(payload)
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

        if not created:
            response.status_code = status.HTTP_200_OK
        else:
            notify_fn("WORK_ORDER_PENDING_APPROVAL", record)
        return {"created": created, "work_order": record}

    @app.post("/v1/work-orders/by-decision/{decision_id}/approve")
    def approve_work_order(
        decision_id: str,
        body: ApproveRequest,
        x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
    ) -> dict[str, Any]:
        _require_planner_token(x_service_token)
        try:
            updated = repo.approve_by_decision(decision_id, approved_by=body.approved_by)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Pending WorkOrder for decision '{decision_id}' not found.",
            )
        return {"work_order": updated}

    @app.post("/v1/work-orders/by-decision/{decision_id}/reject")
    def reject_work_order(
        decision_id: str,
        body: RejectRequest,
        x_service_token: str | None = Header(default=None, alias="X-Service-Token"),
    ) -> dict[str, Any]:
        _require_planner_token(x_service_token)
        try:
            updated = repo.reject_by_decision(
                decision_id, rejected_by=body.rejected_by, reason=body.reason
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Pending WorkOrder for decision '{decision_id}' not found.",
            )
        return {"work_order": updated}

    return app


app = create_app()
