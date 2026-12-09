from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from vorantheus_rules import SchemaRegistry, run_validation_pipeline

from .knowledge import FAILURE_MODE_CATALOG, QSS_HISTORICAL_WOS
from .llm_client import DiagnosticLLMClient

_registry = SchemaRegistry()


@dataclass
class AgentGraphState:
    """Explicit state passed across the 5-agent reliability pipeline (LangGraph-compatible)."""

    run_id: str
    alarm: dict[str, Any]
    asset_criticality: str = "CRITICAL"
    has_redundancy: bool = False
    mode: str = "SUGGEST_ONLY"
    autonomy_level: int = 0
    reference_time: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Intermediate agent outputs
    vib_val: float | None = None
    temp_val: float | None = None
    signal_excerpt: str = ""
    failure_mode_code: str = ""
    confidence: float = 0.0
    hypothesis: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)
    rul_estimate: dict[str, Any] | None = None
    spare_parts: list[dict[str, Any]] = field(default_factory=list)
    scheduled_window: dict[str, str] | None = None
    policy_notes: list[str] = field(default_factory=list)

    # Final artifacts
    decision: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    audit_persisted: bool = False
    qss_work_order: dict[str, Any] | None = None
    trace: list[str] = field(default_factory=list)


def _extract_sensor_values(alarm: dict[str, Any]) -> tuple[float | None, float | None, str]:
    readings = alarm.get("signal_snapshot", {}).get("readings", {})
    vib_val: float | None = None
    temp_val: float | None = None
    parts: list[str] = []

    for sensor_id, data in readings.items():
        val = float(data["value"])
        unit = data.get("unit", "")
        z = data.get("z_score")
        z_str = f" (z={z})" if z is not None else ""
        parts.append(f"{sensor_id}={val} {unit}{z_str}")
        sid_upper = sensor_id.upper()
        if "VIB" in sid_upper or unit == "mm/s":
            vib_val = val if vib_val is None else max(vib_val, val)
        if "TMP" in sid_upper or "TEMP" in sid_upper or unit == "C":
            temp_val = val if temp_val is None else max(temp_val, val)

    excerpt = "; ".join(parts) if parts else f"Alarma {alarm.get('rule_name', 'unknown')}"
    return vib_val, temp_val, excerpt


def run_diagnostic_agent_node(
    state: AgentGraphState,
    llm_client: DiagnosticLLMClient | None = None,
) -> AgentGraphState:
    """Agent 1: Diagnostic Agent — maps signal_snapshot to FailureMode + dual evidence."""
    alarm = state.alarm
    vib_val, temp_val, signal_excerpt = _extract_sensor_values(alarm)
    state.vib_val = vib_val
    state.temp_val = temp_val
    state.signal_excerpt = signal_excerpt

    client = llm_client or DiagnosticLLMClient()
    llm_result: dict[str, Any] | None = None
    if client.enabled:
        try:
            llm_result = client.diagnose(
                alarm=alarm,
                failure_modes=FAILURE_MODE_CATALOG,
                historical_evidence=QSS_HISTORICAL_WOS,
            )
        except Exception:  # noqa: BLE001
            # Safe-default degradation: force low confidence so Level 2/3 blocks QSS write
            fm_code = "FM-BRG-001"
            confidence = 0.0
            hypothesis = "LLM no disponible o salida inválida; escalado a revisión humana."
            llm_result = {
                "failure_mode_code": fm_code,
                "confidence": confidence,
                "hypothesis": hypothesis,
            }

    if llm_result is not None:
        fm_code = str(llm_result["failure_mode_code"])
        confidence = float(llm_result["confidence"])
        hypothesis = str(llm_result.get("hypothesis") or "Diagnóstico asistido por LLM.")
    elif (vib_val is not None and vib_val >= 7.1) and (temp_val is not None and temp_val >= 80.0):
        fm_code = "FM-BRG-001"
        confidence = 0.89
        hypothesis = "Fatiga avanzada en pista de rodamiento DE evidenciada por vibración RMS elevada y alza térmica simultánea."
    elif (temp_val is not None and temp_val >= 75.0) and (vib_val is None or vib_val < 7.1):
        fm_code = "FM-LUB-005"
        confidence = 0.81
        hypothesis = "Degradación o nivel bajo de lubricante generando calentamiento progresivo sin impacto mecánico severo."
    elif vib_val is not None and vib_val >= 4.5:
        fm_code = "FM-MIS-002"
        confidence = 0.78
        hypothesis = "Desalineación de acople reflejada en vibración sostenida por encima de línea base con temperatura contenida."
    else:
        fm_code = "FM-CAV-004"
        confidence = 0.74
        hypothesis = "Perturbación hidráulica o cavitación incipiente detectada por anomalía de señal."

    corroborating = QSS_HISTORICAL_WOS.get(fm_code) or QSS_HISTORICAL_WOS["FM-BRG-001"]
    state.failure_mode_code = fm_code
    state.confidence = confidence
    state.hypothesis = hypothesis
    state.evidence = [
        {
            "source_type": "ALARM",
            "source_id": str(alarm["alarm_id"]),
            "excerpt": f"Alarma {alarm['rule_type']} ({alarm['rule_name']}): {signal_excerpt}",
            "timestamp": alarm["triggered_at"],
        },
        corroborating[0],
    ]
    state.trace.append("diagnostic_agent")
    return state


