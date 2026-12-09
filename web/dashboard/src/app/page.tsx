"use client";

import { useCallback, useEffect, useState } from "react";

type EvidenceItem = {
  source_type: string;
  source_id: string;
  excerpt: string;
  timestamp?: string;
};

type SparePart = {
  part_code: string;
  description?: string;
  quantity: number;
  in_stock: boolean;
  available_qty?: number;
};

type RulEstimate = {
  p10_hours: number;
  p50_hours: number;
  p90_hours: number;
  method: string;
};

type WorkOrder = {
  work_order_id: string;
  qss_external_id?: string | null;
  decision_id: string;
  status: "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | string;
  priority: string;
  title: string;
  approved_by?: string | null;
  approved_at?: string | null;
  rejection_reason?: string | null;
  scheduled_window?: { start_at: string; end_at: string } | null;
};

type DecisionRecord = {
  decision_id: string;
  alarm_id: string;
  asset_id: string;
  mode: string;
  autonomy_level: number;
  agent_name: string;
  failure_mode_code: string;
  confidence: number;
  schema_ok: boolean;
  validation_status: "PASSED" | "BLOCKED" | string;
  validation_errors: { level: number; rule_code: string; message: string }[];
  created_at: string;
  payload: {
    diagnosis?: {
      summary?: string;
      root_cause_hypothesis?: string;
      recommended_action?: string;
    };
    evidence?: EvidenceItem[];
    rul_estimate?: RulEstimate | null;
    spare_parts?: SparePart[];
  };
};

type Summary = {
  total_decisions: number;
  passed_decisions: number;
  blocked_decisions: number;
  open_alarms: number;
  pending_work_orders: number;
  approved_work_orders: number;
};

type PilotMetrics = {
  reviewed_work_orders: number;
  planner_acceptance_rate: number;
  estimated_downtime_hours_saved: number;
  shadow_low_risk_agreement_rate: number;
  ready_for_canary: boolean;
};

const API_BASE =
  process.env.NEXT_PUBLIC_DASHBOARD_API_URL || "http://localhost:8006";

