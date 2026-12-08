# Runbook de Incidentes y Hardening (Sprint 7)

## 1. Escenarios de fallo y respuesta inmediata (Safe-Default)

| Incidente | Comportamiento automático del sistema | Acción del operador |
|---|---|---|
| **Caída de `qss-connector` o API QSS** | `agent-orchestrator` persiste la decisión en `audit-service`, omite la escritura en QSS (`work_order = null`) y devuelve `escalate_to_human = true`, `safe_default_reason = "QSS_CONNECTOR_UNAVAILABLE"`. | Revisar `/health` de `qss-connector`, conectividad hacia QSS y reintentar con la misma `idempotency_key` una vez restaurado. |
| **Caída de `audit-service` / Postgres** | Bloqueo duro: nunca se escribe en QSS sin auditoría previa (`safe_default_reason = "AUDIT_SERVICE_UNAVAILABLE"`). | Verificar salud de Postgres/TimescaleDB (`pg_isready`), espacio en disco y pool de conexiones. |
| **Caída o timeout del LLM / orquestador** | Capturado en `agent-orchestrator`, devuelve `validation_status = "BLOCKED"`, `allow_qss_write = false`, `escalate_to_human = true`. | Verificar proveedor LLM (o contenedor local Ollama/Llama-3.2), latencia y cuotas. |
| **Caída de sensor / broker MQTT** | `ingest-api` deja de recibir lecturas; las alarmas por ventana no emiten falsos positivos. | Verificar Mosquitto (`:1883`), gateway OPC-UA y calidad de señal (`quality != GOOD`). |
| **Aumento de bloqueos Safe-Default (>20%)** | Las decisiones quedan auditadas como `BLOCKED` y se notifica al planificador. | Revisar `validation_errors` en `GET /v1/agent-decisions?validation_status=BLOCKED` y verificar catálogo de `FailureMode` o stock de repuestos. |

## 2. Rollback rápido de Canary a Modo Sombra 100%

Si la tasa de falsos positivos supera el **2%** durante el Canary al 5%:
1. Cambiar `CANARY_PERCENTAGE=0` y mantener `SHADOW_MODE=true` en el entorno de `agent-orchestrator`.
2. Reiniciar `agent-orchestrator` (`GET /health` debe confirmar `shadow_mode: true, canary_percentage: 0`).
3. Revisar las divergencias en `GET /v1/shadow-report` antes de reactivar el Canary.

## 3. Checklist de seguridad previo a Piloto (Sprint 7 → Sprint 8)

- [ ] Secretos gestionados en Vault o AWS Secrets Manager (cero credenciales de producción en `.env` ni en Git).
- [ ] Token de servicio de `agent-orchestrator` → `qss-connector` limitado únicamente a `POST /v1/work-orders` (`PENDING_APPROVAL`).
- [ ] Verificado en Postgres que `UPDATE`/`DELETE` en `agent_decisions` fallan con `42501`.
- [ ] Verificado en Postgres que `INSERT` en `work_orders` con `created_by_actor = 'AGENT'` y `status = 'APPROVED'` falla con `23514`.
- [ ] Logs estructurados auditados sin PII (sin correos personales, teléfonos ni tokens en logs de aplicación).
- [ ] Observabilidad activa: `docker compose -f infra/docker-compose.yml --profile observability up -d` (OTel Collector `:4317/:4318`, Loki `:3100`, Grafana `:3001`, MinIO `:9000`).
