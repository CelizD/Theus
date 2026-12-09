from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger("qss-connector.notifier")


def notify_planner_event(event_type: str, payload: dict[str, Any]) -> bool:
    """
    Dispatches planner notifications (email/WhatsApp/Slack webhook gateway)
    without logging PII. No-op when PLANNER_WEBHOOK_URL is unset.
    """
    webhook_url = os.getenv("PLANNER_WEBHOOK_URL")
    if not webhook_url:
        return False

    body = {
        "event_type": event_type,
        "work_order_id": payload.get("work_order_id"),
        "decision_id": payload.get("decision_id"),
        "asset_id": payload.get("asset_id"),
        "failure_mode_code": payload.get("failure_mode_code"),
        "status": payload.get("status"),
        "priority": payload.get("priority"),
        "title": payload.get("title"),
    }
    try:
        resp = httpx.post(webhook_url, json=body, timeout=5.0)
        resp.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        logger.warning("Planner notification failed (%s): %s", event_type, exc)
        return False
