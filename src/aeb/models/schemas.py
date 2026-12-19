"""JSON Schema Draft 2020-12 loader and validator utilities."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

_REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMAS_DIR = _REPO_ROOT / "schemas"


@lru_cache(maxsize=8)
def load_schema(schema_filename: str) -> dict[str, Any]:
    """Load and cache a JSON schema file from the schemas/ directory."""
    schema_path = SCHEMAS_DIR / schema_filename
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema not found: {schema_path}")
    data: dict[str, Any] = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(data)
    return data


@lru_cache(maxsize=8)
def get_validator(schema_filename: str) -> Draft202012Validator:
    """Return a cached Draft 2020-12 validator for the given schema."""
    return Draft202012Validator(load_schema(schema_filename))


def validate_against_schema(payload: dict[str, Any], schema_filename: str) -> list[str]:
    """Validate payload against schema_filename and return a list of human-readable errors."""
    validator = get_validator(schema_filename)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    formatted: list[str] = []
    for err in errors:
        path = ".".join(str(p) for p in err.path) or "<root>"
        formatted.append(f"{path}: {err.message}")
    return formatted
