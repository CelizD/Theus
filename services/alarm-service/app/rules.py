from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class MetricRuleConfig:
    high_threshold: float
    critical_threshold: float
    window_warning_threshold: float
    window_min_samples: int
    baseline_mean: float
    baseline_std: float
    delta_sigma_limit: float = 3.0


# Default reliability thresholds (ISO 10816 / ISO 20816 for centrifugal pumps)
DEFAULT_METRIC_RULES: dict[str, MetricRuleConfig] = {
    "vibration_rms_mm_s": MetricRuleConfig(
        high_threshold=7.1,
        critical_threshold=11.2,
        window_warning_threshold=4.5,
        window_min_samples=3,
        baseline_mean=2.9,
        baseline_std=0.7,
        delta_sigma_limit=3.0,
    ),
    "bearing_temp_c": MetricRuleConfig(
        high_threshold=85.0,
        critical_threshold=95.0,
        window_warning_threshold=75.0,
        window_min_samples=3,
        baseline_mean=62.0,
        baseline_std=4.2,
        delta_sigma_limit=3.0,
    ),
    "vibration_peak_g": MetricRuleConfig(
        high_threshold=4.0,
        critical_threshold=6.5,
        window_warning_threshold=2.5,
        window_min_samples=3,
        baseline_mean=1.2,
        baseline_std=0.4,
        delta_sigma_limit=3.0,
    ),
}


def _compute_z_score(value: float, mean: float, std: float) -> float:
    if std <= 0 or math.isclose(std, 0.0):
        return 0.0
    return round((value - mean) / std, 2)


def build_signal_snapshot(
    readings: list[dict[str, Any]],
    window_seconds: int = 300,
    metric_rules: dict[str, MetricRuleConfig] | None = None,
) -> dict[str, Any]:
    """Builds a full alarm.v1.json signal_snapshot from the latest reading per sensor."""
    rules = metric_rules or DEFAULT_METRIC_RULES
    latest_by_sensor: dict[str, dict[str, Any]] = {}
    for r in readings:
        sensor_id = r["sensor_id"]
        prev = latest_by_sensor.get(sensor_id)
        if prev is None or str(r.get("recorded_at", "")) >= str(prev.get("recorded_at", "")):
            latest_by_sensor[sensor_id] = r

    snapshot_readings: dict[str, Any] = {}
    for sensor_id, r in latest_by_sensor.items():
        cfg = rules.get(r["metric"])
        entry: dict[str, Any] = {
            "value": float(r["value"]),
            "unit": str(r["unit"]),
        }
        if cfg is not None:
            entry["baseline_mean"] = cfg.baseline_mean
            entry["baseline_std"] = cfg.baseline_std
            entry["z_score"] = _compute_z_score(float(r["value"]), cfg.baseline_mean, cfg.baseline_std)
            entry["threshold"] = cfg.high_threshold
        snapshot_readings[sensor_id] = entry

    return {
        "window_seconds": window_seconds,
        "readings": snapshot_readings,
    }


def evaluate_alarm_rules(
    readings: list[dict[str, Any]],
    window_seconds: int = 300,
    metric_rules: dict[str, MetricRuleConfig] | None = None,
) -> list[dict[str, Any]]:
    """
    Evaluates the 3 Sprint 1 alarm rules per asset:
      1. THRESHOLD: latest reading breaches high/critical threshold.
      2. DELTA_SIGMA: z-score vs. baseline >= delta_sigma_limit (3 sigma).
      3. WINDOW: rolling window average over >= window_min_samples exceeds warning threshold.
    Returns Alarm dicts conforming to packages/schemas/alarm.v1.json.
    """
    rules = metric_rules or DEFAULT_METRIC_RULES
    by_asset: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in readings:
        by_asset[str(r["asset_id"])].append(r)

    emitted: list[dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    for asset_id, asset_readings in by_asset.items():
        snapshot = build_signal_snapshot(
            asset_readings, window_seconds=window_seconds, metric_rules=rules
        )
        by_sensor: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in asset_readings:
            by_sensor[r["sensor_id"]].append(r)

        triggered_keys: set[tuple[str, str]] = set()

        for sensor_id, sensor_rows in by_sensor.items():
            sensor_rows_sorted = sorted(sensor_rows, key=lambda x: str(x.get("recorded_at", "")))
            latest = sensor_rows_sorted[-1]
            metric = latest["metric"]
            cfg = rules.get(metric)
            if cfg is None:
                continue

            latest_val = float(latest["value"])
            z_score = _compute_z_score(latest_val, cfg.baseline_mean, cfg.baseline_std)
            triggered_at = str(latest.get("recorded_at") or now_iso)

            # Rule 1: THRESHOLD
            if latest_val >= cfg.high_threshold:
                severity = "CRITICAL" if latest_val >= cfg.critical_threshold else "HIGH"
                key = ("THRESHOLD", metric)
                if key not in triggered_keys:
                    triggered_keys.add(key)
                    emitted.append(
                        {
                            "schema_version": "1.0.0",
                            "alarm_id": str(uuid4()),
                            "asset_id": asset_id,
                            "severity": severity,
                            "rule_type": "THRESHOLD",
                            "rule_name": f"{metric}_threshold_breach",
                            "triggered_at": triggered_at,
                            "status": "OPEN",
                            "signal_snapshot": snapshot,
                        }
                    )

            # Rule 2: DELTA_SIGMA
            if abs(z_score) >= cfg.delta_sigma_limit:
                severity = "CRITICAL" if abs(z_score) >= 5.0 else "HIGH"
                key = ("DELTA_SIGMA", metric)
                if key not in triggered_keys:
                    triggered_keys.add(key)
                    emitted.append(
                        {
                            "schema_version": "1.0.0",
                            "alarm_id": str(uuid4()),
                            "asset_id": asset_id,
                            "severity": severity,
                            "rule_type": "DELTA_SIGMA",
                            "rule_name": f"{metric}_delta_sigma_anomaly",
                            "triggered_at": triggered_at,
                            "status": "OPEN",
                            "signal_snapshot": snapshot,
                        }
                    )

            # Rule 3: WINDOW (sustained elevated mean over >= window_min_samples)
            if len(sensor_rows_sorted) >= cfg.window_min_samples:
                window_vals = [float(x["value"]) for x in sensor_rows_sorted[-cfg.window_min_samples :]]
                window_mean = sum(window_vals) / len(window_vals)
                if window_mean >= cfg.window_warning_threshold:
                    key = ("WINDOW", metric)
                    if key not in triggered_keys:
                        triggered_keys.add(key)
                        emitted.append(
                            {
                                "schema_version": "1.0.0",
                                "alarm_id": str(uuid4()),
                                "asset_id": asset_id,
                                "severity": "WARNING",
                                "rule_type": "WINDOW",
                                "rule_name": f"{metric}_sustained_window_elevation",
                                "triggered_at": triggered_at,
                                "status": "OPEN",
                                "signal_snapshot": snapshot,
                            }
                        )

    return emitted
