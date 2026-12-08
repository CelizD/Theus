import json
from pathlib import Path

import pytest
from vorantheus_rules import SchemaRegistry

FIXTURES_DIR = Path(__file__).parent / "fixtures"
REGISTRY = SchemaRegistry()


@pytest.mark.parametrize(
    ("schema_file", "fixture_file"),
    [
        ("asset.v1.json", "asset_pilot.json"),
        ("alarm.v1.json", "alarm_vibration.json"),
        ("failure-mode.v1.json", "failure_mode_bearing.json"),
        ("work-order.v1.json", "work_order_pending.json"),
        ("agent-decision.v1.json", "agent_decision_valid.json"),
    ],
)
def test_v1_fixtures_conform_to_schemas(schema_file: str, fixture_file: str) -> None:
    payload = json.loads((FIXTURES_DIR / fixture_file).read_text(encoding="utf-8"))
    errors = REGISTRY.validate(schema_file, payload)
    assert errors == [], f"Unexpected schema errors for {fixture_file}: {errors}"


def test_agent_decision_rejects_autonomy_level_3_at_schema_level() -> None:
    payload = json.loads((FIXTURES_DIR / "agent_decision_valid.json").read_text(encoding="utf-8"))
    payload["autonomy_level"] = 3
    errors = REGISTRY.validate("agent-decision.v1.json", payload)
    assert errors, "Autonomy level 3 must be rejected by JSON Schema"


def test_agent_decision_rejects_approved_proposed_work_order_at_schema_level() -> None:
    payload = json.loads((FIXTURES_DIR / "agent_decision_valid.json").read_text(encoding="utf-8"))
    payload["proposed_work_order"]["status"] = "APPROVED"
    errors = REGISTRY.validate("agent-decision.v1.json", payload)
    assert errors, "Proposed WorkOrder in status APPROVED must be rejected by JSON Schema"
