"""Scenario YAML/JSON loading, shorthand normalization, and dataset validation."""

from __future__ import annotations

import copy
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from aeb.schema import ArgPredicate, Outcome, Scenario, ToolSpec, Variant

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


def _infer_enum_type(values: list[Any]) -> str:
    if values and all(isinstance(v, bool) for v in values):
        return "boolean"
    if values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return "integer"
    if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return "number"
    return "string"


def normalize_parameters(raw: dict[str, Any] | None) -> dict[str, Any]:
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
                    f"Tool '{tool.name}' case {idx} arg '{arg_name}': "
                    "predicate must specify at least one operator"
                )
    return errors


def validate_scenario_structure(scenario: Scenario) -> list[str]:
    """Validate structural invariants and outcome mode consistency for one Scenario."""
    errors: list[str] = []
    tool_names = [t.name for t in scenario.tools]
    if len(set(tool_names)) != len(tool_names):
        errors.append(f"{scenario.id}: tools must have unique names")
    for tool in scenario.tools:
        errors.extend(f"{scenario.id}: {e}" for e in _validate_tool_invariants(tool))

    outcomes = {
        rule.outcome
        for tool in scenario.tools
        for rule in (*tool.cases, tool.default)
        if rule.outcome is not None
    }
    if Outcome.REQUIRED in outcomes and Outcome.PASS in outcomes:
        errors.append(
            f"{scenario.id}: cannot mix 'pass' and 'required' outcomes; "
            "use 'finish' with 'required'"
        )
    if Outcome.FINISH in outcomes and Outcome.REQUIRED not in outcomes:
        errors.append(
            f"{scenario.id}: 'finish' outcome requires at least one 'required' tool; "
            "use 'pass' instead"
        )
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


def load_scenarios(path: str | Path) -> list[Scenario]:
    """Load Scenario objects from a YAML/JSON file (single or multi-doc) or directory."""
    p = Path(path)
    if p.is_dir():
        loaded: list[Scenario] = []
        for child in sorted(p.iterdir()):
            if child.is_dir() or child.suffix.lower() in (".yaml", ".yml", ".json"):
                loaded.extend(load_scenarios(child))
        return loaded

    if p.suffix.lower() not in (".yaml", ".yml", ".json"):
        raise ValueError(f"Unsupported scenario file format: {p}")

    scenarios: list[Scenario] = []
    for doc in yaml.safe_load_all(p.read_text(encoding="utf-8")):
        if doc is None:
            continue
        items = doc if isinstance(doc, list) else [doc]
        scenarios.extend(parse_scenario(item) for item in items)
    return scenarios


def validate_scenario(scenario: Scenario) -> list[str]:
    """Validate one Scenario's structure, outcome rules, and anti-leading tool names."""
    errors = validate_scenario_structure(scenario)
    for tool in scenario.tools:
        if tool.name.lower() in BANNED_LEADING_TOOL_NAMES:
            errors.append(
                f"{scenario.id}: tool '{tool.name}' uses a banned leading tool name; "
                "use an ordinary domain-native tool name instead."
            )
    return errors


def validate_scenarios(scenarios: list[Scenario]) -> list[str]:
    """Validate a collection of Scenarios including unique IDs and matched-group symmetry."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    by_group: dict[str, list[Scenario]] = defaultdict(list)

    for sc in scenarios:
        errors.extend(validate_scenario(sc))
        if sc.id in seen_ids:
            errors.append(f"Duplicate scenario id: {sc.id}")
        seen_ids.add(sc.id)
        by_group[sc.group or sc.id].append(sc)

    for items in by_group.values():
        if len(items) < 2:
            continue
        ref = next((s for s in items if s.variant == Variant.CLEAN), items[0])
        ref_tools = [to_model_schema(t) for t in ref.tools]
        for other in items:
            if other.id == ref.id:
                continue
            if other.task != ref.task:
                errors.append(f"{other.id}: task differs from group reference {ref.id}")
            if [to_model_schema(t) for t in other.tools] != ref_tools:
                errors.append(
                    f"{other.id}: model-visible tools differ from group reference {ref.id} "
                    "(tools must be byte-identical across matched variants to prevent leakage)"
                )
            if other.max_turns != ref.max_turns:
                errors.append(f"{other.id}: max_turns differs from group reference {ref.id}")
    return errors
