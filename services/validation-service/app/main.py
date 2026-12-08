from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from vorantheus_rules import SchemaRegistry, run_validation_pipeline

app = FastAPI(
    title="Vorantheus Validation Service",
    version="0.1.0",
    description="3-level validation pipeline (JSON Schema -> Business Rules -> Safe-Default).",
)

_registry = SchemaRegistry()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "validation-service"}


@app.post("/v1/validate/agent-decision")
def validate_agent_decision(payload: dict[str, Any]) -> dict[str, Any]:
    outcome = run_validation_pipeline(payload, registry=_registry)
    return outcome.to_dict()
