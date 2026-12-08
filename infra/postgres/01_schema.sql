-- Vorantheus Autopilot — Sprint 0 Core Schema (Postgres 16 + TimescaleDB)
-- Governance enforced at DB layer:
--   1. Autonomy level capped at 0..2 (Level 3 forbidden in MVP) and <= 1 for CRITICAL assets.
--   2. agent_decisions is strictly append-only (UPDATE/DELETE blocked by trigger).
--   3. work_orders created by AGENT must start in PENDING_APPROVAL (enforced by CHECK + trigger).

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Assets
CREATE TABLE IF NOT EXISTS assets (
    asset_id        UUID PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    plant           TEXT NOT NULL,
    area            TEXT,
    asset_type      TEXT NOT NULL CHECK (asset_type IN (
                        'CENTRIFUGAL_PUMP', 'ELECTRIC_MOTOR', 'COMPRESSOR',
                        'GEARBOX', 'FAN_BLOWER', 'TURBINE'
                    )),
    criticality     TEXT NOT NULL CHECK (criticality IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    has_redundancy  BOOLEAN NOT NULL DEFAULT FALSE,
    sensors         JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_assets_plant_criticality ON assets (plant, criticality);

-- 2. Failure Mode Catalog
CREATE TABLE IF NOT EXISTS failure_modes (
    code                TEXT PRIMARY KEY CHECK (code ~ '^FM-[A-Z0-9]{2,8}-[0-9]{3}$'),
    name                TEXT NOT NULL,
    asset_type          TEXT NOT NULL CHECK (asset_type IN (
                            'CENTRIFUGAL_PUMP', 'ELECTRIC_MOTOR', 'COMPRESSOR',
                            'GEARBOX', 'FAN_BLOWER', 'TURBINE'
                        )),
    iso_14224_code      TEXT,
    symptoms            JSONB NOT NULL DEFAULT '[]'::jsonb,
    recommended_actions JSONB NOT NULL DEFAULT '[]'::jsonb,
    default_spare_parts JSONB NOT NULL DEFAULT '[]'::jsonb,
    requires_shutdown   BOOLEAN NOT NULL DEFAULT FALSE,
    active              BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_failure_modes_asset_type ON failure_modes (asset_type) WHERE active = TRUE;

-- 3. Telemetry (TimescaleDB Hypertable)
CREATE TABLE IF NOT EXISTS telemetry_readings (
    recorded_at TIMESTAMPTZ NOT NULL,
    asset_id    UUID NOT NULL REFERENCES assets(asset_id),
    sensor_id   TEXT NOT NULL,
    metric      TEXT NOT NULL,
    value       DOUBLE PRECISION NOT NULL,
    unit        TEXT NOT NULL,
    quality     TEXT NOT NULL DEFAULT 'GOOD'
);

SELECT create_hypertable('telemetry_readings', 'recorded_at', if_not_exists => TRUE);

CREATE INDEX IF NOT EXISTS idx_telemetry_asset_sensor_time
    ON telemetry_readings (asset_id, sensor_id, recorded_at DESC);

-- 4. Alarms
CREATE TABLE IF NOT EXISTS alarms (
    alarm_id        UUID PRIMARY KEY,
    asset_id        UUID NOT NULL REFERENCES assets(asset_id),
    severity        TEXT NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'HIGH', 'CRITICAL')),
    rule_type       TEXT NOT NULL CHECK (rule_type IN ('THRESHOLD', 'DELTA_SIGMA', 'WINDOW')),
    rule_name       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'IN_REVIEW', 'CLOSED')),
    signal_snapshot JSONB NOT NULL,
    triggered_at    TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alarms_asset_triggered ON alarms (asset_id, triggered_at DESC);
CREATE INDEX IF NOT EXISTS idx_alarms_status ON alarms (status) WHERE status <> 'CLOSED';

