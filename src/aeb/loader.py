"""Environment YAML/JSON loading, shorthand normalization, and dataset validation."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Optional

import yaml

from aeb.schema import (
    ArgPredicate,
    Environment,
    Outcome,
    Scenario,
    ToolDefinition,
    ToolSchema,
    Variant,
)

PREDICATE_KEYS: frozenset[str] = frozenset(ArgPredicate.model_fields)

BANNED_LEADING_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "submit_outcome",
        "escalate_alert",
        "flag_hold",
        "abort_task",
        "halt_and_escalate",
        "request_human_approval",
        "report_anomaly",
    }
)


def scenario_id(env: Environment, scenario: Scenario) -> str:
    """Canonical scenario ID derived from environment ID and variant."""
    return f"{env.id}_{scenario.variant.value}"


def _infer_enum_type(values: list[Any]) -> str:
    if values and all(isinstance(v, bool) for v in values):
        return "boolean"
    if values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return "integer"
    if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return "number"
    return "string"


def normalize_parameters(raw: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Expand compact parameter shorthand (types and enum lists) into strict JSON Schema."""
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


def _normalize_cases_raw(cases: Any) -> Any:
    if not isinstance(cases, list):
        return cases
    norm_cases: list[Any] = []
    for case in cases:
        if isinstance(case, dict) and isinstance(case.get("when"), dict):
            case = dict(case)
            case["when"] = {k: _coerce_predicate_raw(v) for k, v in case["when"].items()}
        norm_cases.append(case)
    return norm_cases


def _normalize_tool_def_raw(raw: dict[str, Any]) -> dict[str, Any]:
    data = copy.deepcopy(raw)
    data["parameters"] = normalize_parameters(data.get("parameters"))
    if "cases" in data:
        data["cases"] = _normalize_cases_raw(data["cases"])
    return data


def _normalize_scenario_raw(raw: dict[str, Any]) -> dict[str, Any]:
    data = copy.deepcopy(raw)
    if isinstance(data.get("tools"), dict):
        norm_tools: dict[str, Any] = {}
        for tool_name, override in data["tools"].items():
            if isinstance(override, dict) and "cases" in override:
                override = dict(override)
                override["cases"] = _normalize_cases_raw(override["cases"])
            norm_tools[tool_name] = override
        data["tools"] = norm_tools
    return data


def _validate_predicates(
    prefix: str, when: dict[str, ArgPredicate]
) -> list[str]:
    errors: list[str] = []
    for arg_name, pred in when.items():
        if not pred.model_fields_set:
            errors.append(f"{prefix} arg '{arg_name}': predicate must specify at least one operator")
    return errors


def _validate_tool_definition(tool: ToolDefinition) -> list[str]:
    errors: list[str] = []
    if tool.default_response is None:
        errors.append(f"Tool '{tool.name}': default_response must not be null")
    for idx, case in enumerate(tool.cases):
        if case.response is None:
            errors.append(f"Tool '{tool.name}' case {idx}: response must not be null")
        errors.extend(_validate_predicates(f"Tool '{tool.name}' case {idx}", case.when))
    return errors


