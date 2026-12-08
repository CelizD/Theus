import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from fastapi.testclient import TestClient
from vorantheus_rules import SchemaRegistry

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = SchemaRegistry()


def _load_package(alias: str, app_dir: Path, modules: list[str]) -> dict[str, ModuleType]:
    pkg = ModuleType(alias)
    pkg.__path__ = [str(app_dir)]
    sys.modules[alias] = pkg
    loaded: dict[str, ModuleType] = {}
    for mod_name in modules:
        full_name = f"{alias}.{mod_name}"
        spec = importlib.util.spec_from_file_location(full_name, app_dir / f"{mod_name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = mod
        spec.loader.exec_module(mod)
        loaded[mod_name] = mod
    return loaded


ingest_mods = _load_package(
    "ingest_app",
    ROOT / "services" / "ingest-api" / "app",
    ["models", "db", "main", "simulator"],
)
alarm_mods = _load_package(
    "alarm_app",
    ROOT / "services" / "alarm-service" / "app",
    ["rules", "db", "main"],
)

PILOT_ASSET_ID = ingest_mods["simulator"].PILOT_ASSET_ID


def test_normal_readings_emit_no_alarms() -> None:
    readings = [
        {
            "asset_id": PILOT_ASSET_ID,
            "sensor_id": "VIB-101A-DE-H",
            "metric": "vibration_rms_mm_s",
            "value": 2.9,
            "unit": "mm/s",
            "recorded_at": "2026-12-06T18:00:00Z",
        },
        {
            "asset_id": PILOT_ASSET_ID,
            "sensor_id": "TMP-101A-BRG-DE",
            "metric": "bearing_temp_c",
            "value": 62.5,
            "unit": "C",
            "recorded_at": "2026-12-06T18:00:00Z",
        },
    ]
    alarms = alarm_mods["rules"].evaluate_alarm_rules(readings)
    assert alarms == []


def test_window_rule_triggers_on_sustained_elevation() -> None:
    # Below high_threshold (7.1) and below 3-sigma (5.0), but 3 consecutive readings >= 4.5 mm/s
    readings = [
        {
            "asset_id": PILOT_ASSET_ID,
            "sensor_id": "VIB-101A-DE-H",
            "metric": "vibration_rms_mm_s",
            "value": val,
            "unit": "mm/s",
            "recorded_at": f"2026-12-06T18:0{i}:00Z",
        }
        for i, val in enumerate([4.6, 4.7, 4.8])
    ]
    alarms = alarm_mods["rules"].evaluate_alarm_rules(readings)
    rule_types = {a["rule_type"] for a in alarms}
    assert "WINDOW" in rule_types
    for alarm in alarms:
        assert REGISTRY.validate("alarm.v1.json", alarm) == []


def test_delta_sigma_rule_triggers_independently_of_threshold() -> None:
    # baseline_mean=2.9, baseline_std=0.7 -> 5.2 mm/s gives z=3.29 (>= 3.0) but < 7.1 threshold
    readings = [
        {
            "asset_id": PILOT_ASSET_ID,
            "sensor_id": "VIB-101A-DE-H",
            "metric": "vibration_rms_mm_s",
            "value": 5.2,
            "unit": "mm/s",
            "recorded_at": "2026-12-06T18:05:00Z",
        }
    ]
    alarms = alarm_mods["rules"].evaluate_alarm_rules(readings)
    assert len(alarms) == 1
    assert alarms[0]["rule_type"] == "DELTA_SIGMA"
    assert alarms[0]["signal_snapshot"]["readings"]["VIB-101A-DE-H"]["z_score"] >= 3.0
    assert REGISTRY.validate("alarm.v1.json", alarms[0]) == []


def test_sprint1_acceptance_simulated_vibration_generates_alarm_with_full_snapshot() -> None:
    """
    Sprint 1 acceptance criterion:
    Simulated vibration/temperature telemetry ingested via POST /v1/telemetry
    generates Alarm(s) with complete signal_snapshot conforming to alarm.v1.json.
    """
    alarm_repo = alarm_mods["db"].InMemoryAlarmRepository()
    alarm_client = TestClient(alarm_mods["main"].create_app(repository=alarm_repo))

    def _forward_to_alarm_service(readings):
        resp = alarm_client.post(
            "/v1/alarms/evaluate",
            json={"readings": [r.model_dump(mode="json") for r in readings]},
        )
        assert resp.status_code == 200
        return resp.json()["triggered_alarms"]

    telemetry_repo = ingest_mods["db"].InMemoryTelemetryRepository()
    ingest_client = TestClient(
        ingest_mods["main"].create_app(
            repository=telemetry_repo,
            enable_mqtt=False,
            alarm_notifier=_forward_to_alarm_service,
        )
    )

    simulated_batch = ingest_mods["simulator"].generate_vibration_fault_sequence()
    ingest_resp = ingest_client.post("/v1/telemetry", json={"readings": simulated_batch})
    assert ingest_resp.status_code == 202
    body = ingest_resp.json()
    assert body["ingested"] == len(simulated_batch)
    assert len(body["triggered_alarms"]) >= 2

    # Verify every emitted alarm conforms to alarm.v1.json and has full signal_snapshot
    rule_types = set()
    for alarm in body["triggered_alarms"]:
        assert REGISTRY.validate("alarm.v1.json", alarm) == []
        rule_types.add(alarm["rule_type"])
        snapshot_readings = alarm["signal_snapshot"]["readings"]
        assert "VIB-101A-DE-H" in snapshot_readings
        assert "TMP-101A-BRG-DE" in snapshot_readings
        assert snapshot_readings["VIB-101A-DE-H"]["value"] == 8.4
        assert snapshot_readings["TMP-101A-BRG-DE"]["value"] == 89.5

    assert {"THRESHOLD", "DELTA_SIGMA"}.issubset(rule_types)

    # Verify alarms are persisted and queryable via GET /v1/alarms
    listed = alarm_client.get("/v1/alarms", params={"asset_id": PILOT_ASSET_ID})
    assert listed.status_code == 200
    assert listed.json()["count"] == len(body["triggered_alarms"])


def test_post_alarms_rejects_invalid_schema() -> None:
    alarm_repo = alarm_mods["db"].InMemoryAlarmRepository()
    alarm_client = TestClient(alarm_mods["main"].create_app(repository=alarm_repo))
    resp = alarm_client.post("/v1/alarms", json={"alarm_id": "not-a-uuid"})
    assert resp.status_code == 422
