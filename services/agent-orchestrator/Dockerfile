FROM python:3.12-slim

WORKDIR /app

COPY packages/schemas /app/packages/schemas
COPY packages/shared-rules /app/packages/shared-rules
COPY services/agent-orchestrator/requirements.txt /app/requirements.txt

RUN pip install --no-cache-dir -r /app/requirements.txt \
    && pip install --no-cache-dir -e /app/packages/shared-rules

COPY services/agent-orchestrator/app /app/app
COPY services/agent-orchestrator/prompts /app/prompts

ENV SCHEMAS_DIR=/app/packages/schemas
EXPOSE 8005

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8005"]