export default function PlannerDashboardPage() {
  const [decisions, setDecisions] = useState<DecisionRecord[]>([]);
  const [workOrdersByDecision, setWorkOrdersByDecision] = useState<
    Record<string, WorkOrder>
  >({});
  const [summary, setSummary] = useState<Summary>({
    total_decisions: 0,
    passed_decisions: 0,
    blocked_decisions: 0,
    open_alarms: 0,
    pending_work_orders: 0,
    approved_work_orders: 0,
  });
  const [pilot, setPilot] = useState<PilotMetrics | null>(null);
  const [plannerName, setPlannerName] = useState("planificador.planta@vorantheus.com");
  const [rejectReasons, setRejectReasons] = useState<Record<string, string>>({});
  const [busyDecisionId, setBusyDecisionId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadData = useCallback(async () => {
    try {
      const [decRes, sumRes, woRes, pilotRes] = await Promise.all([
        fetch(`${API_BASE}/v1/agent-decisions`),
        fetch(`${API_BASE}/v1/summary`),
        fetch(`${API_BASE}/v1/work-orders`),
        fetch(`${API_BASE}/v1/pilot-metrics`),
      ]);
      if (!decRes.ok || !sumRes.ok) {
        throw new Error("No se pudo consultar dashboard-api");
      }
      const decData = await decRes.json();
      const sumData = await sumRes.json();
      setDecisions(decData.items || []);
      setSummary(sumData);

      if (woRes.ok) {
        const woData = await woRes.json();
        const map: Record<string, WorkOrder> = {};
        for (const wo of woData.items || []) {
          map[wo.decision_id] = wo;
        }
        setWorkOrdersByDecision(map);
      }
      if (pilotRes.ok) {
        setPilot(await pilotRes.json());
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error de conexión");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleApprove(decisionId: string) {
    setBusyDecisionId(decisionId);
    try {
      const res = await fetch(`${API_BASE}/v1/agent-decisions/${decisionId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved_by: plannerName }),
      });
      if (!res.ok) {
        const errBody = await res.json();
        throw new Error(errBody.detail || "No se pudo aprobar la WorkOrder");
      }
      await loadData();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Error al aprobar");
    } finally {
      setBusyDecisionId(null);
    }
  }

  async function handleReject(decisionId: string) {
    const reason = (rejectReasons[decisionId] || "").trim();
    if (reason.length < 5) {
      alert("Ingresa un motivo de rechazo (mínimo 5 caracteres).");
      return;
    }
    setBusyDecisionId(decisionId);
    try {
      const res = await fetch(`${API_BASE}/v1/agent-decisions/${decisionId}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rejected_by: plannerName, reason }),
      });
      if (!res.ok) {
        const errBody = await res.json();
        throw new Error(errBody.detail || "No se pudo rechazar la WorkOrder");
      }
      await loadData();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Error al rechazar");
    } finally {
      setBusyDecisionId(null);
    }
  }

  return (
    <main className="container">
      <header className="header">
        <div>
          <h1>Vorantheus Autopilot · Planificador</h1>
          <div className="subtitle">
            Pipeline de 5 agentes (Diagnóstico → RUL → Repuestos → Programación → Supervisor) y aprobación humana en QSS
          </div>
        </div>
        <div className="planner-box">
          <label className="subtitle" htmlFor="planner-input">
            Planificador:
          </label>
          <input
            id="planner-input"
            className="input"
            value={plannerName}
            onChange={(e) => setPlannerName(e.target.value)}
          />
        </div>
      </header>

      <section className="kpis">
        <div className="kpi">
          <div className="kpi-label">Decisiones Auditadas</div>
          <div className="kpi-value">{summary.total_decisions}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">WOs Pendientes</div>
          <div className="kpi-value" style={{ color: "var(--warn)" }}>
            {summary.pending_work_orders}
          </div>
        </div>
        <div className="kpi">
          <div className="kpi-label">WOs Aprobadas</div>
          <div className="kpi-value" style={{ color: "var(--ok)" }}>
            {summary.approved_work_orders}
          </div>
        </div>
        <div className="kpi">
          <div className="kpi-label">Bloqueadas (Safe-Default)</div>
          <div className="kpi-value" style={{ color: "var(--danger)" }}>
            {summary.blocked_decisions}
          </div>
        </div>
      </section>

      {pilot && (
        <section className="kpis" style={{ marginTop: -12 }}>
          <div className="kpi">
            <div className="kpi-label">Tasa de Aceptación (Piloto)</div>
            <div className="kpi-value" style={{ color: "var(--accent)" }}>
              {(pilot.planner_acceptance_rate * 100).toFixed(0)}%
            </div>
          </div>
          <div className="kpi">
            <div className="kpi-label">Coincidencia Sombra</div>
            <div className="kpi-value">
              {(pilot.shadow_low_risk_agreement_rate * 100).toFixed(0)}%
            </div>
          </div>
          <div className="kpi">
            <div className="kpi-label">Horas de Paro Evitadas (est.)</div>
            <div className="kpi-value" style={{ color: "var(--ok)" }}>
              {pilot.estimated_downtime_hours_saved}h
            </div>
          </div>
        </section>
      )}

      {loading && <div className="empty">Cargando decisiones desde {API_BASE}...</div>}
      {error && (
        <div className="empty">
          No se pudo conectar con <code>{API_BASE}</code>: {error}.
        </div>
      )}

      {!loading && !error && decisions.length === 0 && (
        <div className="empty">
          Aún no hay decisiones auditadas. Ejecuta el simulador y dispara{" "}
          <code>POST /v1/agent-runs</code>.
        </div>
      )}

      {decisions.map((d) => {
        const wo = workOrdersByDecision[d.decision_id];
        const rul = d.payload?.rul_estimate;
        const parts = d.payload?.spare_parts || [];
        return (
          <article key={d.decision_id} className="card">
            <div className="card-top">
              <div className="badges">
                <span
                  className={`badge ${
                    d.validation_status === "PASSED" ? "badge-ok" : "badge-blocked"
                  }`}
                >
                  {d.validation_status}
                </span>
                <span className="badge badge-accent">{d.failure_mode_code}</span>
                <span className="badge">Confianza: {(d.confidence * 100).toFixed(0)}%</span>
                <span className="badge">
                  {d.mode} · Nivel {d.autonomy_level}
                </span>
                {wo && (
                  <span
                    className={`badge ${
                      wo.status === "APPROVED"
                        ? "badge-ok"
                        : wo.status === "REJECTED"
                        ? "badge-blocked"
                        : "badge-warn"
                    }`}
                  >
                    QSS WO: {wo.status} ({wo.qss_external_id || wo.work_order_id.slice(0, 8)})
                  </span>
                )}
              </div>
              <span className="subtitle">{d.created_at}</span>
            </div>

            <p style={{ margin: "0 0 6px", fontWeight: 600 }}>
              {d.payload?.diagnosis?.summary || "Sin resumen"}
            </p>
            <p className="subtitle" style={{ margin: "0 0 12px" }}>
              Acción recomendada: {d.payload?.diagnosis?.recommended_action || "—"}
            </p>

            {(rul || parts.length > 0) && (
              <div className="meta-row">
                {rul && (
                  <div className="meta-box">
                    <div className="evidence-type">RUL ({rul.method})</div>
                    <div>
                      p10: <strong>{rul.p10_hours}h</strong> · p50:{" "}
                      <strong>{rul.p50_hours}h</strong> · p90:{" "}
                      <strong>{rul.p90_hours}h</strong>
                    </div>
                  </div>
                )}
                {parts.length > 0 && (
                  <div className="meta-box">
                    <div className="evidence-type">Repuestos</div>
                    {parts.map((p) => (
                      <div key={p.part_code}>
                        <code>{p.part_code}</code> ×{p.quantity} —{" "}
                        <span style={{ color: p.in_stock ? "var(--ok)" : "var(--danger)" }}>
                          {p.in_stock ? `En stock (${p.available_qty ?? "OK"})` : "Sin stock"}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="evidence-grid">
              {(d.payload?.evidence || []).map((ev, idx) => (
                <div key={`${d.decision_id}-ev-${idx}`} className="evidence-item">
                  <div className="evidence-type">
                    {ev.source_type} · {ev.source_id}
                  </div>
                  <div style={{ marginTop: 4 }}>{ev.excerpt}</div>
                </div>
              ))}
            </div>

            {wo && wo.status === "PENDING_APPROVAL" && (
              <div className="action-bar">
                <button
                  className="btn btn-approve"
                  disabled={busyDecisionId === d.decision_id}
                  onClick={() => handleApprove(d.decision_id)}
                >
                  Aprobar WorkOrder en QSS
                </button>
                <input
                  className="input"
                  placeholder="Motivo de rechazo..."
                  value={rejectReasons[d.decision_id] || ""}
                  onChange={(e) =>
                    setRejectReasons((prev) => ({
                      ...prev,
                      [d.decision_id]: e.target.value,
                    }))
                  }
                />
                <button
                  className="btn btn-reject"
                  disabled={busyDecisionId === d.decision_id}
                  onClick={() => handleReject(d.decision_id)}
                >
                  Rechazar
                </button>
              </div>
            )}

            {wo && wo.status === "APPROVED" && (
              <div className="subtitle" style={{ marginTop: 12, color: "var(--ok)" }}>
                Aprobada por {wo.approved_by} el {wo.approved_at}
              </div>
            )}

            {wo && wo.status === "REJECTED" && (
              <div className="subtitle" style={{ marginTop: 12, color: "var(--danger)" }}>
                Rechazada por {wo.approved_by}: {wo.rejection_reason}
              </div>
            )}
          </article>
        );
      })}
    </main>
  );
}