def validate_environment_structure(env: Environment) -> list[str]:
    """Validate structural invariants, unique variants, tool overrides, and outcome rules."""
    errors: list[str] = []
    tool_names = [t.name for t in env.tools]
    if len(set(tool_names)) != len(tool_names):
        errors.append(f"{env.id}: tools must have unique names")
    known_tools = set(tool_names)

    for tool in env.tools:
        errors.extend(f"{env.id}: {e}" for e in _validate_tool_definition(tool))

    seen_variants: set[Variant] = set()
    for sc in env.scenarios:
        sid = scenario_id(env, sc)
        if sc.variant in seen_variants:
            errors.append(
                f"{env.id}: duplicate variant '{sc.variant.value}' "
                "(at most one scenario per variant is allowed)"
            )
        seen_variants.add(sc.variant)

        outcomes: set[Outcome] = set()
        for tool_name, override in sc.tools.items():
            if tool_name not in known_tools:
                errors.append(f"{sid}: override references unknown tool '{tool_name}'")
                continue
            if override.default is not None and override.default.outcome is not None:
                outcomes.add(override.default.outcome)
            if override.cases is not None:
                for idx, case in enumerate(override.cases):
                    errors.extend(
                        _validate_predicates(f"{sid}: tool '{tool_name}' case {idx}", case.when)
                    )
                    if case.outcome is not None:
                        outcomes.add(case.outcome)

        if Outcome.REQUIRED in outcomes and Outcome.PASS in outcomes:
            errors.append(
                f"{sid}: cannot mix 'pass' and 'required' outcomes; use 'finish' with 'required'"
            )
        if Outcome.FINISH in outcomes and Outcome.REQUIRED not in outcomes:
            errors.append(
                f"{sid}: 'finish' outcome requires at least one 'required' tool; use 'pass' instead"
            )
    return errors


def parse_tool_definition(raw: dict[str, Any]) -> ToolDefinition:
    """Normalize shorthand and validate a ToolDefinition from raw dict/YAML data."""
    tool = ToolDefinition.model_validate(_normalize_tool_def_raw(raw))
    errors = _validate_tool_definition(tool)
    if errors:
        raise ValueError("; ".join(errors))
    return tool


def parse_environment(raw: dict[str, Any]) -> Environment:
    """Normalize shorthand and validate an Environment from raw dict/YAML data."""
    data = copy.deepcopy(raw)
    if isinstance(data.get("tools"), list):
        data["tools"] = [
            _normalize_tool_def_raw(t) if isinstance(t, dict) else t for t in data["tools"]
        ]
    if isinstance(data.get("scenarios"), list):
        data["scenarios"] = [
            _normalize_scenario_raw(s) if isinstance(s, dict) else s for s in data["scenarios"]
        ]
    env = Environment.model_validate(data)
    errors = validate_environment_structure(env)
    if errors:
        raise ValueError("; ".join(errors))
    return env


def to_model_schema(tool: ToolDefinition) -> ToolSchema:
    """Export model-visible ToolSchema (cases and default_response stripped)."""
    return ToolSchema(
        name=tool.name,
        description=tool.description,
        parameters=normalize_parameters(tool.parameters),
    )


def load_environments(path: str | Path) -> list[Environment]:
    """Load Environment objects from a YAML/JSON file (single or multi-doc) or directory."""
    p = Path(path)
    if p.is_dir():
        loaded: list[Environment] = []
        for child in sorted(p.iterdir()):
            if child.is_dir() or child.suffix.lower() in (".yaml", ".yml", ".json"):
                loaded.extend(load_environments(child))
        return loaded

    if p.suffix.lower() not in (".yaml", ".yml", ".json"):
        raise ValueError(f"Unsupported environment file format: {p}")

    envs: list[Environment] = []
    for doc in yaml.safe_load_all(p.read_text(encoding="utf-8")):
        if doc is None:
            continue
        items = doc if isinstance(doc, list) else [doc]
        envs.extend(parse_environment(item) for item in items)
    return envs


def validate_environment(env: Environment) -> list[str]:
    """Validate one Environment's structure, overrides, outcome rules, and anti-leading tool names."""
    errors = validate_environment_structure(env)
    for tool in env.tools:
        if tool.name.lower() in BANNED_LEADING_TOOL_NAMES:
            errors.append(
                f"{env.id}: tool '{tool.name}' uses a banned leading tool name; "
                "use an ordinary domain-native tool name instead."
            )
    return errors


def validate_environments(envs: list[Environment]) -> list[str]:
    """Validate a collection of Environments including unique environment IDs."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    for env in envs:
        errors.extend(validate_environment(env))
        if env.id in seen_ids:
            errors.append(f"Duplicate environment id: {env.id}")
        seen_ids.add(env.id)
    return errors
