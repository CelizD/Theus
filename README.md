# Vorantheus Autopilot — MVP (Sprint 0 Foundation)

Plataforma agéntica de mantenimiento predictivo y confiabilidad industrial con validación en 3 niveles, auditoría inmutable append-only y aprobación humana obligatoria antes de cualquier orden de trabajo en QSS.

## Estructura del repositorio

```text
├── packages/
│   ├── schemas/             # JSON Schemas v1 (Asset, Alarm, FailureMode, WorkOrder, AgentDecision)
│   ├── shared-rules/        # Pipeline compartido de validación (Nivel 1, 2 y 3 Safe-Default)
│   └── sdk-qss/             # Cliente QSS (Sprint 4)
├── services/
│   ├── validation-service/  # FastAPI + 3-level validation pipeline (:8001)
│   ├── audit-service/       # FastAPI + Postgres append-only (:8002)
│   ├── agent-orchestrator/  # Grafo de 5 agentes + prompts (Sprint 2–5)
│   ├── ingest-api/          # Telemetría MQTT/OPC-UA -> TimescaleDB (Sprint 1)
│   ├── alarm-service/       # Reglas umbral / delta-sigma / ventana (Sprint 1)
│   ├── qss-connector/       # Creación de WOs PENDING_APPROVAL en QSS (Sprint 4)
│   └── dashboard-api/       # Backend para dashboard del planificador (Sprint 2–4)
├── web/
│   └── dashboard/           # UI del planificador en Next.js (Sprint 2–4)
├── infra/
│   ├── docker-compose.yml   # Postgres 16 + TimescaleDB, Redis, Mosquitto, servicios Sprint 0
│   ├── postgres/            # DDL con CHECK de autonomía + trigger append-only + seed piloto
│   ├── mosquitto/           # Broker MQTT local
│   ├── k8s/                 # Manifiestos staging/prod
│   └── terraform/           # Infraestructura como código
├── docs/
│   ├── architecture.md
│   ├── api-contracts.md
│   └── runbooks/
└── tests/
    ├── fixtures/            # Payloads de ejemplo v1
    ├── test_schemas.py
    ├── test_validation_pipeline.py
    └── test_audit_service.py
```

## Arranque rápido (Sprint 0)

### 1. Levantar infraestructura y servicios con Docker Compose

```bash
docker compose -f infra/docker-compose.yml up --build -d
```

Servicios disponibles:
- Postgres 16 + TimescaleDB: `localhost:5432`
- Redis: `localhost:6379`
- Mosquitto MQTT: `localhost:1883`
- `validation-service`: `http://localhost:8001/health`
- `audit-service`: `http://localhost:8002/health`

### 2. Verificar el criterio de aceptación de Sprint 0

Enviar un `POST /v1/agent-decisions` con el payload de ejemplo:

```bash
curl -X POST http://localhost:8002/v1/agent-decisions \
  -H "Content-Type: application/json" \
  -d @tests/fixtures/agent_decision_valid.json
```

### 3. Ejecutar pruebas unitarias y de contrato

```bash
pip install -e packages/shared-rules
pip install -r services/validation-service/requirements.txt -r services/audit-service/requirements.txt pytest
pytest -v tests/
```

## Gobernanza y seguridad desde el día 1

- **Sin autonomía Nivel 3 en MVP**: bloqueado en JSON Schema (`maximum: 2`), en `shared-rules` y en `CHECK (autonomy_level BETWEEN 0 AND 2)` de Postgres.
- **Activos críticos**: `autonomy_level <= 1` forzado por regla de negocio y `CHECK` de Postgres.
- **Auditoría inmutable**: `agent_decisions` bloquea `UPDATE` y `DELETE` mediante trigger de Postgres.
- **WorkOrders de agente**: trigger en `work_orders` rechaza cualquier `INSERT` de `AGENT` cuyo estado sea distinto de `PENDING_APPROVAL`.

## Licencia

Este proyecto se distribuye bajo la licencia **PolyForm Noncommercial License 1.0.0** ([LICENSE](./LICENSE)).

- **Permitido**: uso personal, evaluación, investigación, educación y proyectos sin fines de lucro.
- **No permitido sin licencia comercial**: uso comercial, reventa, operación productiva con fines de lucro o prestación de servicios comerciales basados en este software.
- **Licenciamiento comercial**: contactar a Vorantheus / CelizD.
