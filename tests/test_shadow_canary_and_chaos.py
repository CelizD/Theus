import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from uuid import uuid4

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = Path(__file__).parent / "fixtures"
SAMPLE_ALARM = json.loads((FIXTURES_DIR / "alarm_vibration.json").read_text(encoding="utf-8"))
PILOT_ASSET_ID = "11111111-1111-4111-8111-111111111101"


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


audit_mods = _load_package("audit_s67", ROOT / "services" / "audit-service" / "app", ["db", "main"])
qss_mods = _load_package("qss_s67", ROOT / "services" / "qss-connector" / "app", ["db", "main"])
orch_mods = _load_package(
    "orch_s67", ROOT / "services" / "agent-orchestrator" / "app", ["knowledge", "graph", "main"]
)


def test_sprint6_shadow_report_calculates_agreement_and_canary_readiness() -> None:
    audit_client = TestClient(
        audit_mods["main"].create_app(repository=audit_mods["db"].InMemoryAuditRepository())
    )

    # Record 10 low-risk comparisons: 9 matching, 1 mismatch -> 90% >= 80%
    for idx in range(10):
        human_fm = "FM-BRG-001" if idx < 9 else "FM-MIS-002"
        resp = audit_client.post(
            "/v1/shadow-comparisons",
            json={
                "decision_id": str(uuid4()),
                "asset_id": PILOT_ASSET_ID,
                "agent_failure_mode": "FM-BRG-001",
                "human_failure_mode": human_fm,
                "agent_would_create_wo": True,
                "human_created_wo": True,
                "risk_tier": "LOW",
                "recorded_by": "sme.confiabilidad@vorantheus.com",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["matched"] is (idx < 9)

    report = audit_client.get("/v1/shadow-report").json()
    assert report["total_comparisons"] == 10
    assert report["matched_comparisons"] == 9
    assert report["low_risk_agreement_rate"] == 0.9
    assert report["ready_for_canary"] is True


def test_sprint7_canary_5_percent_routes_deterministically() -> None:
    qss_repo = qss_mods["db"].InMemoryWorkOrderRepository()
    qss_client = TestClient(qss_mods["main"].create_app(repository=qss_repo))
    orch_client = TestClient(
        orch_mods["main"].create_app(
            audit_persister=lambda _: True,
            qss_submitter=lambda wo: qss_client.post("/v1/work-orders", json=wo).json()["work_order"],
            shadow_mode=True,
            canary_percentage=5,
        )
    )

    canary_count = 0
    shadow_count = 0
    for i in range(200):
        alarm = {**SAMPLE_ALARM, "alarm_id": f"22222222-2222-4222-8222-{i:012d}"}
        resp = orch_client.post(
            "/v1/agent-runs",
            json={"alarm": alarm, "mode": "PENDING_APPROVAL", "autonomy_level": 1},
        )
        assert resp.status_code == 201
        body = resp.json()
        if body["canary_selected"]:
            canary_count += 1
            assert body["effective_mode"] == "PENDING_APPROVAL"
            assert body["work_order"] is not None
            assert body["work_order"]["status"] == "PENDING_APPROVAL"
        else:
            shadow_count += 1
            assert body["effective_mode"] == "SHADOW"
            assert body["work_order"] is None

    assert 1 <= canary_count <= 25, f"Expected ~5% of 200 alarms in canary, got {canary_count}"
    assert canary_count + shadow_count == 200
    assert qss_client.get("/v1/work-orders").json()["count"] == canary_count


def test_chaos_qss_outage_escalates_to_human_after_auditing() -> None:
    def _failing_qss(_wo):
        raise RuntimeError("QSS API 503 Service Unavailable")

    orch_client = TestClient(
        orch_mods["main"].create_app(
            audit_persister=lambda _: True,
            qss_submitter=_failing_qss,
            shadow_mode=False,
        )
    )
    resp = orch_client.post(
        "/v1/agent-runs",
        json={"alarm": SAMPLE_ALARM, "mode": "PENDING_APPROVAL", "autonomy_level": 1},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["audit_persisted"] is True
    assert body["work_order"] is None
    assert body["escalate_to_human"] is True
    assert body["safe_default_reason"] == "QSS_CONNECTOR_UNAVAILABLE"


def test_chaos_audit_outage_blocks_qss_write() -> None:
    qss_called = False

    def _failing_audit(_decision):
        raise RuntimeError("Postgres connection refused")

    def _qss_spy(_wo):
        nonlocal qss_called
        qss_called = True
        return {}

    orch_client = TestClient(
        orch_mods["main"].create_app(
            audit_persister=_failing_audit,
            qss_submitter=_qss_spy,
            shadow_mode=False,
        )
    )
    resp = orch_client.post(
        "/v1/agent-runs",
        json={"alarm": SAMPLE_ALARM, "mode": "PENDING_APPROVAL", "autonomy_level": 1},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert qss_called is False, "QSS must NEVER be called when audit persistence fails"
    assert body["work_order"] is None
    assert body["escalate_to_human"] is True
    assert body["safe_default_reason"] == "AUDIT_SERVICE_UNAVAILABLE"


def test_chaos_llm_pipeline_outage_escalates_safely() -> None:
    def _failing_pipeline(**_kwargs):
        raise RuntimeError("LLM provider timeout")

    orch_client = TestClient(
        orch_mods["main"].create_app(
            audit_persister=lambda _: True,
            qss_submitter=lambda _: {},
            pipeline_runner=_failing_pipeline,
            shadow_mode=False,
        )
    )
    resp = orch_client.post(
        "/v1/agent-runs",
        json={"alarm": SAMPLE_ALARM, "mode": "PENDING_APPROVAL", "autonomy_level": 1},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["work_order"] is None
    assert body["escalate_to_human"] is True
    assert body["safe_default_reason"] == "AGENT_PIPELINE_ERROR"
    assert body["validation"]["allow_qss_write"] is False


def test_regression_100_historical_alarms_meet_all_mvp_invariants() -> None:
    """
    Mandatory pre-pilot regression suite:
    100 historical alarms -> 100% schema_ok, 0 WOs without dual evidence,
    0 WOs created outside PENDING_APPROVAL.
    """
    qss_client = TestClient(
        qss_mods["main"].create_app(repository=qss_mods["db"].InMemoryWorkOrderRepository())
    )
    orch_client = TestClient(
        orch_mods["main"].create_app(
            audit_persister=lambda _: True,
            qss_submitter=lambda wo: qss_client.post("/v1/work-orders", json=wo).json()["work_order"],
            shadow_mode=False,
        )
    )

    cases = [
        (8.5, 90.0, "FM-BRG-001"),
        (3.1, 79.0, "FM-LUB-005"),
        (5.5, 65.0, "FM-MIS-002"),
        (3.5, 62.0, "FM-CAV-004"),
    ]
    for i in range(100):
        vib, temp, expected_fm = cases[i % 4]
        alarm = {
            **SAMPLE_ALARM,
            "alarm_id": str(uuid4()),
            "signal_snapshot": {
                "window_seconds": 300,
                "readings": {
                    "VIB-101A-DE-H": {"value": vib, "unit": "mm/s"},
                    "TMP-101A-BRG-DE": {"value": temp, "unit": "C"},
                },
            },
        }
        resp = orch_client.post(
            "/v1/agent-runs",
            json={"alarm": alarm, "mode": "PENDING_APPROVAL", "autonomy_level": 1},
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["validation"]["schema_ok"] is True
        assert body["decision"]["diagnosis"]["failure_mode_code"] == expected_fm
        source_types = {e["source_type"] for e in body["decision"]["evidence"]}
        assert "ALARM" in source_types
        assert bool(source_types & {"HISTORICAL_WO", "MANUAL_DOC"})
        assert body["work_order"]["status"] == "PENDING_APPROVAL"