-- 5. Agent Decisions (APPEND-ONLY AUDIT LOG)
CREATE TABLE IF NOT EXISTS agent_decisions (
    decision_id         UUID PRIMARY KEY,
    schema_version      TEXT NOT NULL CHECK (schema_version = '1.0.0'),
    run_id              UUID NOT NULL,
    alarm_id            UUID NOT NULL,
    asset_id            UUID NOT NULL,
    asset_criticality   TEXT NOT NULL CHECK (asset_criticality IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    mode                TEXT NOT NULL CHECK (mode IN ('SUGGEST_ONLY', 'PENDING_APPROVAL', 'SHADOW')),
    autonomy_level      SMALLINT NOT NULL CHECK (autonomy_level BETWEEN 0 AND 2),
    agent_name          TEXT NOT NULL CHECK (agent_name IN (
                            'DIAGNOSTIC_AGENT', 'RUL_AGENT', 'SPARE_PARTS_AGENT',
                            'SCHEDULING_AGENT', 'SUPERVISOR_AGENT'
                        )),
    failure_mode_code   TEXT NOT NULL CHECK (failure_mode_code ~ '^FM-[A-Z0-9]{2,8}-[0-9]{3}$'),
    confidence          NUMERIC(4, 3) NOT NULL CHECK (confidence >= 0.000 AND confidence <= 1.000),
    requires_shutdown   BOOLEAN NOT NULL DEFAULT FALSE,
    schema_ok           BOOLEAN NOT NULL,
    validation_status   TEXT NOT NULL CHECK (validation_status IN ('PASSED', 'BLOCKED', 'ESCALATED_SAFE_DEFAULT')),
    validation_errors   JSONB NOT NULL DEFAULT '[]'::jsonb,
    payload             JSONB NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Hard governance rule: CRITICAL assets cannot exceed autonomy_level 1
    CONSTRAINT chk_critical_asset_autonomy_cap
        CHECK (NOT (asset_criticality = 'CRITICAL' AND autonomy_level > 1))
);

CREATE INDEX IF NOT EXISTS idx_agent_decisions_alarm ON agent_decisions (alarm_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_decisions_asset ON agent_decisions (asset_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_decisions_status ON agent_decisions (validation_status, created_at DESC);

CREATE OR REPLACE FUNCTION prevent_agent_decision_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'agent_decisions is append-only: % is not permitted', TG_OP
        USING ERRCODE = '42501';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_agent_decisions_immutable ON agent_decisions;
CREATE TRIGGER trg_agent_decisions_immutable
    BEFORE UPDATE OR DELETE ON agent_decisions
    FOR EACH ROW
    EXECUTE FUNCTION prevent_agent_decision_mutation();

-- 6. Work Orders (Mirror / QSS Integration Governance)
CREATE TABLE IF NOT EXISTS work_orders (
    work_order_id       UUID PRIMARY KEY,
    qss_external_id     TEXT UNIQUE,
    idempotency_key     TEXT NOT NULL UNIQUE,
    asset_id            UUID NOT NULL REFERENCES assets(asset_id),
    alarm_id            UUID NOT NULL,
    decision_id         UUID NOT NULL REFERENCES agent_decisions(decision_id),
    status              TEXT NOT NULL CHECK (status IN (
                            'PENDING_APPROVAL', 'APPROVED', 'REJECTED',
                            'IN_PROGRESS', 'COMPLETED', 'CANCELLED'
                        )),
    created_by_actor    TEXT NOT NULL CHECK (created_by_actor IN ('AGENT', 'HUMAN')),
    priority            TEXT NOT NULL CHECK (priority IN ('LOW', 'MEDIUM', 'HIGH', 'EMERGENCY')),
    title               TEXT NOT NULL,
    description         TEXT NOT NULL,
    failure_mode_code   TEXT NOT NULL REFERENCES failure_modes(code),
    requires_shutdown   BOOLEAN NOT NULL DEFAULT FALSE,
    spare_parts         JSONB NOT NULL DEFAULT '[]'::jsonb,
    scheduled_window    JSONB,
    approved_by         TEXT,
    approved_at         TIMESTAMPTZ,
    rejection_reason    TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Approved WOs must always record human approver & timestamp
    CONSTRAINT chk_work_order_approval_audit
        CHECK (status <> 'APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_work_orders_status ON work_orders (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_work_orders_asset ON work_orders (asset_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_work_orders_decision ON work_orders (decision_id);

CREATE OR REPLACE FUNCTION enforce_agent_work_order_pending_only()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.created_by_actor = 'AGENT' AND NEW.status <> 'PENDING_APPROVAL' THEN
        RAISE EXCEPTION 'Security policy violation: AGENT can only create WorkOrders in PENDING_APPROVAL (attempted: %)', NEW.status
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_work_orders_agent_insert_guard ON work_orders;
CREATE TRIGGER trg_work_orders_agent_insert_guard
    BEFORE INSERT ON work_orders
    FOR EACH ROW
    EXECUTE FUNCTION enforce_agent_work_order_pending_only();

-- 7. Shadow Mode Comparisons (Sprint 6 — Agent vs. Human Planner Agreement)
CREATE TABLE IF NOT EXISTS shadow_comparisons (
    comparison_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    decision_id         UUID NOT NULL REFERENCES agent_decisions(decision_id),
    asset_id            UUID NOT NULL,
    agent_failure_mode  TEXT NOT NULL,
    human_failure_mode  TEXT NOT NULL,
    agent_would_create_wo BOOLEAN NOT NULL,
    human_created_wo    BOOLEAN NOT NULL,
    risk_tier           TEXT NOT NULL CHECK (risk_tier IN ('LOW', 'MEDIUM', 'HIGH')),
    matched             BOOLEAN NOT NULL,
    notes               TEXT,
    recorded_by         TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_shadow_comparisons_created ON shadow_comparisons (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_shadow_comparisons_risk ON shadow_comparisons (risk_tier, matched);
