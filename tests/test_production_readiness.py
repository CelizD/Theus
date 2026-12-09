import importlib.util
import json
import sys
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from vorantheus_qss import QssClient

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = Path(__file__).parent / "fixtures"
SAMPLE_ALARM = json.loads((FIXTURES_DIR / "alarm_vibration.json").read_text(encoding="utf-8"))
SAMPLE_WO = json.loads((FIXTURES_DIR / "work_order_pending.json").read_text(encoding="utf-8"))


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


orch_mods = _load_package(
    "orch_prod",
    ROOT / "services" / "agent-orchestrator" / "app",
    ["knowledge", "llm_client", "graph"],
)
qss_mods = _load_package(
    "qss_prod",
    ROOT / "services" / "qss-connector" / "app",
    ["db", "notifier", "main"],
)
dash_mods = _load_package(
    "dash_prod",
    ROOT / "services" / "dashboard-api" / "app",
    ["auth", "main"],
)


def test_llm_ollama_adapter_parses_structured_json_diagnosis() -> None:
    def _fake_post(_url, **_kwargs):
        content = json.dumps(
            {
                "failure_mode_code": "FM-BRG-001",
                "confidence": 0.92,
                "hypothesis": "Confirmado por Llama-3.2: fatiga de rodamiento DE.",
            }
        )
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": content}}]},
        )

    client = orch_mods["llm_client"].DiagnosticLLMClient(
        provider="ollama",
        base_url="http://ollama:11434/v1",
        model="llama3.2",
        http_post=_fake_post,
    )
    state = orch_mods["graph"].execute_diagnostic_pipeline(
        alarm=SAMPLE_ALARM,
        mode="PENDING_APPROVAL",
        autonomy_level=1,
        llm_client=client,
    )
    assert state.decision["diagnosis"]["failure_mode_code"] == "FM-BRG-001"
    assert state.decision["confidence"] == 0.92
    assert state.validation["validation_status"] == "PASSED"


def test_llm_malformed_json_degrades_safely_to_blocked() -> None:
    def _broken_post(_url, **_kwargs):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "not valid json"}}]},
        )

    client = orch_mods["llm_client"].DiagnosticLLMClient(
        provider="ollama",
        http_post=_broken_post,
    )
    state = orch_mods["graph"].execute_diagnostic_pipeline(
        alarm=SAMPLE_ALARM,
        mode="PENDING_APPROVAL",
        autonomy_level=1,
        llm_client=client,
    )
    assert state.validation["validation_status"] == "BLOCKED"
    assert state.validation["allow_qss_write"] is False
    assert state.validation["escalate_to_human"] is True


def test_qss_sdk_and_scoped_tokens_block_agent_from_approving() -> None:
    notified_events: list[tuple[str, dict]] = []
    qss_app = qss_mods["main"].create_app(
        repository=qss_mods["db"].InMemoryWorkOrderRepository(),
        agent_service_token="tok-agent-pending-only",
        planner_service_token="tok-planner-approve",
        notifier=lambda ev, payload: (notified_events.append((ev, payload)), True)[1],
    )
    test_client = TestClient(qss_app)

    # SDK hard guard: refuses to submit APPROVED WO
    sdk = QssClient(
        base_url="http://testserver",
        service_token="tok-agent-pending-only",
        http_client=test_client,
    )
    with pytest.raises(PermissionError):
        sdk.create_pending_work_order({**SAMPLE_WO, "status": "APPROVED"})

    # Agent token can create PENDING_APPROVAL WO & triggers planner notification
    created = sdk.create_pending_work_order(SAMPLE_WO)
    assert created["created"] is True
    assert len(notified_events) == 1
    assert notified_events[0][0] == "WORK_ORDER_PENDING_APPROVAL"

    # Agent token CANNOT approve the WO (403 Forbidden)
    bad_approve = test_client.post(
        f"/v1/work-orders/by-decision/{SAMPLE_WO['decision_id']}/approve",
        json={"approved_by": "spoofed-agent"},
        headers={"X-Service-Token": "tok-agent-pending-only"},
    )
    assert bad_approve.status_code == 403

    # Planner token CAN approve the WO
    good_approve = test_client.post(
        f"/v1/work-orders/by-decision/{SAMPLE_WO['decision_id']}/approve",
        json={"approved_by": "ing.martinez@vorantheus.com"},
        headers={"X-Service-Token": "tok-planner-approve"},
    )
    assert good_approve.status_code == 200
    assert good_approve.json()["work_order"]["status"] == "APPROVED"


def test_dashboard_jwt_rbac_and_sprint8_pilot_metrics() -> None:
    secret = "test-jwt-secret-32bytes"
    approved_calls: list[tuple[str, str]] = []

    dash_app = dash_mods["main"].create_app(
        decisions_fetcher=lambda _p: {"items": [], "count": 0},
        alarms_fetcher=lambda _p: {"items": [], "count": 0},
        work_orders_fetcher=lambda _p: {
            "items": [
                {"status": "APPROVED"},
                {"status": "APPROVED"},
                {"status": "APPROVED"},
                {"status": "REJECTED"},
            ],
            "count": 4,
        },
        shadow_report_fetcher=lambda: {
            "total_comparisons": 20,
            "low_risk_agreement_rate": 0.90,
            "ready_for_canary": True,
        },
        work_order_approver=lambda dec_id, actor: (
            approved_calls.append((dec_id, actor)),
            {"work_order": {"decision_id": dec_id, "status": "APPROVED", "approved_by": actor}},
        )[1],
        jwt_secret=secret,
        auth_required=True,
    )
    client = TestClient(dash_app)

    # 1. Missing JWT -> 401
    r_unauth = client.post("/v1/agent-decisions/dec-1/approve", json={})
    assert r_unauth.status_code == 401

    # 2. Wrong role (VIEWER) -> 403
    viewer_jwt = dash_mods["auth"].sign_hs256_jwt(
        {"sub": "viewer@vorantheus.com", "role": "VIEWER", "exp": time.time() + 300},
        secret,
    )
    r_forbidden = client.post(
        "/v1/agent-decisions/dec-1/approve",
        json={},
        headers={"Authorization": f"Bearer {viewer_jwt}"},
    )
    assert r_forbidden.status_code == 403

    # 3. Valid PLANNER JWT -> 200 with identity taken from JWT `sub`
    planner_jwt = dash_mods["auth"].sign_hs256_jwt(
        {"sub": "planner.real@vorantheus.com", "role": "PLANNER", "exp": time.time() + 300},
        secret,
    )
    r_ok = client.post(
        "/v1/agent-decisions/dec-1/approve",
        json={"approved_by": "ignored-spoof"},
        headers={"Authorization": f"Bearer {planner_jwt}"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["work_order"]["approved_by"] == "planner.real@vorantheus.com"
    assert approved_calls == [("dec-1", "planner.real@vorantheus.com")]

    # 4. Sprint 8 pilot metrics
    metrics = client.get("/v1/pilot-metrics").json()
    assert metrics["reviewed_work_orders"] == 4
    assert metrics["planner_acceptance_rate"] == 0.75
    assert metrics["estimated_downtime_hours_saved"] == 13.5
    assert metrics["shadow_low_risk_agreement_rate"] == 0.90
    assert metrics["ready_for_canary"] is True
