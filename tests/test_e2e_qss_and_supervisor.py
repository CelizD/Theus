import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from uuid import uuid4

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = Path(__file__).parent / "fixtures"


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


audit_mods = _load_package("audit_e2e", ROOT / "services" / "audit-service" / "app", ["db", "main"])
qss_mods = _load_package("qss_e2e", ROOT / "services" / "qss-connector" / "app", ["db", "main"])
orch_mods = _load_package(
    "orch_e2e", ROOT / "services" / "agent-orchestrator" / "app", ["knowledge", "graph", "main"]
)
dash_mods = _load_package("dash_e2e", ROOT / "services" / "dashboard-api" / "app", ["main"])

SAMPLE_ALARM = json.loads((FIXTURES_DIR / "alarm_vibration.json").read_text(encoding="utf-8"))
SAMPLE_WO = json.loads((FIXTURES_DIR / "work_order_pending.json").read_text(encoding="utf-8"))


def _build_e2e_clients():
    audit_client = TestClient(
        audit_mods["main"].create_app(repository=audit_mods["db"].InMemoryAuditRepository())
    )
    qss_client = TestClient(
        qss_mods["main"].create_app(repository=qss_mods["db"].InMemoryWorkOrderRepository())
    )

    def _persist_audit(decision: dict) -> bool:
        return audit_client.post("/v1/agent-decisions", json=decision).status_code == 201

    def _submit_qss(work_order: dict):
        resp = qss_client.post("/v1/work-orders", json=work_order)
        assert resp.status_code in (200, 201)
        return resp.json()["work_order"]

    orch_client = TestClient(
        orch_mods["main"].create_app(audit_persister=_persist_audit, qss_submitter=_submit_qss)
    )
    dash_client = TestClient(
        dash_mods["main"].create_app(
            decisions_fetcher=lambda params: audit_client.get("/v1/agent-decisions", params=params).json(),
            alarms_fetcher=lambda params: {"items": [SAMPLE_ALARM], "count": 1},
            work_orders_fetcher=lambda params: qss_client.get("/v1/work-orders", params=params).json(),
            work_order_approver=lambda decision_id, approved_by: qss_client.post(
                f"/v1/work-orders/by-decision/{decision_id}/approve",
                json={"approved_by": approved_by},
            ).json(),
            work_order_rejecter=lambda decision_id, rejected_by, reason: qss_client.post(
                f"/v1/work-orders/by-decision/{decision_id}/reject",
                json={"rejected_by": rejected_by, "reason": reason},
            ).json(),
        )
    )
    return audit_client, qss_client, orch_client, dash_client


def test_e2e_alarm_to_5_agents_to_pending_wo_to_human_approval() -> None:
    """
    Full MVP E2E:
    Alarm -> 5 agents (Diagnostic, RUL, Spare Parts, Scheduling, Supervisor)
    -> 3-level validation -> Audit -> QSS WorkOrder PENDING_APPROVAL
    -> Planner approves via dashboard-api -> WorkOrder APPROVED with audit trail.
    """
    _, qss_client, orch_client, dash_client = _build_e2e_clients()

    run_resp = orch_client.post(
        "/v1/agent-runs",
        json={
            "alarm": SAMPLE_ALARM,
            "asset_criticality": "CRITICAL",
            "has_redundancy": False,
            "mode": "PENDING_APPROVAL",
            "autonomy_level": 1,
        },
    )
    assert run_resp.status_code == 201
    body = run_resp.json()

    assert body["trace"] == [
        "diagnostic_agent",
        "rul_agent",
        "spare_parts_agent",
        "scheduling_agent",
        "supervisor_agent",
        "validation_pipeline",
        "qss_connector",
    ]
    assert body["audit_persisted"] is True
    assert body["validation"]["validation_status"] == "PASSED"
    assert body["validation"]["allow_qss_write"] is True
    assert body["decision"]["rul_estimate"]["method"] == "WEIBULL"
    assert body["decision"]["rul_estimate"]["p10_hours"] < body["decision"]["rul_estimate"]["p50_hours"]
    assert body["work_order"]["status"] == "PENDING_APPROVAL"
    assert body["work_order"]["created_by_actor"] == "AGENT"

    decision_id = body["decision"]["decision_id"]

    # Planner approves via dashboard-api (exclusive approval endpoint)
    approve_resp = dash_client.post(
        f"/v1/agent-decisions/{decision_id}/approve",
        json={"approved_by": "ing.martinez@vorantheus.com"},
    )
    assert approve_resp.status_code == 200
    approved_wo = approve_resp.json()["work_order"]
    assert approved_wo["status"] == "APPROVED"
    assert approved_wo["approved_by"] == "ing.martinez@vorantheus.com"
    assert approved_wo["approved_at"] is not None

    # Verify KPI summary reflects the approved WO
    summary = dash_client.get("/v1/summary").json()
    assert summary["approved_work_orders"] == 1
    assert summary["pending_work_orders"] == 0


