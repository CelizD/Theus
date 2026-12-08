from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

MIN_CONFIDENCE = 0.70
CORROBORATING_EVIDENCE_TYPES = frozenset({"HISTORICAL_WO", "MANUAL_DOC"})
DEFAULT_FAILURE_MODE_CATALOG = frozenset(
    {
        "FM-BRG-001",
        "FM-MIS-002",
        "FM-UNB-003",
        "FM-CAV-004",
        "FM-LUB-005",
    }
)


@dataclass(frozen=True)
class RuleViolation:
    level: int
    rule_code: str
    message: str


def evaluate_business_rules(
    decision: dict[str, Any],
    known_failure_modes: Iterable[str] | None = None,
) -> list[RuleViolation]:
    """Level 2 business rules for AgentDecision."""
    catalog = (
        frozenset(known_failure_modes)
        if known_failure_modes is not None
        else DEFAULT_FAILURE_MODE_CATALOG
    )
    violations: list[RuleViolation] = []

    # Rule 2.1: Failure mode must exist in catalog
    fm_code = decision.get("diagnosis", {}).get("failure_mode_code")
    if fm_code not in catalog:
        violations.append(
            RuleViolation(
                level=2,
                rule_code="FAILURE_MODE_NOT_FOUND",
                message=f"Failure mode '{fm_code}' does not exist in active catalog.",
            )
        )

    # Rule 2.2: Dual evidence required (ALARM + HISTORICAL_WO or MANUAL_DOC)
    evidence_items = decision.get("evidence") or []
    source_types = {item.get("source_type") for item in evidence_items if isinstance(item, dict)}
    has_alarm = "ALARM" in source_types
    has_corroborating = bool(source_types & CORROBORATING_EVIDENCE_TYPES)
    if not (has_alarm and has_corroborating):
        violations.append(
            RuleViolation(
                level=2,
                rule_code="DUAL_EVIDENCE_REQUIRED",
                message=(
                    "Decision requires dual evidence: at least one ALARM source and one "
                    "corroborating source (HISTORICAL_WO or MANUAL_DOC)."
                ),
            )
        )

    # Rule 2.3: Minimum confidence >= 0.70
    confidence = decision.get("confidence", 0.0)
    if not isinstance(confidence, (int, float)) or confidence < MIN_CONFIDENCE:
        violations.append(
            RuleViolation(
                level=2,
                rule_code="CONFIDENCE_BELOW_THRESHOLD",
                message=f"Confidence {confidence} is below required minimum {MIN_CONFIDENCE:.2f}.",
            )
        )

    # Rule 2.4: Critical asset caps autonomy_level at 1; Level 3 forbidden globally in MVP
    autonomy_level = decision.get("autonomy_level", 0)
    criticality = decision.get("asset_criticality")
    if autonomy_level > 2:
        violations.append(
            RuleViolation(
                level=2,
                rule_code="AUTONOMY_LEVEL_FORBIDDEN",
                message=f"Autonomy level {autonomy_level} is not permitted in MVP (max 2).",
            )
        )
    if criticality == "CRITICAL" and autonomy_level > 1:
        violations.append(
            RuleViolation(
                level=2,
                rule_code="CRITICAL_ASSET_AUTONOMY_EXCEEDED",
                message=(
                    f"Asset criticality is CRITICAL; autonomy_level {autonomy_level} exceeds cap of 1."
                ),
            )
        )

    # Rule 2.5: If shutdown is required, all listed spare parts must be in stock
    if decision.get("requires_shutdown") is True:
        spare_parts = decision.get("spare_parts") or []
        out_of_stock = [
            p.get("part_code", "UNKNOWN")
            for p in spare_parts
            if isinstance(p, dict)
            and (
                not p.get("in_stock", False)
                or (
                    p.get("available_qty") is not None
                    and p.get("available_qty", 0) < p.get("quantity", 1)
                )
            )
        ]
        if out_of_stock:
            violations.append(
                RuleViolation(
                    level=2,
                    rule_code="SPARE_PARTS_OUT_OF_STOCK",
                    message=(
                        "Shutdown requires all spare parts in stock; unavailable parts: "
                        + ", ".join(out_of_stock)
                    ),
                )
            )

    # Rule 2.6: Proposed WorkOrder must strictly be PENDING_APPROVAL
    proposed_wo = decision.get("proposed_work_order")
    if isinstance(proposed_wo, dict) and proposed_wo.get("status") != "PENDING_APPROVAL":
        violations.append(
            RuleViolation(
                level=2,
                rule_code="WORK_ORDER_STATUS_FORBIDDEN",
                message="Agents may only propose WorkOrders in status PENDING_APPROVAL.",
            )
        )

    return violations
