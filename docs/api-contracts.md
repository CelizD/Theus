# Contratos de API — MVP

## Endpoints activos en Sprint 0

### `validation-service` (`:8001`)
- `GET /health` — Healthcheck del servicio.
- `POST /v1/validate/agent-decision` — Ejecuta el pipeline de 3 niveles sobre un `AgentDecision` y devuelve:
  - `schema_ok`: `bool`
  - `business_rules_ok`: `bool`
  - `validation_status`: `"PASSED" | "BLOCKED"`
  - `allow_qss_write`: `bool`
  - `escalate_to_human`: `bool`
  - `safe_default_action`: `string | null`
  - `violations`: lista de `{level, rule_code, message}`

### `audit-service` (`:8002`)
- `GET /health` — Healthcheck del servicio.
- `POST /v1/agent-decisions` — Valida el payload contra `agent-decision.v1.json` + reglas de negocio y lo persiste en la tabla inmutable `agent_decisions`.
  - `201 Created`: decisión con `schema_ok = true` persistida (sea `PASSED` o `BLOCKED`).
  - `422 Unprocessable Entity`: fallo de esquema Nivel 1.
  - `409 Conflict`: `decision_id` duplicado (append-only).
- `GET /v1/agent-decisions` — Lista decisiones auditadas con filtros opcionales (`alarm_id`, `asset_id`, `validation_status`, `limit`).
- `GET /v1/agent-decisions/{decision_id}` — Recupera una decisión por UUID.

## Endpoints activos en Sprint 1

### `ingest-api` (`:8003`)
- `GET /health` — Healthcheck del servicio.
- `POST /v1/telemetry` — Recibe una lectura o lote de lecturas (`TelemetryReading` / `TelemetryBatch`), escribe en `telemetry_readings` (TimescaleDB) y dispara la evaluación en `alarm-service`.
- `GET /v1/telemetry/{asset_id}` — Consulta lecturas recientes de un activo dentro de `window_seconds`.

### `alarm-service` (`:8004`)
- `GET /health` — Healthcheck del servicio.
- `GET /v1/alarms` — Lista alarmas filtrables por `asset_id`, `status` y `severity`.
- `POST /v1/alarms` — Crea una alarma validada contra `alarm.v1.json`.
- `POST /v1/alarms/evaluate` — Evalúa las 3 reglas (`THRESHOLD`, `DELTA_SIGMA`, `WINDOW`) sobre un lote de telemetría y persiste las alarmas emitidas con `signal_snapshot` completo.

## Endpoints activos en Sprints 2–5

### `agent-orchestrator` (`:8005`)
- `GET /health` — Healthcheck del servicio.
- `POST /v1/agent-runs` — Ejecuta el pipeline de 5 agentes (Diagnóstico → RUL → Repuestos → Programación → Supervisor), valida en 3 niveles, persiste en `audit-service` y, si `mode == "PENDING_APPROVAL"` y `allow_qss_write == true`, crea la WorkOrder en `qss-connector`.

### `qss-connector` (`:8007`)
- `GET /health` — Healthcheck del servicio.
- `GET /v1/work-orders` — Lista WorkOrders en QSS.
- `POST /v1/work-orders` — Crea WorkOrder en estado `PENDING_APPROVAL` con idempotencia por `idempotency_key` (rechaza con `403` cualquier intento de agente de crear en `APPROVED`).
- `POST /v1/work-orders/by-decision/{decision_id}/approve` — Transición humana a `APPROVED`.
- `POST /v1/work-orders/by-decision/{decision_id}/reject` — Transición humana a `REJECTED` con motivo.

### `dashboard-api` (`:8006`)
- `GET /health` — Healthcheck del servicio.
- `GET /v1/agent-decisions` — Decisiones auditadas y evidencia para la UI del planificador.
- `POST /v1/agent-decisions/{id}/approve` — **Único** endpoint habilitado para aprobar una WorkOrder propuesta (requiere `approved_by`).
- `POST /v1/agent-decisions/{id}/reject` — Rechaza una WorkOrder propuesta con motivo (`rejected_by`, `reason`).
- `GET /v1/work-orders` — Lista WorkOrders desde `qss-connector`.
- `GET /v1/alarms` — Alarmas activas/históricas.
- `GET /v1/summary` — KPIs agregados del planificador.
