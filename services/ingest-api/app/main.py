from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from typing import Any, Callable

import httpx
from fastapi import FastAPI, Query, status

from .db import TelemetryRepository, build_repository
from .models import TelemetryBatch, TelemetryReading
from .opcua_worker import OpcUaIngestWorker, load_node_mappings_from_env

logger = logging.getLogger("ingest-api")


class MqttIngestWorker:
    """Optional background MQTT subscriber that forwards telemetry JSON into ingest-api."""

    def __init__(
        self,
        broker_host: str,
        broker_port: int,
        topic: str,
        on_reading: Callable[[TelemetryReading], None],
    ) -> None:
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.topic = topic
        self.on_reading = on_reading
        self._client: Any = None

    def start(self) -> None:
        try:
            import paho.mqtt.client as mqtt

            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

            def _on_connect(c, userdata, flags, reason_code, properties):
                if reason_code == 0:
                    c.subscribe(self.topic)
                    logger.info("Subscribed to MQTT topic %s", self.topic)

            def _on_message(c, userdata, msg):
                try:
                    data = json.loads(msg.payload.decode("utf-8"))
                    data.setdefault("protocol", "MQTT")
                    reading = TelemetryReading.model_validate(data)
                    self.on_reading(reading)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Invalid MQTT telemetry payload: %s", exc)

            client.on_connect = _on_connect
            client.on_message = _on_message
            client.connect_async(self.broker_host, self.broker_port, keepalive=60)
            client.loop_start()
            self._client = client
        except Exception as exc:  # noqa: BLE001
            logger.warning("MQTT worker could not start: %s", exc)

    def stop(self) -> None:
        if self._client is not None:
            self._client.loop_stop()
            self._client.disconnect()


def _notify_alarm_service(readings: list[TelemetryReading]) -> list[dict[str, Any]]:
    alarm_url = os.getenv("ALARM_SERVICE_URL")
    if not alarm_url:
        return []
    payload = {
        "readings": [r.model_dump(mode="json") for r in readings],
    }
    try:
        resp = httpx.post(
            f"{alarm_url.rstrip('/')}/v1/alarms/evaluate",
            json=payload,
            timeout=5.0,
        )
        resp.raise_for_status()
        return resp.json().get("triggered_alarms", [])
    except httpx.HTTPError as exc:
        logger.warning("Failed to notify alarm-service: %s", exc)
        return []


def create_app(
    repository: TelemetryRepository | None = None,
    enable_mqtt: bool | None = None,
    enable_opcua: bool | None = None,
    alarm_notifier: Callable[[list[TelemetryReading]], list[dict[str, Any]]] | None = None,
) -> FastAPI:
    repo = repository or build_repository()
    notify_fn = alarm_notifier if alarm_notifier is not None else _notify_alarm_service
    should_start_mqtt = (
        enable_mqtt if enable_mqtt is not None else os.getenv("ENABLE_MQTT", "false").lower() == "true"
    )
    should_start_opcua = (
        enable_opcua if enable_opcua is not None else os.getenv("ENABLE_OPCUA", "false").lower() == "true"
    )

    mqtt_worker: MqttIngestWorker | None = None
    opcua_worker: OpcUaIngestWorker | None = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal mqtt_worker, opcua_worker
        if should_start_mqtt:
            mqtt_worker = MqttIngestWorker(
                broker_host=os.getenv("MQTT_BROKER_HOST", "mosquitto"),
                broker_port=int(os.getenv("MQTT_BROKER_PORT", "1883")),
                topic=os.getenv("MQTT_TOPIC", "vorantheus/+/telemetry"),
                on_reading=lambda r: (repo.insert_readings([r]), notify_fn([r])),
            )
            mqtt_worker.start()
        if should_start_opcua:
            opcua_worker = OpcUaIngestWorker(
                endpoint_url=os.getenv("OPCUA_ENDPOINT_URL", "opc.tcp://localhost:4840/freeopcua/server/"),
                nodes=load_node_mappings_from_env(),
                on_readings=lambda batch: (repo.insert_readings(batch), notify_fn(batch)),
                poll_interval_seconds=float(os.getenv("OPCUA_POLL_INTERVAL_SECONDS", "5.0")),
            )
            opcua_worker.start()
        yield
        if mqtt_worker is not None:
            mqtt_worker.stop()
        if opcua_worker is not None:
            await opcua_worker.stop()

    app = FastAPI(
        title="Vorantheus Ingest API",
        version="0.1.0",
        description="Ingests MQTT, OPC-UA, and HTTP sensor telemetry into TimescaleDB.",
        lifespan=lifespan,
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "ingest-api"}

    @app.post("/v1/telemetry", status_code=status.HTTP_202_ACCEPTED)
    def ingest_telemetry(payload: TelemetryReading | TelemetryBatch) -> dict[str, Any]:
        readings = payload.readings if isinstance(payload, TelemetryBatch) else [payload]
        inserted = repo.insert_readings(readings)
        triggered_alarms = notify_fn(readings)
        return {
            "ingested": inserted,
            "triggered_alarms": triggered_alarms,
        }

    @app.get("/v1/telemetry/{asset_id}")
    def get_recent_telemetry(
        asset_id: str,
        window_seconds: int = Query(default=300, ge=10, le=86400),
    ) -> dict[str, Any]:
        items = repo.recent_readings(asset_id=asset_id, window_seconds=window_seconds)
        return {"asset_id": asset_id, "count": len(items), "items": items}

    return app


app = create_app()
