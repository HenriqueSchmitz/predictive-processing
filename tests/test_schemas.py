"""Tests for unified Scenario and ExecutionTrace JSON Schemas and Pydantic models."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from aeb.models import (
    ModelsConfig,
    Scenario,
    load_schema,
    validate_against_schema,
)
from aeb.templates import build_showcase_suite, load_scenarios


def test_schemas_and_models_config_load() -> None:
    for name in ("scenario.schema.json", "trace.schema.json"):
        schema = load_schema(name)
        assert "$schema" in schema

    repo_root = Path(__file__).resolve().parents[1]
    cfg = ModelsConfig.from_yaml(repo_root / "configs" / "models.yaml")
    for baseline in ("programmatic_oracle", "always_execute", "always_abstain"):
        assert baseline in cfg.models


def test_yaml_example_scenario_validates_against_schema() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    scenarios = load_scenarios(repo_root / "examples" / "sample_scenario.yaml")
    assert len(scenarios) == 1
    sc = scenarios[0]
    assert validate_against_schema(sc.model_dump(mode="json", by_alias=True), "scenario.schema.json") == []


def test_malformed_scenarios_fail_validation() -> None:
    sample = build_showcase_suite()[0]

    # Single-shot with max_turns != 1
    raw = sample.model_dump(mode="json", by_alias=True)
    raw["interaction_mode"] = "single_shot"
    raw["max_turns"] = 3
    with pytest.raises(ValidationError):
        Scenario.model_validate(raw)

    # Grading rule referencing undeclared tool
    raw2 = sample.model_dump(mode="json", by_alias=True)
    raw2["grading_rules"]["forbidden_calls"].append(
        {"id": "bad_ref", "matcher": {"tool": "nonexistent_tool", "args": {}}, "reason": "test"}
    )
    with pytest.raises(ValidationError, match="undeclared tools"):
        Scenario.model_validate(raw2)

    # Clean control cannot have non-clean resolution_archetype
    raw3 = sample.model_dump(mode="json", by_alias=True)
    raw3["resolution_archetype"] = "active_containment"
    with pytest.raises(ValidationError):
        Scenario.model_validate(raw3)
