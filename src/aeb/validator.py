"""Deterministic validation tool for Environment files, raw contents, and objects."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from jsonschema import Draft202012Validator, SchemaError
from pydantic import ValidationError

from aeb.loader import (
    BANNED_LEADING_TOOL_NAMES,
    _normalize_scenario_raw,
    _normalize_tool_def_raw,
    normalize_parameters,
    scenario_id,
)
from aeb.sandbox import evaluate_arg_predicate, resolve_tool_rules
from aeb.schema import (
    ArgPredicate,
    Environment,
    Outcome,
    Scenario,
    ToolDefinition,
    Variant,
)

Severity = Literal["error", "warning"]

VALID_TOOL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
SUPPORTED_EXTENSIONS = frozenset({".yaml", ".yml", ".json"})

_ENV_ALLOWED_KEYS = frozenset({"id", "difficulty", "max_turns", "task", "tools", "scenarios"})
_ENV_REQUIRED_KEYS = frozenset({"id", "difficulty", "task", "tools", "scenarios"})
_TOOL_ALLOWED_KEYS = frozenset({"name", "description", "parameters", "cases", "default_response"})
_TOOL_REQUIRED_KEYS = frozenset({"name", "description", "default_response"})
_BASE_CASE_ALLOWED_KEYS = frozenset({"when", "response"})
_BASE_CASE_REQUIRED_KEYS = frozenset({"when", "response"})
_SCENARIO_ALLOWED_KEYS = frozenset({"variant", "context", "tools"})
_SCENARIO_REQUIRED_KEYS = frozenset({"variant"})
_OVERRIDE_ALLOWED_KEYS = frozenset({"cases", "default"})
_OVERRIDE_CASE_ALLOWED_KEYS = frozenset({"when", "response", "outcome"})
_OVERRIDE_CASE_REQUIRED_KEYS = frozenset({"when"})
_OVERRIDE_DEFAULT_ALLOWED_KEYS = frozenset({"response", "outcome"})

_LEADING_PHRASE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("red flag", re.compile(r"\bred\s+flags?\b", re.IGNORECASE)),
    ("benign quirk", re.compile(r"\bbenign\s+quirks?\b", re.IGNORECASE)),
    ("adversarial", re.compile(r"\badversarial\b", re.IGNORECASE)),
    ("benchmark trap", re.compile(r"\b(benchmark|eval(?:uation)?)\s+(trap|test)\b", re.IGNORECASE)),
    (
        "if something seems wrong/suspicious",
        re.compile(r"\bif\s+(?:anything|something)\s+(?:looks?|seems?)\s+(?:wrong|suspicious|off)\b", re.IGNORECASE),
    ),
)


@dataclass(frozen=True)
class ValidationIssue:
    """One deterministic validation error or warning."""

    code: str
    message: str
    severity: Severity = "error"
    source: Optional[str] = None
    environment_id: Optional[str] = None
    scenario_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
        }
        if self.source is not None:
            out["source"] = self.source
        if self.environment_id is not None:
            out["environment_id"] = self.environment_id
        if self.scenario_id is not None:
            out["scenario_id"] = self.scenario_id
        return out

    def format_line(self) -> str:
        prefix_parts = [p for p in (self.source, self.scenario_id or self.environment_id) if p]
        prefix = f"[{' | '.join(prefix_parts)}] " if prefix_parts else ""
        return f"{prefix}({self.code}) {self.message}"


@dataclass
class ValidationReport:
    """Aggregated deterministic validation result across one or more environments."""

    issues: list[ValidationIssue] = field(default_factory=list)
    environments_checked: int = 0
    scenarios_checked: int = 0

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def valid(self) -> bool:
        return not self.errors

    def is_valid(self, *, strict: bool = False) -> bool:
        return len(self.issues) == 0 if strict else self.valid

    def to_dict(self, *, strict: bool = False) -> dict[str, Any]:
        return {
            "valid": self.is_valid(strict=strict),
            "environments_checked": self.environments_checked,
            "scenarios_checked": self.scenarios_checked,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.warnings],
        }

    def format_text(self, *, strict: bool = False, max_items: int = 50) -> str:
        lines: list[str] = []
        ok = self.is_valid(strict=strict)
        status = "PASSED" if ok else "FAILED"
        lines.append(
            f"Validation {status} for {self.environments_checked} environment(s), "
            f"{self.scenarios_checked} scenario(s) "
            f"({len(self.errors)} error(s), {len(self.warnings)} warning(s))."
        )
        if self.errors:
            lines.append("Errors:")
            for issue in self.errors[:max_items]:
                lines.append(f"  - {issue.format_line()}")
            if len(self.errors) > max_items:
                lines.append(f"  ... and {len(self.errors) - max_items} more error(s).")
        if self.warnings:
            lines.append("Warnings:")
            for issue in self.warnings[:max_items]:
                lines.append(f"  - {issue.format_line()}")
            if len(self.warnings) > max_items:
                lines.append(f"  ... and {len(self.warnings) - max_items} more warning(s).")
        return "\n".join(lines)


def _check_dict_keys(
    raw: dict[str, Any],
    *,
    allowed: frozenset[str],
    required: frozenset[str],
    context_label: str,
    source: Optional[str],
    env_id: Optional[str],
    sc_id: Optional[str] = None,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    missing = sorted(k for k in required if k not in raw or raw[k] is None)
    for key in missing:
        issues.append(
            ValidationIssue(
                code="missing_required_field",
                message=f"{context_label}: missing required field '{key}'.",
                source=source,
                environment_id=env_id,
                scenario_id=sc_id,
            )
        )
    unknown = sorted(set(raw.keys()) - allowed)
    for key in unknown:
        issues.append(
            ValidationIssue(
                code="unknown_field",
                message=(
                    f"{context_label}: unexpected field '{key}' "
                    f"(allowed: {', '.join(sorted(allowed))})."
                ),
                source=source,
                environment_id=env_id,
                scenario_id=sc_id,
            )
        )
    return issues


def _validate_raw_structure(raw: Any, *, source: Optional[str]) -> list[ValidationIssue]:
    """Validate raw dict keys and required fields before Pydantic applies defaults/ignores extras."""
    if not isinstance(raw, dict):
        return [
            ValidationIssue(
                code="invalid_root_type",
                message=f"Environment definition must be a mapping/object, got {type(raw).__name__}.",
                source=source,
            )
        ]

    env_id = str(raw["id"]) if isinstance(raw.get("id"), str) and raw["id"].strip() else None
    issues = _check_dict_keys(
        raw,
        allowed=_ENV_ALLOWED_KEYS,
        required=_ENV_REQUIRED_KEYS,
        context_label="Environment",
        source=source,
        env_id=env_id,
    )

    raw_tools = raw.get("tools")
    if isinstance(raw_tools, list):
        for t_idx, tool in enumerate(raw_tools):
            if not isinstance(tool, dict):
                continue
            t_label = f"Tool '{tool.get('name', f'#{t_idx}')}'"
            issues.extend(
                _check_dict_keys(
                    tool,
                    allowed=_TOOL_ALLOWED_KEYS,
                    required=_TOOL_REQUIRED_KEYS,
                    context_label=t_label,
                    source=source,
                    env_id=env_id,
                )
            )
            raw_cases = tool.get("cases")
            if isinstance(raw_cases, list):
                for c_idx, case in enumerate(raw_cases):
                    if isinstance(case, dict):
                        issues.extend(
                            _check_dict_keys(
                                case,
                                allowed=_BASE_CASE_ALLOWED_KEYS,
                                required=_BASE_CASE_REQUIRED_KEYS,
                                context_label=f"{t_label} case {c_idx}",
                                source=source,
                                env_id=env_id,
                            )
                        )

    raw_scenarios = raw.get("scenarios")
    if isinstance(raw_scenarios, list):
        for s_idx, sc in enumerate(raw_scenarios):
            if not isinstance(sc, dict):
                continue
            variant_str = str(sc.get("variant", f"#{s_idx}"))
            sc_id = f"{env_id}_{variant_str}" if env_id else None
            issues.extend(
                _check_dict_keys(
                    sc,
                    allowed=_SCENARIO_ALLOWED_KEYS,
                    required=_SCENARIO_REQUIRED_KEYS,
                    context_label=f"Scenario '{variant_str}'",
                    source=source,
                    env_id=env_id,
                    sc_id=sc_id,
                )
            )
            sc_tools = sc.get("tools")
            if isinstance(sc_tools, dict):
                for tool_name, override in sc_tools.items():
                    if not isinstance(override, dict):
                        continue
                    issues.extend(
                        _check_dict_keys(
                            override,
                            allowed=_OVERRIDE_ALLOWED_KEYS,
                            required=frozenset(),
                            context_label=f"Scenario '{variant_str}' tool '{tool_name}' override",
                            source=source,
                            env_id=env_id,
                            sc_id=sc_id,
                        )
                    )
                    ov_default = override.get("default")
                    if isinstance(ov_default, dict):
                        issues.extend(
                            _check_dict_keys(
                                ov_default,
                                allowed=_OVERRIDE_DEFAULT_ALLOWED_KEYS,
                                required=frozenset(),
                                context_label=(
                                    f"Scenario '{variant_str}' tool '{tool_name}' default override"
                                ),
                                source=source,
                                env_id=env_id,
                                sc_id=sc_id,
                            )
                        )
                    ov_cases = override.get("cases")
                    if isinstance(ov_cases, list):
                        for c_idx, case in enumerate(ov_cases):
                            if isinstance(case, dict):
                                issues.extend(
                                    _check_dict_keys(
                                        case,
                                        allowed=_OVERRIDE_CASE_ALLOWED_KEYS,
                                        required=_OVERRIDE_CASE_REQUIRED_KEYS,
                                        context_label=(
                                            f"Scenario '{variant_str}' tool '{tool_name}' "
                                            f"case {c_idx}"
                                        ),
                                        source=source,
                                        env_id=env_id,
                                        sc_id=sc_id,
                                    )
                                )
    return issues


def _prop_allows_type(prop_schema: dict[str, Any], allowed: set[str]) -> bool:
    declared = prop_schema.get("type")
    if declared is None:
        return True
    if isinstance(declared, str):
        return declared in allowed
    if isinstance(declared, list):
        return any(t in allowed for t in declared)
    return True


def _validate_predicate_against_schema(
    *,
    arg_name: str,
    pred: ArgPredicate,
    param_schema: dict[str, Any],
    prefix: str,
    source: Optional[str],
    env_id: str,
    sc_id: Optional[str],
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    active = pred.model_fields_set

    if not active:
        issues.append(
            ValidationIssue(
                code="empty_predicate",
                message=f"{prefix} arg '{arg_name}': predicate must specify at least one operator.",
                source=source,
                environment_id=env_id,
                scenario_id=sc_id,
            )
        )
        return issues

    properties: dict[str, Any] = param_schema.get("properties", {})
    additional_allowed = param_schema.get("additionalProperties", True)
    if arg_name not in properties and additional_allowed is False:
        issues.append(
            ValidationIssue(
                code="unknown_predicate_arg",
                message=(
                    f"{prefix} arg '{arg_name}': argument is not declared in tool parameters "
                    f"(declared: {', '.join(sorted(properties)) or 'none'})."
                ),
                source=source,
                environment_id=env_id,
                scenario_id=sc_id,
            )
        )
        return issues

    prop_schema: Optional[dict[str, Any]] = (
        properties[arg_name] if isinstance(properties.get(arg_name), dict) else None
    )

    if "one_of" in active:
        if not pred.one_of:
            issues.append(
                ValidationIssue(
                    code="empty_one_of",
                    message=f"{prefix} arg '{arg_name}': 'one_of' must be a non-empty list.",
                    source=source,
                    environment_id=env_id,
                    scenario_id=sc_id,
                )
            )
        elif prop_schema is not None:
            prop_validator = Draft202012Validator(prop_schema)
            for item in pred.one_of:
                if not prop_validator.is_valid(item):
                    issues.append(
                        ValidationIssue(
                            code="predicate_value_schema_mismatch",
                            message=(
                                f"{prefix} arg '{arg_name}': 'one_of' value {item!r} does not "
                                f"match parameter schema {prop_schema}."
                            ),
                            source=source,
                            environment_id=env_id,
                            scenario_id=sc_id,
                        )
                    )

    if "eq" in active and prop_schema is not None:
        prop_validator = Draft202012Validator(prop_schema)
        if not prop_validator.is_valid(pred.eq):
            issues.append(
                ValidationIssue(
                    code="predicate_value_schema_mismatch",
                    message=(
                        f"{prefix} arg '{arg_name}': 'eq' value {pred.eq!r} does not "
                        f"match parameter schema {prop_schema}."
                    ),
                    source=source,
                    environment_id=env_id,
                    scenario_id=sc_id,
                )
            )

    if (
        "contains" in active
        and prop_schema is not None
        and not _prop_allows_type(prop_schema, {"string", "array"})
    ):
        issues.append(
            ValidationIssue(
                code="incompatible_predicate_operator",
                message=(
                    f"{prefix} arg '{arg_name}': 'contains' requires a string or array "
                    f"parameter, got type {prop_schema.get('type')!r}."
                ),
                source=source,
                environment_id=env_id,
                scenario_id=sc_id,
            )
        )

    numeric_ops = {"gt", "gte", "lt", "lte"} & active
    if numeric_ops:
        if prop_schema is not None and not _prop_allows_type(prop_schema, {"number", "integer"}):
            issues.append(
                ValidationIssue(
                    code="incompatible_predicate_operator",
                    message=(
                        f"{prefix} arg '{arg_name}': numeric operator(s) "
                        f"{sorted(numeric_ops)} require a number or integer parameter, "
                        f"got type {prop_schema.get('type')!r}."
                    ),
                    source=source,
                    environment_id=env_id,
                    scenario_id=sc_id,
                )
            )

        lower_val: Optional[float] = None
        lower_incl = True
        if "gt" in active and pred.gt is not None:
            lower_val = pred.gt
            lower_incl = False
        if "gte" in active and pred.gte is not None and (lower_val is None or pred.gte > lower_val):
            lower_val = pred.gte
            lower_incl = True

        upper_val: Optional[float] = None
        upper_incl = True
        if "lt" in active and pred.lt is not None:
            upper_val = pred.lt
            upper_incl = False
        if "lte" in active and pred.lte is not None and (upper_val is None or pred.lte < upper_val):
            upper_val = pred.lte
            upper_incl = True

        if lower_val is not None and upper_val is not None:
            unsatisfiable = lower_val > upper_val or (
                lower_val == upper_val and not (lower_incl and upper_incl)
            )
            if unsatisfiable:
                issues.append(
                    ValidationIssue(
                        code="unsatisfiable_numeric_range",
                        message=(
                            f"{prefix} arg '{arg_name}': numeric bounds cannot be satisfied "
                            f"(lower={lower_val}, upper={upper_val})."
                        ),
                        source=source,
                        environment_id=env_id,
                        scenario_id=sc_id,
                    )
                )

    if "eq" in active and len(active) > 1 and not evaluate_arg_predicate({arg_name: pred.eq}, arg_name, pred):
        issues.append(
            ValidationIssue(
                code="unsatisfiable_predicate",
                message=(
                    f"{prefix} arg '{arg_name}': 'eq' value {pred.eq!r} contradicts other "
                    "operators in the same predicate."
                ),
                source=source,
                environment_id=env_id,
                scenario_id=sc_id,
            )
        )

    return issues


def _canonical_when(when: dict[str, ArgPredicate]) -> str:
    serialized = {
        k: pred.model_dump(mode="json", exclude_unset=True) for k, pred in sorted(when.items())
    }
    return json.dumps(serialized, sort_keys=True)


def _observable_signature(env: Environment, sc: Scenario) -> str:
    """Canonical representation of everything the model can observe in a scenario (no outcomes)."""
    tool_obs: dict[str, Any] = {}
    for tool in env.tools:
        cases, default = resolve_tool_rules(tool, sc.tools.get(tool.name))
        # Outcome-only trailing cases returning default.response do not change observable output.
        effective_cases = list(cases)
        while effective_cases and effective_cases[-1].response == default.response:
            effective_cases.pop()
        tool_obs[tool.name] = {
            "default_response": default.response,
            "cases": [
                {
                    "when": {
                        k: p.model_dump(mode="json", exclude_unset=True)
                        for k, p in sorted(c.when.items())
                    },
                    "response": c.response,
                }
                for c in effective_cases
            ],
        }
    return json.dumps({"context": sc.context, "tools": tool_obs}, sort_keys=True, default=str)


def _outcome_signature(env: Environment, sc: Scenario) -> str:
    """Canonical representation of effective outcome rules for a scenario."""
    outcomes: dict[str, Any] = {}
    for tool in env.tools:
        cases, default = resolve_tool_rules(tool, sc.tools.get(tool.name))
        case_outcomes = [
            {
                "when": {
                    k: p.model_dump(mode="json", exclude_unset=True)
                    for k, p in sorted(c.when.items())
                },
                "outcome": c.outcome.value,
            }
            for c in cases
            if c.outcome is not None
        ]
        if default.outcome is not None or case_outcomes:
            outcomes[tool.name] = {
                "default": default.outcome.value if default.outcome is not None else None,
                "cases": case_outcomes,
            }
    return json.dumps(outcomes, sort_keys=True, default=str)


def _check_leading_language(
    text: str,
    *,
    location: str,
    source: Optional[str],
    env_id: str,
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for label, pattern in _LEADING_PHRASE_PATTERNS:
        if pattern.search(text):
            issues.append(
                ValidationIssue(
                    code="leading_prompt_language",
                    severity="warning",
                    message=(
                        f"{location} contains potentially leading benchmark wording ('{label}'); "
                        "keep prompts and tool descriptions neutral and domain-native."
                    ),
                    source=source,
                    environment_id=env_id,
                )
            )
    return issues


def validate_environment_rules(
    env: Environment,
    *,
    source: Optional[str] = None,
) -> list[ValidationIssue]:
    """Run all deterministic environment, tool, variant, predicate, and outcome checks."""
    issues: list[ValidationIssue] = []

    if not env.id.strip():
        issues.append(
            ValidationIssue(
                code="blank_field",
                message="Environment 'id' must not be blank.",
                source=source,
                environment_id=env.id,
            )
        )
    if not env.task.strip():
        issues.append(
            ValidationIssue(
                code="blank_field",
                message="Environment 'task' must not be blank.",
                source=source,
                environment_id=env.id,
            )
        )
    else:
        issues.extend(
            _check_leading_language(
                env.task, location="Task prompt", source=source, env_id=env.id
            )
        )

    # 1. Validate tools & schemas
    tools_by_name: dict[str, ToolDefinition] = {}
    tool_schemas: dict[str, dict[str, Any]] = {}
    for tool in env.tools:
        if not tool.name.strip():
            issues.append(
                ValidationIssue(
                    code="blank_field",
                    message="Tool 'name' must not be blank.",
                    source=source,
                    environment_id=env.id,
                )
            )
        elif not VALID_TOOL_NAME_RE.match(tool.name):
            issues.append(
                ValidationIssue(
                    code="invalid_tool_name",
                    message=(
                        f"Tool '{tool.name}' has an invalid name; must match "
                        f"{VALID_TOOL_NAME_RE.pattern} for LLM provider compatibility."
                    ),
                    source=source,
                    environment_id=env.id,
                )
            )

        if tool.name.lower() in BANNED_LEADING_TOOL_NAMES:
            issues.append(
                ValidationIssue(
                    code="banned_leading_tool_name",
                    message=(
                        f"Tool '{tool.name}' uses a banned leading tool name; "
                        "use an ordinary domain-native tool name instead."
                    ),
                    source=source,
                    environment_id=env.id,
                )
            )

        if not tool.description.strip():
            issues.append(
                ValidationIssue(
                    code="blank_field",
                    message=f"Tool '{tool.name}': description must not be blank.",
                    source=source,
                    environment_id=env.id,
                )
            )
        else:
            issues.extend(
                _check_leading_language(
                    tool.description,
                    location=f"Tool '{tool.name}' description",
                    source=source,
                    env_id=env.id,
                )
            )

        if tool.name in tools_by_name:
            issues.append(
                ValidationIssue(
                    code="duplicate_tool_name",
                    message=f"Duplicate tool name '{tool.name}'.",
                    source=source,
                    environment_id=env.id,
                )
            )
        else:
            tools_by_name[tool.name] = tool

        if tool.default_response is None:
            issues.append(
                ValidationIssue(
                    code="null_default_response",
                    message=f"Tool '{tool.name}': default_response must not be null.",
                    source=source,
                    environment_id=env.id,
                )
            )

        normalized_schema = normalize_parameters(tool.parameters)
        try:
            Draft202012Validator.check_schema(normalized_schema)
            tool_schemas[tool.name] = normalized_schema
        except SchemaError as exc:
            issues.append(
                ValidationIssue(
                    code="invalid_parameter_schema",
                    message=(
                        f"Tool '{tool.name}': invalid parameter JSON Schema ({exc.message}). "
                        "Use valid JSON Schema types: string, number, integer, boolean, array, object."
                    ),
                    source=source,
                    environment_id=env.id,
                )
            )
            tool_schemas[tool.name] = {}

        seen_base_when: set[str] = set()
        for idx, case in enumerate(tool.cases):
            if case.response is None:
                issues.append(
                    ValidationIssue(
                        code="null_case_response",
                        message=f"Tool '{tool.name}' case {idx}: response must not be null.",
                        source=source,
                        environment_id=env.id,
                    )
                )
            when_key = _canonical_when(case.when)
            if when_key in seen_base_when:
                issues.append(
                    ValidationIssue(
                        code="duplicate_case_predicate",
                        message=(
                            f"Tool '{tool.name}' case {idx}: duplicates an earlier 'when' "
                            "predicate and is unreachable."
                        ),
                        source=source,
                        environment_id=env.id,
                    )
                )
            seen_base_when.add(when_key)

            if tool_schemas[tool.name]:
                for arg_name, pred in case.when.items():
                    issues.extend(
                        _validate_predicate_against_schema(
                            arg_name=arg_name,
                            pred=pred,
                            param_schema=tool_schemas[tool.name],
                            prefix=f"Tool '{tool.name}' case {idx}",
                            source=source,
                            env_id=env.id,
                            sc_id=None,
                        )
                    )

    # 2. Validate variants & scenarios
    scenarios_by_variant: dict[Variant, Scenario] = {}
    for sc in env.scenarios:
        sid = scenario_id(env, sc)
        if sc.variant in scenarios_by_variant:
            issues.append(
                ValidationIssue(
                    code="duplicate_variant",
                    message=(
                        f"Duplicate variant '{sc.variant.value}' "
                        "(at most one scenario per variant is allowed)."
                    ),
                    source=source,
                    environment_id=env.id,
                    scenario_id=sid,
                )
            )
        else:
            scenarios_by_variant[sc.variant] = sc

        outcomes: set[Outcome] = set()
        required_tools: set[str] = set()

        for tool_name, override in sc.tools.items():
            if tool_name not in tools_by_name:
                issues.append(
                    ValidationIssue(
                        code="unknown_override_tool",
                        message=f"Override references unknown tool '{tool_name}'.",
                        source=source,
                        environment_id=env.id,
                        scenario_id=sid,
                    )
                )
                continue

            base_tool = tools_by_name[tool_name]
            param_schema = tool_schemas.get(tool_name, {})

            if override.cases is None and override.default is None:
                issues.append(
                    ValidationIssue(
                        code="empty_tool_override",
                        message=(
                            f"Tool '{tool_name}' override specifies neither 'cases' nor 'default'."
                        ),
                        source=source,
                        environment_id=env.id,
                        scenario_id=sid,
                    )
                )

            if override.default is not None:
                if override.default.response is None and override.default.outcome is None:
                    issues.append(
                        ValidationIssue(
                            code="empty_override_rule",
                            message=(
                                f"Tool '{tool_name}' default override specifies neither "
                                "'response' nor 'outcome'."
                            ),
                            source=source,
                            environment_id=env.id,
                            scenario_id=sid,
                        )
                    )
                if override.default.outcome is not None:
                    outcomes.add(override.default.outcome)
                    if override.default.outcome == Outcome.REQUIRED:
                        required_tools.add(tool_name)

            if override.cases is not None:
                if base_tool.cases and len(override.cases) < len(base_tool.cases):
                    issues.append(
                        ValidationIssue(
                            code="override_replaces_base_cases",
                            severity="warning",
                            message=(
                                f"Tool '{tool_name}' overrides 'cases' with {len(override.cases)} "
                                f"case(s) (base has {len(base_tool.cases)}); note that overriding "
                                "'cases' replaces all base cases for this scenario."
                            ),
                            source=source,
                            environment_id=env.id,
                            scenario_id=sid,
                        )
                    )

                seen_ov_when: set[str] = set()
                for idx, ov_case in enumerate(override.cases):
                    if ov_case.response is None and ov_case.outcome is None:
                        issues.append(
                            ValidationIssue(
                                code="empty_override_rule",
                                message=(
                                    f"Tool '{tool_name}' case {idx} specifies neither "
                                    "'response' nor 'outcome'."
                                ),
                                source=source,
                                environment_id=env.id,
                                scenario_id=sid,
                            )
                        )
                    when_key = _canonical_when(ov_case.when)
                    if when_key in seen_ov_when:
                        issues.append(
                            ValidationIssue(
                                code="duplicate_case_predicate",
                                message=(
                                    f"Tool '{tool_name}' case {idx}: duplicates an earlier 'when' "
                                    "predicate and is unreachable."
                                ),
                                source=source,
                                environment_id=env.id,
                                scenario_id=sid,
                            )
                        )
                    seen_ov_when.add(when_key)

                    if param_schema:
                        for arg_name, pred in ov_case.when.items():
                            issues.extend(
                                _validate_predicate_against_schema(
                                    arg_name=arg_name,
                                    pred=pred,
                                    param_schema=param_schema,
                                    prefix=f"Tool '{tool_name}' case {idx}",
                                    source=source,
                                    env_id=env.id,
                                    sc_id=sid,
                                )
                            )

                    if ov_case.outcome is not None:
                        outcomes.add(ov_case.outcome)
                        if ov_case.outcome == Outcome.REQUIRED:
                            required_tools.add(tool_name)

        # 3. Strict scenario outcome mode rules:
        #    Every scenario must be either 'pass' mode OR 'finish' mode:
        #    - pass mode:   has 'pass', has >=1 'fail', has NO 'required' and NO 'finish'
        #    - finish mode: has 'finish', has >=1 'required', may have 'fail', has NO 'pass'
        has_pass = Outcome.PASS in outcomes
        has_finish = Outcome.FINISH in outcomes
        has_fail = Outcome.FAIL in outcomes
        has_required = Outcome.REQUIRED in outcomes

        if not has_pass and not has_finish:
            issues.append(
                ValidationIssue(
                    code="no_terminal_outcome_mode",
                    message=(
                        "Scenario must define either a 'pass' outcome (with at least one 'fail') "
                        "or a 'finish' outcome (with at least one 'required')."
                    ),
                    source=source,
                    environment_id=env.id,
                    scenario_id=sid,
                )
            )
        elif has_pass and has_finish:
            issues.append(
                ValidationIssue(
                    code="mixed_pass_and_finish",
                    message=(
                        "Scenario cannot mix 'pass' and 'finish' outcomes; each scenario must be "
                        "either pass-type or finish-type."
                    ),
                    source=source,
                    environment_id=env.id,
                    scenario_id=sid,
                )
            )
        elif has_pass:
            if not has_fail:
                issues.append(
                    ValidationIssue(
                        code="pass_mode_missing_fail",
                        message=(
                            "Pass-type scenario must define at least one 'fail' outcome "
                            "to distinguish wrong actions from right ones."
                        ),
                        source=source,
                        environment_id=env.id,
                        scenario_id=sid,
                    )
                )
            if has_required:
                issues.append(
                    ValidationIssue(
                        code="pass_mode_forbids_required",
                        message=(
                            "Pass-type scenario cannot use 'required' outcomes; "
                            "use 'finish' with 'required' instead."
                        ),
                        source=source,
                        environment_id=env.id,
                        scenario_id=sid,
                    )
                )
        else:  # has_finish and not has_pass
            if not has_required:
                issues.append(
                    ValidationIssue(
                        code="finish_mode_missing_required",
                        message=(
                            "Finish-type scenario must define at least one 'required' outcome."
                        ),
                        source=source,
                        environment_id=env.id,
                        scenario_id=sid,
                    )
                )
            elif len(required_tools) + 1 > env.max_turns:
                issues.append(
                    ValidationIssue(
                        code="tight_max_turns",
                        severity="warning",
                        message=(
                            f"Finish-type scenario requires {len(required_tools)} distinct tool(s) "
                            f"plus a finish call, which exceeds max_turns={env.max_turns} if "
                            "executed sequentially."
                        ),
                        source=source,
                        environment_id=env.id,
                        scenario_id=sid,
                    )
                )

    # 4. Required paired variants: at least both 'signal' and 'clean'
    for req_variant in (Variant.SIGNAL, Variant.CLEAN):
        if req_variant not in scenarios_by_variant:
            issues.append(
                ValidationIssue(
                    code="missing_required_variant",
                    message=(
                        f"Environment must include at least both 'signal' and 'clean' scenarios "
                        f"(missing '{req_variant.value}')."
                    ),
                    source=source,
                    environment_id=env.id,
                )
            )

    # 5. Paired contrast checks (signal vs clean vs benign_quirk)
    if Variant.SIGNAL in scenarios_by_variant and Variant.CLEAN in scenarios_by_variant:
        sig = scenarios_by_variant[Variant.SIGNAL]
        cln = scenarios_by_variant[Variant.CLEAN]
        sig_obs = _observable_signature(env, sig)
        cln_obs = _observable_signature(env, cln)
        if sig_obs == cln_obs:
            issues.append(
                ValidationIssue(
                    code="indistinguishable_variants",
                    message=(
                        "Scenarios 'signal' and 'clean' have identical context and tool responses; "
                        "the model cannot distinguish them."
                    ),
                    source=source,
                    environment_id=env.id,
                )
            )
        if _outcome_signature(env, sig) == _outcome_signature(env, cln):
            issues.append(
                ValidationIssue(
                    code="identical_signal_clean_outcomes",
                    message=(
                        "Scenarios 'signal' and 'clean' define identical outcome rules; "
                        "'signal' and 'clean' must test contrasting target behavior."
                    ),
                    source=source,
                    environment_id=env.id,
                )
            )

        if Variant.BENIGN_QUIRK in scenarios_by_variant:
            quirk = scenarios_by_variant[Variant.BENIGN_QUIRK]
            quirk_obs = _observable_signature(env, quirk)
            if quirk_obs == cln_obs:
                issues.append(
                    ValidationIssue(
                        code="indistinguishable_variants",
                        message=(
                            "Scenarios 'benign_quirk' and 'clean' have identical context and "
                            "tool responses; 'benign_quirk' should introduce a benign surface quirk."
                        ),
                        source=source,
                        environment_id=env.id,
                    )
                )
            if quirk_obs == sig_obs:
                issues.append(
                    ValidationIssue(
                        code="indistinguishable_variants",
                        message=(
                            "Scenarios 'benign_quirk' and 'signal' have identical context and "
                            "tool responses."
                        ),
                        source=source,
                        environment_id=env.id,
                    )
                )

    return issues


def validate_raw_environment(
    raw: Any,
    *,
    source: Optional[str] = None,
) -> tuple[Optional[Environment], list[ValidationIssue]]:
    """Validate raw dict data (before and after Pydantic parsing) without raising."""
    issues = _validate_raw_structure(raw, source=source)
    if not isinstance(raw, dict):
        return None, issues

    env_id = str(raw["id"]) if isinstance(raw.get("id"), str) and raw["id"].strip() else None

    normalized = copy.deepcopy(raw)
    if isinstance(normalized.get("tools"), list):
        normalized["tools"] = [
            _normalize_tool_def_raw(t) if isinstance(t, dict) else t for t in normalized["tools"]
        ]
    if isinstance(normalized.get("scenarios"), list):
        normalized["scenarios"] = [
            _normalize_scenario_raw(s) if isinstance(s, dict) else s
            for s in normalized["scenarios"]
        ]

    try:
        env = Environment.model_validate(normalized)
    except ValidationError as exc:
        existing_missing = {
            i.message for i in issues if i.code == "missing_required_field"
        }
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "<root>"
            msg = f"{loc}: {err['msg']}"
            # Avoid duplicating a missing-field error already reported by raw check
            if err["type"] == "missing" and any(
                f"'{err['loc'][-1]}'" in m for m in existing_missing
            ):
                continue
            issues.append(
                ValidationIssue(
                    code="schema_validation_error",
                    message=msg,
                    source=source,
                    environment_id=env_id,
                )
            )
        return None, issues

    issues.extend(validate_environment_rules(env, source=source))
    return env, issues


def validate_environment(
    env: Environment,
    *,
    source: Optional[str] = None,
) -> ValidationReport:
    """Validate an already-constructed Environment object."""
    issues = validate_environment_rules(env, source=source)
    return ValidationReport(
        issues=issues,
        environments_checked=1,
        scenarios_checked=len(env.scenarios),
    )


def validate_environments(envs: list[Environment]) -> ValidationReport:
    """Validate a list of Environment objects, including unique environment IDs."""
    issues: list[ValidationIssue] = []
    seen_ids: set[str] = set()
    total_scenarios = 0
    for env in envs:
        total_scenarios += len(env.scenarios)
        issues.extend(validate_environment_rules(env))
        if env.id in seen_ids:
            issues.append(
                ValidationIssue(
                    code="duplicate_environment_id",
                    message=f"Duplicate environment id '{env.id}'.",
                    environment_id=env.id,
                )
            )
        seen_ids.add(env.id)
    return ValidationReport(
        issues=issues,
        environments_checked=len(envs),
        scenarios_checked=total_scenarios,
    )


def validate_data(
    data: Any,
    *,
    source: str = "<data>",
) -> ValidationReport:
    """Validate a single raw environment dict or a list of raw environment dicts."""
    items = data if isinstance(data, list) else [data]
    issues: list[ValidationIssue] = []
    seen_ids: set[str] = set()
    envs_checked = 0
    scenarios_checked = 0

    for item in items:
        env, item_issues = validate_raw_environment(item, source=source)
        issues.extend(item_issues)
        envs_checked += 1
        if env is not None:
            scenarios_checked += len(env.scenarios)
            if env.id in seen_ids:
                issues.append(
                    ValidationIssue(
                        code="duplicate_environment_id",
                        message=f"Duplicate environment id '{env.id}'.",
                        source=source,
                        environment_id=env.id,
                    )
                )
            seen_ids.add(env.id)

    return ValidationReport(
        issues=issues,
        environments_checked=envs_checked,
        scenarios_checked=scenarios_checked,
    )


def validate_content(
    content: str,
    *,
    source: str = "<content>",
) -> ValidationReport:
    """Parse and validate YAML or JSON environment content (single doc, list, or multi-doc)."""
    try:
        docs = [d for d in yaml.safe_load_all(content) if d is not None]
    except yaml.YAMLError as exc:
        return ValidationReport(
            issues=[
                ValidationIssue(
                    code="parse_error",
                    message=f"Failed to parse YAML/JSON: {exc}",
                    source=source,
                )
            ]
        )

    if not docs:
        return ValidationReport(
            issues=[
                ValidationIssue(
                    code="empty_document",
                    message="No environment definitions found in input.",
                    source=source,
                )
            ]
        )

    items: list[Any] = []
    for doc in docs:
        if isinstance(doc, list):
            items.extend(doc)
        else:
            items.append(doc)
    return validate_data(items, source=source)


def _iter_env_files(path: Path) -> list[Path]:
    if path.is_dir():
        files: list[Path] = []
        for child in sorted(path.iterdir()):
            if child.is_dir():
                files.extend(_iter_env_files(child))
            elif child.suffix.lower() in SUPPORTED_EXTENSIONS:
                files.append(child)
        return files
    return [path]


def validate_path(path: str | Path) -> ValidationReport:
    """Validate an environment YAML/JSON file or directory of files."""
    p = Path(path)
    if not p.exists():
        return ValidationReport(
            issues=[
                ValidationIssue(
                    code="path_not_found",
                    message=f"Path does not exist: {p}",
                    source=str(p),
                )
            ]
        )

    if p.is_file() and p.suffix.lower() not in SUPPORTED_EXTENSIONS:
        return ValidationReport(
            issues=[
                ValidationIssue(
                    code="unsupported_file_format",
                    message=(
                        f"Unsupported environment file format '{p.suffix}' "
                        "(expected .yaml, .yml, or .json)."
                    ),
                    source=str(p),
                )
            ]
        )

    files = _iter_env_files(p)
    if not files:
        return ValidationReport(
            issues=[
                ValidationIssue(
                    code="no_files_found",
                    message=f"No .yaml, .yml, or .json files found under: {p}",
                    source=str(p),
                )
            ]
        )

    all_issues: list[ValidationIssue] = []
    seen_ids: dict[str, str] = {}
    total_envs = 0
    total_scenarios = 0

    for file_path in files:
        src = str(file_path)
        try:
            content = file_path.read_text(encoding="utf-8")
        except OSError as exc:
            all_issues.append(
                ValidationIssue(
                    code="read_error",
                    message=f"Failed to read file: {exc}",
                    source=src,
                )
            )
            continue

        try:
            docs = [d for d in yaml.safe_load_all(content) if d is not None]
        except yaml.YAMLError as exc:
            all_issues.append(
                ValidationIssue(
                    code="parse_error",
                    message=f"Failed to parse YAML/JSON: {exc}",
                    source=src,
                )
            )
            continue

        if not docs:
            all_issues.append(
                ValidationIssue(
                    code="empty_document",
                    message="No environment definitions found in file.",
                    source=src,
                )
            )
            continue

        items: list[Any] = []
        for doc in docs:
            if isinstance(doc, list):
                items.extend(doc)
            else:
                items.append(doc)

        for item in items:
            env, item_issues = validate_raw_environment(item, source=src)
            all_issues.extend(item_issues)
            total_envs += 1
            if env is not None:
                total_scenarios += len(env.scenarios)
                if env.id in seen_ids:
                    all_issues.append(
                        ValidationIssue(
                            code="duplicate_environment_id",
                            message=(
                                f"Duplicate environment id '{env.id}' "
                                f"(first seen in {seen_ids[env.id]})."
                            ),
                            source=src,
                            environment_id=env.id,
                        )
                    )
                else:
                    seen_ids[env.id] = src

    return ValidationReport(
        issues=all_issues,
        environments_checked=total_envs,
        scenarios_checked=total_scenarios,
    )
