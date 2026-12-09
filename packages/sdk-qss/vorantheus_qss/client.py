from __future__ import annotations

from typing import Any

import httpx


class QssClient:
    """
    Client SDK for QSS CMMS / qss-connector.
    Enforces that agent-created WorkOrders are strictly PENDING_APPROVAL
    and sends X-Idempotency-Key + scoped service token.
    """

    def __init__(
        self,
        base_url: str,
        service_token: str | None = None,
        timeout_seconds: float = 5.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.service_token = service_token
        self.timeout_seconds = timeout_seconds
        self._client = http_client

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.service_token:
            headers["X-Service-Token"] = self.service_token
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if self._client is not None:
            resp = self._client.request(method, url, **kwargs)
        else:
            resp = httpx.request(method, url, timeout=self.timeout_seconds, **kwargs)
        resp.raise_for_status()
        return resp.json()

    def list_historical_work_orders(self, asset_id: str, limit: int = 20) -> list[dict[str, Any]]:
        data = self._request(
            "GET",
            "/v1/work-orders",
            params={"asset_id": asset_id, "limit": limit},
            headers=self._headers(),
        )
        return data.get("items", [])

    def create_pending_work_order(self, work_order: dict[str, Any]) -> dict[str, Any]:
        if work_order.get("status") != "PENDING_APPROVAL":
            raise PermissionError(
                "QssClient hard rule: agents may only create WorkOrders in PENDING_APPROVAL."
            )
        return self._request(
            "POST",
            "/v1/work-orders",
            json=work_order,
            headers=self._headers(idempotency_key=work_order.get("idempotency_key")),
        )