def test_planner_can_reject_pending_work_order_with_reason() -> None:
    _, _, orch_client, dash_client = _build_e2e_clients()
    alarm = {**SAMPLE_ALARM, "alarm_id": str(uuid4())}

    run_body = orch_client.post(
        "/v1/agent-runs",
        json={"alarm": alarm, "mode": "PENDING_APPROVAL", "autonomy_level": 1},
    ).json()
    decision_id = run_body["decision"]["decision_id"]

    reject_resp = dash_client.post(
        f"/v1/agent-decisions/{decision_id}/reject",
        json={
            "rejected_by": "ing.lopez@vorantheus.com",
            "reason": "Sensor de vibración en recalibración programada.",
        },
    )
    assert reject_resp.status_code == 200
    rejected_wo = reject_resp.json()["work_order"]
    assert rejected_wo["status"] == "REJECTED"
    assert "recalibración" in rejected_wo["rejection_reason"]


def test_qss_connector_enforces_idempotency_and_blocks_agent_approved_wo() -> None:
    qss_client = TestClient(
        qss_mods["main"].create_app(repository=qss_mods["db"].InMemoryWorkOrderRepository())
    )

    # 1. Security test: AGENT attempting to create APPROVED WO must be rejected (403)
    malicious_wo = {**SAMPLE_WO, "work_order_id": str(uuid4()), "status": "APPROVED"}
    sec_resp = qss_client.post("/v1/work-orders", json=malicious_wo)
    assert sec_resp.status_code == 403

    # 2. Idempotency test: same idempotency_key returns existing WO without duplicating
    first = qss_client.post("/v1/work-orders", json=SAMPLE_WO)
    assert first.status_code == 201
    assert first.json()["created"] is True

    second = qss_client.post(
        "/v1/work-orders",
        json={**SAMPLE_WO, "work_order_id": str(uuid4())},  # Same idempotency_key
    )
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert second.json()["work_order"]["work_order_id"] == first.json()["work_order"]["work_order_id"]
    assert qss_client.get("/v1/work-orders").json()["count"] == 1


def test_supervisor_policy_blocks_friday_shutdown_without_redundancy() -> None:
    _, _, orch_client, _ = _build_e2e_clients()
    # Thursday 2026-12-10 04:00Z + ~32h lead time lands on Friday 2026-12-11 12:00Z
    thursday = datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc).isoformat()
    resp = orch_client.post(
        "/v1/agent-runs",
        json={
            "alarm": SAMPLE_ALARM,
            "asset_criticality": "CRITICAL",
            "has_redundancy": False,
            "mode": "PENDING_APPROVAL",
            "autonomy_level": 1,
            "reference_time": thursday,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    start_dt = datetime.fromisoformat(body["scheduled_window"]["start_at"].replace("Z", "+00:00"))
    assert start_dt.weekday() == 0  # Shifted from Friday to Monday
    assert any("viernes" in note.lower() for note in body["policy_notes"])


def test_shadow_mode_audits_without_writing_to_qss() -> None:
    _, qss_client, orch_client, _ = _build_e2e_clients()
    resp = orch_client.post(
        "/v1/agent-runs",
        json={
            "alarm": SAMPLE_ALARM,
            "asset_criticality": "CRITICAL",
            "mode": "SHADOW",
            "autonomy_level": 1,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["audit_persisted"] is True
    assert body["validation"]["validation_status"] == "PASSED"
    assert body["validation"]["allow_qss_write"] is False
    assert body["work_order"] is None
    assert qss_client.get("/v1/work-orders").json()["count"] == 0
