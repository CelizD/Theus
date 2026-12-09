from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger("agent-orchestrator.llm")

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "diagnostic_agent.md"


def load_diagnostic_system_prompt() -> str:
    if PROMPT_PATH.exists():
        return PROMPT_PATH.read_text(encoding="utf-8")
    return (
        "Eres el Agente de Diagnóstico de Vorantheus Autopilot. "
        "Responde únicamente con JSON válido conforme a agent-decision.v1.json."
    )


class DiagnosticLLMClient:
    """
    OpenAI-compatible & Ollama (Llama-3.2 on-premise) client for the Diagnostic Agent.
    Configured via environment variables:
      - LLM_PROVIDER: 'deterministic' (default) | 'openai_compatible' | 'ollama'
      - LLM_BASE_URL: e.g. 'http://ollama:11434/v1' or 'https://api.openai.com/v1'
      - LLM_MODEL: e.g. 'llama3.2' or 'gpt-4o-mini'
      - LLM_API_KEY: optional for local Ollama, required for cloud providers
    """

    def __init__(
        self,
        provider: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 15.0,
        http_post: Any = None,
    ) -> None:
        self.provider = (provider or os.getenv("LLM_PROVIDER", "deterministic")).lower()
        self.base_url = (
            base_url or os.getenv("LLM_BASE_URL", "http://ollama:11434/v1")
        ).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL", "llama3.2")
        self.api_key = api_key if api_key is not None else os.getenv("LLM_API_KEY", "")
        self.timeout_seconds = timeout_seconds
        self._http_post = http_post or httpx.post

    @property
    def enabled(self) -> bool:
        return self.provider in {"openai_compatible", "ollama"}

    def diagnose(
        self,
        alarm: dict[str, Any],
        failure_modes: dict[str, Any],
        historical_evidence: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Calls the configured LLM endpoint requesting a strict JSON diagnosis object:
        {
          "failure_mode_code": "FM-...",
          "confidence": 0.0..1.0,
          "hypothesis": "...",
          "corroborating_source_id": "..."
        }
        Raises ValueError / RuntimeError on invalid JSON or transport failure.
        """
        system_prompt = load_diagnostic_system_prompt()
        user_content = json.dumps(
            {
                "task": "Clasifica el modo de falla y calibra la confianza usando únicamente el catálogo y evidencia provista.",
                "alarm": alarm,
                "failure_modes_catalog": list(failure_modes.keys()),
                "historical_evidence": historical_evidence,
                "required_json_keys": [
                    "failure_mode_code",
                    "confidence",
                    "hypothesis",
                ],
            },
            ensure_ascii=False,
        )

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }

        resp = self._http_post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        if not isinstance(parsed, dict) or "failure_mode_code" not in parsed or "confidence" not in parsed:
            raise ValueError("LLM response missing required diagnostic fields.")
        return parsed
