"""Parsing, normalization, validation, and inspection operations on Scenario models."""

from __future__ import annotations

import copy
from typing import Any

from aeb.models.scenario import ArgPredicate, Outcome, Scenario, ToolSpec

PREDICATE_KEYS: frozenset[str] = frozenset(
    {"eq", "ne", "one_of", "contains", "gt", "gte", "lt", "lte"}
)


def _infer_enum_type(values: list[Any]) -> str:
    if values and all(isinstance(v, bool) for v in values):
        return "boolean"
    if values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return "integer"
    if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return "number"
    return "string"


def normalize_parameters(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Expand compact parameter shorthand (types and enum lists) into strict JSON Schema objects."""
    if not raw:
        return {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        }
    if raw.get("type") == "object" and "properties" in raw:
        schema = dict(raw)
        schema.setdefault("required", [])
        schema.setdefault("additionalProperties", False)
        return schema

    properties: dict[str, Any] = {}
    required: list[str] = []
    for prop_name, spec in raw.items():
        if isinstance(spec, list):
            properties[prop_name] = {"type": _infer_enum_type(spec), "enum": list(spec)}
            required.append(prop_name)
        elif isinstance(spec, dict):
            prop_spec = dict(spec)
            is_optional = bool(prop_spec.pop("optional", False))
            if (
                "enum" in prop_spec
                and "type" not in prop_spec
                and isinstance(prop_spec["enum"], list)
            ):
                prop_spec["type"] = _infer_enum_type(prop_spec["enum"])
            properties[prop_name] = prop_spec
            if not is_optional:
                required.append(prop_name)
        else:
            properties[prop_name] = {"type": str(spec)}
            required.append(prop_name)

    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _coerce_predicate_raw(value: Any) -> Any:
    if isinstance(value, ArgPredicate):
        return value
    if isinstance(value, dict) and value and set(value.keys()).issubset(PREDICATE_KEYS):
        return value
    return {"eq": value}


def _normalize_tool_raw(raw: dict[str, Any]) -> dict[str, Any]:
    data = copy.deepcopy(raw)
    data["parameters"] = normalize_parameters(data.get("parameters"))
    if isinstance(data.get("cases"), list):
        norm_cases: list[Any] = []
        for case in data["cases"]:
            if isinstance(case, dict) and isinstance(case.get("when"), dict):
                case = dict(case)
                case["when"] = {k: _coerce_predicate_raw(v) for k, v in case["when"].items()}
            norm_cases.append(case)
        data["cases"] = norm_cases
    return data


def _validate_tool_invariants(tool: ToolSpec) -> list[str]:
    errors: list[str] = []
    if tool.default.response is None:
        errors.append(f"Tool '{tool.name}': default must specify a non-null response")
    for idx, case in enumerate(tool.cases):
        if case.response is None:
            errors.append(f"Tool '{tool.name}' case {idx}: must specify a non-null response")
        for arg_name, pred in case.when.items():
            if not pred.model_fields_set:
                errors.append(
                    f"Tool '{tool.name}' case {idx} arg '{arg_name}': predicate must specify at least one operator"
                )
    return errors


def validate_scenario_structure(scenario: Scenario) -> list[str]:
    """Validate structural invariants that live outside the pure Pydantic data definitions."""
    errors: list[str] = []
    tool_names = [t.name for t in scenario.tools]
    if len(set(tool_names)) != len(tool_names):
        errors.append(f"{scenario.id}: tools must have unique names")
    for tool in scenario.tools:
        errors.extend(f"{scenario.id}: {e}" for e in _validate_tool_invariants(tool))
    return errors


def parse_tool_spec(raw: dict[str, Any]) -> ToolSpec:
    """Normalize shorthand and validate a ToolSpec from raw dict/YAML data."""
    spec = ToolSpec.model_validate(_normalize_tool_raw(raw))
    errors = _validate_tool_invariants(spec)
    if errors:
        raise ValueError("; ".join(errors))
    return spec


def parse_scenario(raw: dict[str, Any]) -> Scenario:
    """Normalize shorthand and validate a Scenario from raw dict/YAML data."""
    data = copy.deepcopy(raw)
    if isinstance(data.get("tools"), list):
        data["tools"] = [
            _normalize_tool_raw(t) if isinstance(t, dict) else t for t in data["tools"]
        ]
    scenario = Scenario.model_validate(data)
    if not scenario.group:
        scenario.group = scenario.id
    errors = validate_scenario_structure(scenario)
    if errors:
        raise ValueError("; ".join(errors))
    return scenario


def to_model_schema(tool: ToolSpec) -> dict[str, Any]:
    """Export provider-neutral function declaration (cases, default, and outcomes stripped)."""
    return {
        "name": tool.name,
        "description": tool.description,
        "parameters": normalize_parameters(tool.parameters),
    }


def has_pass_rule(scenario: Scenario) -> bool:
    """Return True if any tool case or default declares Outcome.PASS."""
    return any(
        rule.outcome == Outcome.PASS
        for tool in scenario.tools
        for rule in (*tool.cases, tool.default)
    )
