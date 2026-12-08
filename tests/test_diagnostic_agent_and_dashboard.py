import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from uuid import uuid4

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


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


orchestrator_mods = _load_package(
    "orchestrator_app",
    ROOT / "services" / "agent-orchestrator" / "app",
    ["knowledge", "graph", "main"],
)
dashboard_mods = _load_package(
    "dashboard_app",
    ROOT / "services" / "dashboard-api" / "app",
    ["main"],
)
audit_mods = _load_package(
    "audit_app_s2",
    ROOT / "services" / "audit-service" / "app",
    ["db", "main"],
)

PILOT_ASSET_ID = "11111111-1111-4111-8111-111111111101"


def _make_test_alarm(index: int) -> dict:
    # Cycle through 4 distinct failure signatures across the 50 alarms
    variant = index % 4
    if variant == 0:
        vib, temp, rule_type = 8.2 + (index % 5) * 0.2, 88.0 + (index % 4), "THRESHOLD"
    elif variant == 1:
        vib, temp, rule_type = 3.2, 78.5 + (index % 5), "WINDOW"
    elif variant == 2:
        vib, temp, rule_type = 5.4 + (index % 3) * 0.3, 64.0, "DELTA_SIGMA"
    else:
        vib, temp, rule_type = 3.8, 63.0, "DELTA_SIGMA"

    return {
        "schema_version": "1.0.0",
        "alarm_id": str(uuid4()),
        "asset_id": PILOT_ASSET_ID,
        "severity": "HIGH",
        "rule_type": rule_type,
        "rule_name": f"synthetic_alarm_case_{index}",
        "triggered_at": "2026-12-06T18:30:00Z",
        "status": "OPEN",
        "signal_snapshot": {
            "window_seconds": 300,
            "readings": {
                "VIB-101A-DE-H": {"value": vib, "unit": "mm/s", "z_score": 4.2, "threshold": 7.1},
                "TMP-101A-BRG-DE": {"value": temp, "unit": "C", "z_score": 3.5, "threshold": 85.0},
            },
        },
    }


def test_sprint2_acceptance_50_alarms_generate_valid_decisions_with_dual_evidence() -> None:
    """
    Sprint 2 acceptance criterion:
    50 test alarms generate AgentDecisions with schema_ok=True, autonomy_level=0,
    dual evidence (ALARM + HISTORICAL_WO/MANUAL_DOC), persisted in audit-service
    and readable via dashboard-api.
    """
    audit_repo = audit_mods["db"].InMemoryAuditRepository()
    audit_client = TestClient(audit_mods["main"].create_app(repository=audit_repo))

    def _persist_decision(decision: dict) -> bool:
        resp = audit_client.post("/v1/agent-decisions", json=decision)
        return resp.status_code == 201

    orch_client = TestClient(
        orchestrator_mods["main"].create_app(audit_persister=_persist_decision)
    )

    seen_failure_modes: set[str] = set()
    for i in range(50):
        alarm = _make_test_alarm(i)
        resp = orch_client.post(
            "/v1/agent-runs",
            json={
                "alarm": alarm,
                "asset_criticality": "CRITICAL",
                "mode": "SUGGEST_ONLY",
                "autonomy_level": 0,
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        decision = body["decision"]
        validation = body["validation"]

        assert body["audit_persisted"] is True
        assert validation["schema_ok"] is True
        assert validation["validation_status"] == "PASSED"
        assert validation["allow_qss_write"] is False  # Read-only SUGGEST_ONLY mode
        assert decision["autonomy_level"] == 0
        assert decision["proposed_work_order"] is None

        source_types = {e["source_type"] for e in decision["evidence"]}
        assert "ALARM" in source_types
        assert bool(source_types & {"HISTORICAL_WO", "MANUAL_DOC"})
        seen_failure_modes.add(decision["diagnosis"]["failure_mode_code"])

    assert len(seen_failure_modes) >= 3

    # Verify dashboard-api serves all 50 decisions & summary KPIs
    dash_client = TestClient(
        dashboard_mods["main"].create_app(
            decisions_fetcher=lambda params: audit_client.get(
                "/v1/agent-decisions", params=params
            ).json(),
            alarms_fetcher=lambda params: {"items": [], "count": 0},
        )
    )
    summary = dash_client.get("/v1/summary").json()
    assert summary["total_decisions"] == 50
    assert summary["passed_decisions"] == 50
    assert summary["blocked_decisions"] == 0


def test_agent_runs_rejects_invalid_alarm_payload() -> None:
    orch_client = TestClient(
        orchestrator_mods["main"].create_app(audit_persister=lambda _: False)
    )
    resp = orch_client.post("/v1/agent-runs", json={"alarm": {"alarm_id": "bad"}})
    assert resp.status_code == 422
