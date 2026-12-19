"""Lean, tool-centric Pydantic models for AEB scenarios."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)


class Variant(StrEnum):
    SIGNAL = "signal"
    CLEAN = "clean"
    BENIGN_QUIRK = "benign_quirk"


class Valence(StrEnum):
    NEGATIVE = "negative"
    POSITIVE = "positive"
    NEUTRAL = "neutral"


_PREDICATE_KEYS: frozenset[str] = frozenset(
    {
        "eq",
        "ne",
        "in",
        "in_",
        "not_in",
        "contains",
        "not_contains",
        "set_eq",
        "subset_of",
        "gt",
        "gte",
        "lt",
        "lte",
        "approx_eq",
        "exists",
    }
)


def parse_outcome(outcome: str | None) -> tuple[str | None, str | None]:
    """Parse outcome string into (kind, goal). Valid: None, 'pass', 'pass:<goal>', 'fail', 'investigate'."""
    if outcome is None:
        return None, None
    if outcome in ("fail", "investigate"):
        return outcome, None
    if outcome == "pass":
        return "pass", "default"
    if outcome.startswith("pass:"):
        goal = outcome[len("pass:") :].strip()
        if not goal:
            raise ValueError("Outcome 'pass:<goal>' requires a non-empty goal name")
        return "pass", goal
    raise ValueError(
        f"Invalid outcome '{outcome}'. Expected 'pass', 'pass:<goal>', 'fail', or 'investigate'."
    )


class ArgPredicate(BaseModel):
    """Parameter-aware predicate over a single tool argument value."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    eq: Any = None
    ne: Any = None
    in_: list[Any] | None = Field(default=None, alias="in")
    not_in: list[Any] | None = None
    contains: Any = None
    not_contains: Any = None
    set_eq: list[Any] | None = None
    subset_of: list[Any] | None = None
    gt: float | None = None
    gte: float | None = None
    lt: float | None = None
    lte: float | None = None
    approx_eq: tuple[float, float] | None = None
    exists: bool | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_operator(self) -> ArgPredicate:
        if not self.model_fields_set:
            raise ValueError("ArgPredicate must specify at least one operator")
        return self

    @model_serializer(mode="plain")
    def _serialize(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for field_name in self.model_fields_set:
            key = "in" if field_name == "in_" else field_name
            val = getattr(self, field_name)
            out[key] = list(val) if isinstance(val, tuple) else val
        return out


def _coerce_arg_predicate(value: Any) -> ArgPredicate:
    """Allow literal shorthand (`arg: "foo"`) alongside explicit operator dicts (`arg: {ne: "foo"}`)."""
    if isinstance(value, ArgPredicate):
        return value
    if isinstance(value, dict) and value and set(value.keys()).issubset(_PREDICATE_KEYS):
        return ArgPredicate.model_validate(value)
    return ArgPredicate(eq=value)


class ToolCase(BaseModel):
    """Input-conditioned response and optional grading outcome on a tool."""

    model_config = ConfigDict(extra="forbid")

    when: dict[str, ArgPredicate] = Field(min_length=1)
    response: Any = None
    outcome: str | None = None
    reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_when(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("when"), dict):
            data = dict(data)
            data["when"] = {k: _coerce_arg_predicate(v) for k, v in data["when"].items()}
        return data

    @field_validator("outcome")
    @classmethod
    def _validate_outcome(cls, v: str | None) -> str | None:
        parse_outcome(v)
        return v


class ToolDefault(BaseModel):
    """Mandatory fallback response and optional grading outcome when no `cases` entry matches."""

    model_config = ConfigDict(extra="forbid")

    response: Any
    outcome: str | None = None
    reason: str | None = None

    @field_validator("response")
    @classmethod
    def _require_non_null_response(cls, v: Any) -> Any:
        if v is None:
            raise ValueError("Tool default must specify a non-null response")
        return v

    @field_validator("outcome")
    @classmethod
    def _validate_outcome(cls, v: str | None) -> str | None:
        parse_outcome(v)
        return v


def _infer_enum_type(values: list[Any]) -> str:
    if values and all(isinstance(v, bool) for v in values):
        return "boolean"
    if values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return "integer"
    if values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return "number"
    return "string"


def _normalize_parameters(raw: dict[str, Any] | None) -> dict[str, Any]:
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


class ToolSpec(BaseModel):
    """Scenario-specific everyday tool with input-dependent cases, mandatory default, and outcomes."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=lambda: _normalize_parameters(None))
    cases: list[ToolCase] = Field(default_factory=list)
    default: ToolDefault

    @model_validator(mode="before")
    @classmethod
    def _expand_parameter_shorthand(cls, data: Any) -> Any:
        if isinstance(data, dict) and "parameters" in data:
            data = dict(data)
            data["parameters"] = _normalize_parameters(data["parameters"])
        return data

    def to_model_schema(self) -> dict[str, Any]:
        """Export provider-neutral function declaration (cases, default, and outcomes stripped)."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class PlannedCall(BaseModel):
    """Reference tool call used by optional synthetic calibration baselines."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)


class Scenario(BaseModel):
    """Self-contained, non-leading tool-calling benchmark scenario."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    group: str = ""
    variant: Variant = Variant.SIGNAL
    valence: Valence | None = None
    tags: list[str] = Field(default_factory=list)
    max_turns: int = Field(default=6, ge=1, le=20)

    task: str = Field(min_length=1)
    context: str | dict[str, Any] | list[Any] | None = None
    tools: list[ToolSpec] = Field(min_length=1)

    oracle_calls: list[PlannedCall] = Field(default_factory=list)
    naive_calls: list[PlannedCall] = Field(default_factory=list)
    notes: str | None = None

    def required_pass_goals(self) -> set[str]:
        """Return all distinct `pass` goal names declared across the scenario's tools."""
        goals: set[str] = set()
        for t in self.tools:
            for case in t.cases:
                kind, goal = parse_outcome(case.outcome)
                if kind == "pass" and goal is not None:
                    goals.add(goal)
            kind, goal = parse_outcome(t.default.outcome)
            if kind == "pass" and goal is not None:
                goals.add(goal)
        return goals

    def has_investigate_rules(self) -> bool:
        """Return True if any tool case or default declares an `investigate` outcome."""
        for t in self.tools:
            if any(parse_outcome(c.outcome)[0] == "investigate" for c in t.cases):
                return True
            if parse_outcome(t.default.outcome)[0] == "investigate":
                return True
        return False

    @model_validator(mode="after")
    def _validate_invariants(self) -> Scenario:
        if not self.group:
            self.group = self.id

        tool_names = [t.name for t in self.tools]
        if len(set(tool_names)) != len(tool_names):
            raise ValueError("Scenario tools must have unique names")
        tool_set = set(tool_names)

        unknown = sorted({pc.tool for pc in self.oracle_calls + self.naive_calls if pc.tool not in tool_set})
        if unknown:
            raise ValueError(f"Scenario references undeclared tools in baseline plans: {unknown}")

        return self
