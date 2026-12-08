import copy
import importlib.util
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = ROOT / "services" / "audit-service"

# Load audit-service modules cleanly without colliding with validation-service's `app` package
spec_db = importlib.util.spec_from_file_location("audit_app.db", AUDIT_DIR / "app" / "db.py")
audit_db = importlib.util.module_from_spec(spec_db)
sys.modules["audit_app"] = type(sys)("audit_app")
sys.modules["audit_app.db"] = audit_db
spec_db.loader.exec_module(audit_db)

spec_main = importlib.util.spec_from_file_location("audit_app.main", AUDIT_DIR / "app" / "main.py")
audit_main = importlib.util.module_from_spec(spec_main)
sys.modules["audit_app.main"] = audit_main
spec_main.loader.exec_module(audit_main)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
VALID_DECISION = json.loads((FIXTURES_DIR / "agent_decision_valid.json").read_text(encoding="utf-8"))


def test_sprint0_acceptance_post_agent_decision_validates_and_persists() -> None:
    """Sprint 0 acceptance criterion: POST /v1/agent-decisions validates schema and persists in audit-service."""
    repo = audit_db.InMemoryAuditRepository()
    client = TestClient(audit_main.create_app(repository=repo))

    resp = client.post("/v1/agent-decisions", json=VALID_DECISION)
    assert resp.status_code == 201
    body = resp.json()
    assert body["validation"]["schema_ok"] is True
    assert body["validation"]["validation_status"] == "PASSED"
    assert body["decision"]["decision_id"] == VALID_DECISION["decision_id"]

    # Must be queryable back from the audit log
    get_resp = client.get(f"/v1/agent-decisions/{VALID_DECISION['decision_id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["failure_mode_code"] == "FM-BRG-001"

    # Duplicate decision_id must be rejected (append-only)
    dup_resp = client.post("/v1/agent-decisions", json=VALID_DECISION)
    assert dup_resp.status_code == 409


def test_blocked_decision_is_still_audited_with_safe_default() -> None:
    repo = audit_db.InMemoryAuditRepository()
    client = TestClient(audit_main.create_app(repository=repo))

    payload = copy.deepcopy(VALID_DECISION)
    payload["decision_id"] = "33333333-3333-4333-8333-333333333302"
    payload["confidence"] = 0.55

    resp = client.post("/v1/agent-decisions", json=payload)
    assert resp.status_code == 201
    body = resp.json()
    assert body["validation"]["validation_status"] == "BLOCKED"
    assert body["validation"]["allow_qss_write"] is False
    assert body["validation"]["escalate_to_human"] is True
    assert body["decision"]["validation_status"] == "BLOCKED"


def test_invalid_schema_returns_422_and_is_not_persisted() -> None:
    repo = audit_db.InMemoryAuditRepository()
    client = TestClient(audit_main.create_app(repository=repo))

    payload = copy.deepcopy(VALID_DECISION)
    payload["autonomy_level"] = 3  # Forbidden by Level 1 schema

    resp = client.post("/v1/agent-decisions", json=payload)
    assert resp.status_code == 422
    assert resp.json()["detail"]["validation"]["schema_ok"] is False
    assert client.get("/v1/agent-decisions").json()["count"] == 0
