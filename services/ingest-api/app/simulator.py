"""
Simulador de telemetría (vibración y temperatura) para el activo piloto PMP-101A.
Soporta envío por HTTP (`POST /v1/telemetry`) o publicación por MQTT (Mosquitto),
incluyendo lecturas nominales y un escenario de falla de rodamiento (vibración + temperatura).

Uso local:
    python -m app.simulator --mode http --url http://localhost:8003/v1/telemetry
    python -m app.simulator --mode mqtt --host localhost --port 1883
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from typing import Any

PILOT_ASSET_ID = "11111111-1111-4111-8111-111111111101"


def generate_vibration_fault_sequence(
    asset_id: str = PILOT_ASSET_ID,
    start_time: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generates normal baseline readings followed by a simulated bearing vibration + temp spike."""
    base = start_time or datetime.now(timezone.utc)
    sequence: list[dict[str, Any]] = []

    # 3 baseline samples (MQTT vibration + OPC-UA bearing temperature)
    baseline_points = [
        (2.8, 61.5),
        (3.0, 62.2),
        (2.9, 62.0),
    ]
    for idx, (vib, temp) in enumerate(baseline_points):
        ts = (base - timedelta(seconds=60 * (4 - idx))).isoformat()
        sequence.append(
            {
                "asset_id": asset_id,
                "sensor_id": "VIB-101A-DE-H",
                "metric": "vibration_rms_mm_s",
                "value": vib,
                "unit": "mm/s",
                "protocol": "MQTT",
                "quality": "GOOD",
                "recorded_at": ts,
            }
        )
        sequence.append(
            {
                "asset_id": asset_id,
                "sensor_id": "TMP-101A-BRG-DE",
                "metric": "bearing_temp_c",
                "value": temp,
                "unit": "C",
                "protocol": "OPC_UA",
                "quality": "GOOD",
                "recorded_at": ts,
            }
        )

    # Fault spike (exceeds threshold 7.1 mm/s and > 3 sigma)
    fault_ts = base.isoformat()
    sequence.extend(
        [
            {
                "asset_id": asset_id,
                "sensor_id": "VIB-101A-DE-H",
                "metric": "vibration_rms_mm_s",
                "value": 8.4,
                "unit": "mm/s",
                "protocol": "MQTT",
                "quality": "GOOD",
                "recorded_at": fault_ts,
            },
            {
                "asset_id": asset_id,
                "sensor_id": "TMP-101A-BRG-DE",
                "metric": "bearing_temp_c",
                "value": 89.5,
                "unit": "C",
                "protocol": "OPC_UA",
                "quality": "GOOD",
                "recorded_at": fault_ts,
            },
        ]
    )
    return sequence


def main() -> None:
    parser = argparse.ArgumentParser(description="Vorantheus pilot asset telemetry simulator")
    parser.add_argument("--mode", choices=["http", "mqtt"], default="http")
    parser.add_argument("--url", default="http://localhost:8003/v1/telemetry")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=1883)
    args = parser.parse_args()

    readings = generate_vibration_fault_sequence()

    if args.mode == "http":
        import httpx

        resp = httpx.post(args.url, json={"readings": readings}, timeout=10.0)
        resp.raise_for_status()
        print(json.dumps(resp.json(), indent=2))
    else:
        import paho.mqtt.publish as publish

        for r in readings:
            topic = f"vorantheus/{r['asset_id']}/telemetry"
            publish.single(topic, payload=json.dumps(r), hostname=args.host, port=args.port)
        print(f"Published {len(readings)} MQTT readings to {args.host}:{args.port}")


if __name__ == "__main__":
    main()
