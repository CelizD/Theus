from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


def default_schemas_dir() -> Path:
    env_dir = os.getenv("SCHEMAS_DIR")
    if env_dir:
        return Path(env_dir)
    # Resolve relative to packages/shared-rules/vorantheus_rules/schema_validator.py
    return Path(__file__).resolve().parents[2] / "schemas"


class SchemaRegistry:
    """Loads and validates payloads against Vorantheus JSON Schemas v1 (Draft 2020-12)."""

    def __init__(self, schemas_dir: Path | str | None = None) -> None:
        self.schemas_dir = Path(schemas_dir) if schemas_dir else default_schemas_dir()
        self._validators: dict[str, Draft202012Validator] = {}

    def get_validator(self, schema_filename: str) -> Draft202012Validator:
        if schema_filename not in self._validators:
            schema_path = self.schemas_dir / schema_filename
            if not schema_path.exists():
                raise FileNotFoundError(f"Schema not found: {schema_path}")
            with schema_path.open("r", encoding="utf-8") as fh:
                schema = json.load(fh)
            Draft202012Validator.check_schema(schema)
            self._validators[schema_filename] = Draft202012Validator(
                schema, format_checker=FormatChecker()
            )
        return self._validators[schema_filename]

    def validate(self, schema_filename: str, payload: dict[str, Any]) -> list[str]:
        validator = self.get_validator(schema_filename)
        errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.absolute_path))
        formatted: list[str] = []
        for err in errors:
            path = ".".join(str(p) for p in err.absolute_path) or "$"
            formatted.append(f"{path}: {err.message}")
        return formatted
