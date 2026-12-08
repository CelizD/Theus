from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class TelemetryReading(BaseModel):
    asset_id: UUID
    sensor_id: str = Field(min_length=2, max_length=64)
    metric: Literal[
        "vibration_rms_mm_s",
        "vibration_peak_g",
        "bearing_temp_c",
        "motor_current_a",
        "rpm",
    ]
    value: float
    unit: str = Field(min_length=1, max_length=16)
    protocol: Literal["MQTT", "OPC_UA", "HTTP"] = "HTTP"
    quality: Literal["GOOD", "UNCERTAIN", "BAD"] = "GOOD"
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TelemetryBatch(BaseModel):
    readings: list[TelemetryReading] = Field(min_length=1, max_length=500)
