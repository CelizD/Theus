from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from .models import TelemetryReading

logger = logging.getLogger("ingest-api.opcua")


@dataclass(frozen=True)
class OpcUaNodeMapping:
    node_id: str
    asset_id: str
    sensor_id: str
    metric: str
    unit: str


DEFAULT_OPCUA_NODES: list[OpcUaNodeMapping] = [
    OpcUaNodeMapping(
        node_id="ns=2;s=PMP101A.VIB_NDE_V",
        asset_id="11111111-1111-4111-8111-111111111101",
        sensor_id="VIB-101A-NDE-V",
        metric="vibration_rms_mm_s",
        unit="mm/s",
    ),
    OpcUaNodeMapping(
        node_id="ns=2;s=PMP101A.TMP_BRG_DE",
        asset_id="11111111-1111-4111-8111-111111111101",
        sensor_id="TMP-101A-BRG-DE",
        metric="bearing_temp_c",
        unit="C",
    ),
]


def load_node_mappings_from_env() -> list[OpcUaNodeMapping]:
    raw = os.getenv("OPCUA_NODES_JSON")
    if not raw:
        return list(DEFAULT_OPCUA_NODES)
    items = json.loads(raw)
    return [OpcUaNodeMapping(**item) for item in items]


class OpcUaIngestWorker:
    """
    Async OPC-UA polling worker powered by `asyncua`.
    Reads configured PLC/sensor NodeIds and emits TelemetryReading(protocol='OPC_UA').
    """

    def __init__(
        self,
        endpoint_url: str,
        nodes: list[OpcUaNodeMapping],
        on_readings: Callable[[list[TelemetryReading]], None],
        poll_interval_seconds: float = 5.0,
        client_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.nodes = nodes
        self.on_readings = on_readings
        self.poll_interval_seconds = poll_interval_seconds
        self._client_factory = client_factory
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    def _create_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory(self.endpoint_url)
        from asyncua import Client

        return Client(url=self.endpoint_url)

    async def poll_once(self) -> list[TelemetryReading]:
        readings: list[TelemetryReading] = []
        client = self._create_client()
        async with client:
            now = datetime.now(timezone.utc)
            for mapping in self.nodes:
                try:
                    node = client.get_node(mapping.node_id)
                    raw_value = await node.read_value()
                    readings.append(
                        TelemetryReading(
                            asset_id=UUID(mapping.asset_id),
                            sensor_id=mapping.sensor_id,
                            metric=mapping.metric,  # type: ignore[arg-type]
                            value=float(raw_value),
                            unit=mapping.unit,
                            protocol="OPC_UA",
                            quality="GOOD",
                            recorded_at=now,
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Failed reading OPC-UA node %s: %s", mapping.node_id, exc)
        if readings:
            self.on_readings(readings)
        return readings

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.poll_once()
            except Exception as exc:  # noqa: BLE001
                logger.warning("OPC-UA poll cycle failed (%s): %s", self.endpoint_url, exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval_seconds)
            except asyncio.TimeoutError:
                continue

    def start(self) -> None:
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
