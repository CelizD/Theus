# Arquitectura — Vorantheus Autopilot MVP

## Flujo de extremo a extremo

```text
[PLC/Sensores] -> OPC-UA/MQTT -> [ingest-api] -> TimescaleDB
                                                     |
                                                     v
                                              [alarm-service]
                                                     |
                                                     v
                                           [agent-orchestrator]
                                           ├── Agente Diagnóstico
                                           ├── Agente RUL
                                           ├── Agente Repuestos
                                           ├── Agente Programación
                                           └── Supervisor
                                                     |
                                                     v
                                           [validation-service]
                                           ├── Nivel 1: JSON Schema (v1)
                                           ├── Nivel 2: Reglas de negocio
                                           └── Nivel 3: Safe-default (escala a humano)
                                                     |
                                    +----------------+----------------+
                                    |                                 |
                                    v                                 v
                             [audit-service]                   [qss-connector]
                        (Postgres append-only)         (WorkOrder PENDING_APPROVAL)
                                                                      |
                                                                      v
                                                            [dashboard-api/web]
                                                    (Aprobación / Rechazo humano)
```

## Reglas duras de gobernanza

1. **Aprobación exclusiva humana**: únicamente el endpoint `POST /v1/agent-decisions/{id}/approve` (operado por un planificador autenticado) puede transicionar una WorkOrder de `PENDING_APPROVAL` a `APPROVED`.
2. **Defensa en profundidad**: las restricciones críticas se validan en tres capas independientes: JSON Schema (`packages/schemas`), reglas de negocio (`validation-service`) y constraints/triggers en Postgres (`infra/postgres/01_schema.sql`).
3. **Safe-default**: ante cualquier violación de esquema, confianza `< 0.70`, falta de evidencia doble o falta de repuestos en parada, el sistema bloquea la escritura en QSS (`allow_qss_write = false`) y escala al planificador humano (`escalate_to_human = true`).
