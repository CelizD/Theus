import copy
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from vorantheus_rules import run_validation_pipeline

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "validation-service"))
from app.main import app as validation_app  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / "fixtures"
VALID_DECISION = json.loads((FIXTURES_DIR / "agent_decision_valid.json").read_text(encoding="utf-8"))


def test_valid_decision_passes_all_levels() -> None:
    outcome = run_validation_pipeline(copy.deepcopy(VALID_DECISION))
    assert outcome.schema_ok is True
    assert outcome.business_rules_ok is True
    assert outcome.validation_status == "PASSED"
    assert outcome.allow_qss_write is True
    assert outcome.escalate_to_human is False
    assert outcome.violations == []


def test_low_confidence_blocks_and_triggers_safe_default() -> None:
    payload = copy.deepcopy(VALID_DECISION)
    payload["confidence"] = 0.65
    outcome = run_validation_pipeline(payload)
    assert outcome.schema_ok is True
    assert outcome.validation_status == "BLOCKED"
    assert outcome.allow_qss_write is False
    assert outcome.escalate_to_human is True
    assert any(v.rule_code == "CONFIDENCE_BELOW_THRESHOLD" for v in outcome.violations)


def test_missing_corroborating_evidence_blocks() -> None:
    payload = copy.deepcopy(VALID_DECISION)
    payload["evidence"] = [payload["evidence"][0]]  # Only ALARM, no HISTORICAL_WO or MANUAL_DOC
    outcome = run_validation_pipeline(payload)
    assert outcome.schema_ok is True
    assert outcome.validation_status == "BLOCKED"
    assert outcome.allow_qss_write is False
    assert any(v.rule_code == "DUAL_EVIDENCE_REQUIRED" for v in outcome.violations)


def test_unknown_failure_mode_blocks() -> None:
    payload = copy.deepcopy(VALID_DECISION)
    payload["diagnosis"]["failure_mode_code"] = "FM-XYZ-999"
    outcome = run_validation_pipeline(payload)
    assert outcome.validation_status == "BLOCKED"
    assert any(v.rule_code == "FAILURE_MODE_NOT_FOUND" for v in outcome.violations)


def test_critical_asset_exceeding_autonomy_1_blocks() -> None:
    payload = copy.deepcopy(VALID_DECISION)
    payload["asset_criticality"] = "CRITICAL"
    payload["autonomy_level"] = 2
    outcome = run_validation_pipeline(payload)
    assert outcome.validation_status == "BLOCKED"
    assert any(v.rule_code == "CRITICAL_ASSET_AUTONOMY_EXCEEDED" for v in outcome.violations)


def test_shutdown_with_out_of_stock_parts_blocks() -> None:
    payload = copy.deepcopy(VALID_DECISION)
    payload["requires_shutdown"] = True
    payload["spare_parts"][0]["in_stock"] = False
    outcome = run_validation_pipeline(payload)
    assert outcome.validation_status == "BLOCKED"
    assert any(v.rule_code == "SPARE_PARTS_OUT_OF_STOCK" for v in outcome.violations)


def test_validation_service_http_endpoint() -> None:
    client = TestClient(validation_app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    resp = client.post("/v1/validate/agent-decision", json=VALID_DECISION)
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_ok"] is True
    assert body["validation_status"] == "PASSED"
    assert body["allow_qss_write"] is True
