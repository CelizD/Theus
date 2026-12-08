from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .business_rules import RuleViolation, evaluate_business_rules
from .schema_validator import SchemaRegistry


@dataclass(frozen=True)
class ValidationViolation:
    level: int
    rule_code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ValidationOutcome:
    schema_ok: bool
    business_rules_ok: bool
    validation_status: str  # PASSED | BLOCKED
    allow_qss_write: bool
    escalate_to_human: bool
    safe_default_action: str | None
    violations: list[ValidationViolation]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_ok": self.schema_ok,
            "business_rules_ok": self.business_rules_ok,
            "validation_status": self.validation_status,
            "allow_qss_write": self.allow_qss_write,
            "escalate_to_human": self.escalate_to_human,
            "safe_default_action": self.safe_default_action,
            "violations": [v.to_dict() for v in self.violations],
        }


def run_validation_pipeline(
    decision: dict[str, Any],
    registry: SchemaRegistry | None = None,
    known_failure_modes: Iterable[str] | None = None,
) -> ValidationOutcome:
    """
    Runs the 3-level validation pipeline for an AgentDecision:
      - Level 1: JSON Schema v1 contract validation.
      - Level 2: Reliability & governance business rules.
      - Level 3: Safe-default escalation to human planner (never writes to QSS).
    """
    schema_registry = registry or SchemaRegistry()

    # Level 1: JSON Schema
    schema_errors = schema_registry.validate("agent-decision.v1.json", decision)
    if schema_errors:
        return ValidationOutcome(
            schema_ok=False,
            business_rules_ok=False,
            validation_status="BLOCKED",
            allow_qss_write=False,
            escalate_to_human=True,
            safe_default_action="ESCALATE_TO_PLANNER_NO_QSS_WRITE",
            violations=[
                ValidationViolation(level=1, rule_code="SCHEMA_VALIDATION_ERROR", message=err)
                for err in schema_errors
            ],
        )

    # Level 2: Business Rules
    rule_violations: list[RuleViolation] = evaluate_business_rules(
        decision, known_failure_modes=known_failure_modes
    )
    if rule_violations:
        # Level 3: Safe-default
        return ValidationOutcome(
            schema_ok=True,
            business_rules_ok=False,
            validation_status="BLOCKED",
            allow_qss_write=False,
            escalate_to_human=True,
            safe_default_action="ESCALATE_TO_PLANNER_NO_QSS_WRITE",
            violations=[
                ValidationViolation(level=v.level, rule_code=v.rule_code, message=v.message)
                for v in rule_violations
            ],
        )

    # Passed Level 1 & Level 2 — allow QSS write ONLY in PENDING_APPROVAL mode with proposed WO
    can_write_qss = (
        decision.get("mode") == "PENDING_APPROVAL"
        and decision.get("proposed_work_order") is not None
    )
    return ValidationOutcome(
        schema_ok=True,
        business_rules_ok=True,
        validation_status="PASSED",
        allow_qss_write=can_write_qss,
        escalate_to_human=False,
        safe_default_action=None,
        violations=[],
    )