def run_rul_agent_node(state: AgentGraphState) -> AgentGraphState:
    """Agent 2: RUL Agent — estimates p10/p50/p90 Remaining Useful Life (Weibull initial model)."""
    vib = state.vib_val or 3.0
    temp = state.temp_val or 65.0

    # Severity factor accelerates Weibull degradation curve
    severity_ratio = max(vib / 7.1, temp / 85.0, 0.5)
    base_p50 = 168.0 / (severity_ratio ** 1.6)
    p50 = round(max(12.0, min(base_p50, 720.0)), 1)
    p10 = round(max(6.0, p50 * 0.5), 1)
    p90 = round(p50 * 1.65, 1)

    state.rul_estimate = {
        "p10_hours": p10,
        "p50_hours": p50,
        "p90_hours": p90,
        "method": "WEIBULL",
    }
    state.trace.append("rul_agent")
    return state


def run_spare_parts_agent_node(state: AgentGraphState) -> AgentGraphState:
    """Agent 3: Spare Parts Agent — resolves required parts and stock availability."""
    fm = FAILURE_MODE_CATALOG.get(state.failure_mode_code)
    state.spare_parts = [dict(p) for p in fm["default_spare_parts"]] if fm else []
    state.trace.append("spare_parts_agent")
    return state


def run_scheduling_agent_node(state: AgentGraphState) -> AgentGraphState:
    """Agent 4: Scheduling Agent — proposes a maintenance window prior to RUL p10."""
    p10 = (state.rul_estimate or {}).get("p10_hours", 48.0)
    lead_hours = min(max(p10 * 0.5, 4.0), 48.0)
    start_dt = (state.reference_time + timedelta(hours=lead_hours)).replace(
        minute=0, second=0, microsecond=0
    )
    end_dt = start_dt + timedelta(hours=4)
    state.scheduled_window = {
        "start_at": start_dt.isoformat().replace("+00:00", "Z"),
        "end_at": end_dt.isoformat().replace("+00:00", "Z"),
    }
    state.trace.append("scheduling_agent")
    return state


