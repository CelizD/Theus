# Runbook: Arranque local de Sprint 0

1. Copiar variables locales:
   ```bash
   cp .env.example .env
   ```
2. Levantar el stack:
   ```bash
   docker compose -f infra/docker-compose.yml up --build -d
   ```
3. Verificar salud:
   ```bash
   curl http://localhost:8001/health
   curl http://localhost:8002/health
   ```
4. Probar el flujo de auditoría con validación:
   ```bash
   curl -X POST http://localhost:8002/v1/agent-decisions \
     -H "Content-Type: application/json" \
     -d @tests/fixtures/agent_decision_valid.json
   ```
5. Verificar en Postgres que el registro quedó guardado y que `UPDATE`/`DELETE` son rechazados por el trigger `trg_agent_decisions_immutable`.