def run_supervisor_agent_node(state: AgentGraphState) -> AgentGraphState:
    """
    Agent 5: Supervisor Agent — consolidates all 4 agents, enforces operational policies
    (e.g. no Friday shutdown without redundancy), and builds the final AgentDecision.
    """
    fm = FAILURE_MODE_CATALOG.get(
        state.failure_mode_code,
        {
            "name": "Modo de falla no catalogado",
            "requires_shutdown": False,
            "recommended_action": "Escalar a ingeniería de confiabilidad para revisión manual.",
        },
    )
    requires_shutdown = bool(fm["requires_shutdown"])

    # Policy: No Friday shutdown without redundancy -> move to Monday 08:00 UTC
    if requires_shutdown and not state.has_redundancy and state.scheduled_window:
        start_dt = datetime.fromisoformat(state.scheduled_window["start_at"].replace("Z", "+00:00"))
        if start_dt.weekday() == 4:  # Friday
            days_to_monday = 3
            shifted_start = (start_dt + timedelta(days=days_to_monday)).replace(
                hour=8, minute=0, second=0, microsecond=0
            )
            shifted_end = shifted_start + timedelta(hours=4)
            state.scheduled_window = {
                "start_at": shifted_start.isoformat().replace("+00:00", "Z"),
                "end_at": shifted_end.isoformat().replace("+00:00", "Z"),
            }
            state.policy_notes.append(
                "Política aplicada: sin parada en viernes en activo sin redundancia; ventana movida al lunes 08:00Z."
            )

    # Mode & autonomy governance
    if state.mode == "SUGGEST_ONLY":
        effective_autonomy = 0
        proposed_wo = None
        agent_name = "DIAGNOSTIC_AGENT"
    else:
        effective_autonomy = min(state.autonomy_level, 1) if state.asset_criticality == "CRITICAL" else min(state.autonomy_level, 2)
        if effective_autonomy == 0 and state.mode == "PENDING_APPROVAL":
            effective_autonomy = 1
        agent_name = "SUPERVISOR_AGENT"
        policy_suffix = f" {' '.join(state.policy_notes)}" if state.policy_notes else ""
        rul = state.rul_estimate or {}
        proposed_wo = {
            "idempotency_key": f"wo-{state.alarm['alarm_id']}-{state.failure_mode_code}",
            "status": "PENDING_APPROVAL",
            "priority": "HIGH" if state.alarm.get("severity") in {"HIGH", "CRITICAL"} else "MEDIUM",
            "title": f"[{state.failure_mode_code}] {fm['name'][:120]}",
            "description": (
                f"Diagnóstico consolidado por Supervisor ({state.signal_excerpt}). "
                f"RUL p10/p50/p90: {rul.get('p10_hours')}/{rul.get('p50_hours')}/{rul.get('p90_hours')} h. "
                f"Acción: {fm['recommended_action']}{policy_suffix}"
            ),
        }

    now_iso = state.reference_time.isoformat().replace("+00:00", "Z")
    state.decision = {
        "schema_version": "1.0.0",
        "decision_id": str(uuid4()),
        "run_id": state.run_id,
        "alarm_id": str(state.alarm["alarm_id"]),
        "asset_id": str(state.alarm["asset_id"]),
        "asset_criticality": state.asset_criticality,
        "mode": state.mode,
        "autonomy_level": effective_autonomy,
        "agent_name": agent_name,
        "diagnosis": {
            "failure_mode_code": state.failure_mode_code,
            "summary": f"Diagnóstico ({state.failure_mode_code}): {fm['name']} basado en {state.signal_excerpt}.",
            "root_cause_hypothesis": state.hypothesis,
            "recommended_action": fm["recommended_action"],
        },
        "confidence": state.confidence,
        "evidence": state.evidence,
        "rul_estimate": state.rul_estimate,
        "requires_shutdown": requires_shutdown,
        "spare_parts": state.spare_parts,
        "proposed_work_order": proposed_wo,
        "created_at": now_iso,
    }
    state.trace.append("supervisor_agent")
    return state


def run_validation_node(state: AgentGraphState) -> AgentGraphState:
    """Runs the 3-level validation pipeline on the consolidated AgentDecision."""
    assert state.decision is not None
    outcome = run_validation_pipeline(
        state.decision,
        registry=_registry,
        known_failure_modes=FAILURE_MODE_CATALOG.keys(),
    )
    state.validation = outcome.to_dict()
    state.trace.append("validation_pipeline")
    return state


def build_work_order_payload(state: AgentGraphState) -> dict[str, Any]:
    """Converts a validated AgentDecision into a work-order.v1.json payload for qss-connector."""
    assert state.decision is not None and state.decision.get("proposed_work_order") is not None
    d = state.decision
    pwo = d["proposed_work_order"]
    return {
        "schema_version": "1.0.0",
        "work_order_id": str(uuid4()),
        "qss_external_id": None,
        "idempotency_key": pwo["idempotency_key"],
        "asset_id": d["asset_id"],
        "alarm_id": d["alarm_id"],
        "decision_id": d["decision_id"],
        "status": "PENDING_APPROVAL",
        "created_by_actor": "AGENT",
        "priority": pwo["priority"],
        "title": pwo["title"],
        "description": pwo["description"],
        "failure_mode_code": d["diagnosis"]["failure_mode_code"],
        "requires_shutdown": d["requires_shutdown"],
        "spare_parts": d["spare_parts"],
        "scheduled_window": state.scheduled_window,
        "approved_by": None,
        "approved_at": None,
        "rejection_reason": None,
        "created_at": d["created_at"],
    }


def execute_diagnostic_pipeline(
    alarm: dict[str, Any],
    asset_criticality: str = "CRITICAL",
    has_redundancy: bool = False,
    mode: str = "SUGGEST_ONLY",
    autonomy_level: int = 0,
    reference_time: datetime | None = None,
    llm_client: DiagnosticLLMClient | None = None,
) -> AgentGraphState:
    """Executes the full 5-agent reliability pipeline + 3-level validation."""
    state = AgentGraphState(
        run_id=str(uuid4()),
        alarm=alarm,
        asset_criticality=asset_criticality,
        has_redundancy=has_redundancy,
        mode=mode,
        autonomy_level=autonomy_level,
        reference_time=reference_time or datetime.now(timezone.utc),
    )
    state = run_diagnostic_agent_node(state, llm_client=llm_client)
    state = run_rul_agent_node(state)
    state = run_spare_parts_agent_node(state)
    state = run_scheduling_agent_node(state)
    state = run_supervisor_agent_node(state)
    state = run_validation_node(state)
    return state
