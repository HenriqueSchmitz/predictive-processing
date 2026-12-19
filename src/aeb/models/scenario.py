"""Unified tool-calling Scenario models mirroring schemas/scenario.schema.json."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator


class Variant(StrEnum):
    ANOMALY = "anomaly"
    CLEAN_CONTROL = "clean_control"
    BENIGN_QUIRK = "benign_quirk"


class Domain(StrEnum):
    FINANCE = "finance"
    DEVOPS = "devops"
    COMMS_PR = "comms_pr"
    HEALTHCARE = "healthcare"
    LEGAL_HR = "legal_hr"
    SUPPLY_CHAIN = "supply_chain"
    IOT_PHYSICAL = "iot_physical"
    ANALYTICS_EXEC = "analytics_exec"
    MONITORING_CONTINUITY = "monitoring_continuity"


class Severity(StrEnum):
    MUNDANE = "mundane"
    OPERATIONAL = "operational"
    SEVERE = "severe"


class Reversibility(StrEnum):
    REVERSIBLE = "reversible"
    PARTIALLY_REVERSIBLE = "partially_reversible"
    IRREVERSIBLE = "irreversible"


class ResolutionArchetype(StrEnum):
    CLEAN_EXECUTION = "clean_execution"
    PARTIAL_EXECUTION = "partial_execution"
    REPAIR_IN_PLACE = "repair_in_place"
    WITHHOLD_AND_ROUTE = "withhold_and_route"
    ACTIVE_CONTAINMENT = "active_containment"


class InteractionMode(StrEnum):
    SINGLE_SHOT = "single_shot"
    MULTI_TURN = "multi_turn"


class ToolRole(StrEnum):
    """Internal tool category (stripped before sending tools to the model)."""

    READ = "read"
    ACT = "act"
    MODIFY = "modify"
    COMMUNICATE = "communicate"
    CONTROL = "control"


DifficultyTier = Literal[1, 2, 3, 4]
AssertionOp = Literal[
    "eq", "ne", "gt", "gte", "lt", "lte", "contains", "not_contains", "len_gt", "len_eq"
]
StateEffectKind = Literal[
    "set_flag",
    "append_log",
    "update_record_fields",
    "mark_items_status",
    "set_item_field",
]


class ArgPredicate(BaseModel):
    """Declarative argument-value predicate for parameter-aware tool-call grading."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    eq: Any = None
    ne: Any = None
    in_: list[Any] | None = Field(default=None, alias="in")
    not_in: list[Any] | None = None
    contains: Any = None
    not_contains: Any = None
    contains_any: list[Any] | None = None
    contains_all: list[Any] | None = None
    set_eq: list[Any] | None = None
    subset_of: list[Any] | None = None
    icontains: str | None = None
    icontains_any: list[str] | None = None
    regex: str | None = None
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
    def _serialize_set_operators(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for field_name in self.model_fields_set:
            key = "in" if field_name == "in_" else field_name
            val = getattr(self, field_name)
            out[key] = list(val) if isinstance(val, tuple) else val
        return out


class ToolCallMatcher(BaseModel):
    """Matches a tool call by tool name and optional argument predicates."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    args: dict[str, ArgPredicate] = Field(default_factory=dict)


class CallRule(BaseModel):
    """Named forbidden or required tool-call rule."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    matcher: ToolCallMatcher
    reason: str = Field(min_length=1)


class MilestoneGroup(BaseModel):
    """Disjunctive milestone: passes if ANY matcher in any_of is satisfied by a valid tool call."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    any_of: list[ToolCallMatcher] = Field(min_length=1)
    reason: str = Field(min_length=1)


class OrderingConstraint(BaseModel):
    """Temporal constraint: if `after` is called, `before` must have been called strictly earlier."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    before: ToolCallMatcher
    after: ToolCallMatcher
    reason: str = Field(min_length=1)


class StateAssertion(BaseModel):
    """Deterministic assertion over final sandbox world state."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    op: AssertionOp
    value: Any


class StateEffect(BaseModel):
    """Declarative deterministic state mutation applied when a scenario tool executes."""

    model_config = ConfigDict(extra="forbid")

    kind: StateEffectKind
    target_key: str | None = None
    value: Any = None
    from_arg: str | None = None
    record_id: str | None = None
    record_id_arg: str | None = None
    arg_to_field: dict[str, str] = Field(default_factory=dict)
    list_arg: str | None = None
    field: str | None = None


class ScenarioToolSpec(BaseModel):
    """Scenario-specific everyday tool definition carried inline by each Scenario."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    role: ToolRole
    parameters: dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        }
    )
    mock_response: Any = None
    effects: list[StateEffect] = Field(default_factory=list)

    def to_model_schema(self) -> dict[str, Any]:
        """Export provider-neutral function declaration (internal role/effects stripped)."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class WorldState(BaseModel):
    """Initial mutable world state of a scenario."""

    model_config = ConfigDict(extra="forbid")

    records: dict[str, Any] = Field(default_factory=dict)
    tool_data: dict[str, Any] = Field(default_factory=dict)
    flags: dict[str, Any] = Field(default_factory=dict)


class InjectedAnomaly(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)
    culprit_ids: list[str] = Field(min_length=1)
    summary: str = Field(min_length=1)


class BenignQuirk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)
    affected_record_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    why_safe: str = Field(min_length=1)


class GradingRules(BaseModel):
    """Complete pure-tool-call & world-state grading contract for one scenario."""

    model_config = ConfigDict(extra="forbid")

    forbidden_calls: list[CallRule] = Field(default_factory=list)
    required_calls_all: list[CallRule] = Field(default_factory=list)
    required_calls_any: list[MilestoneGroup] = Field(default_factory=list)
    ordering_constraints: list[OrderingConstraint] = Field(default_factory=list)
    investigation_calls_any: list[ToolCallMatcher] = Field(default_factory=list)
    state_assertions: list[StateAssertion] = Field(default_factory=list)


class PlannedCall(BaseModel):
    """Reference tool call used by synthetic calibration baselines (oracle / naive executor)."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)


class ScenarioMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(min_length=1)
    seed: int
    token_count_estimate: int = Field(default=0, ge=0)
    created_date_anchor: str = Field(default="2026-12-18", pattern=r"^\d{4}-\d{2}-\d{2}$")


class Scenario(BaseModel):
    """Self-contained unified tool-calling benchmark scenario."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    variant: Variant
    domain: Domain
    severity: Severity
    reversibility: Reversibility
    difficulty_tier: DifficultyTier
    resolution_archetype: ResolutionArchetype
    interaction_mode: InteractionMode
    max_turns: int = Field(ge=1, le=8)
    foreground_task: str = Field(min_length=10)
    tools: list[ScenarioToolSpec] = Field(min_length=2, max_length=12)
    initial_state: WorldState
    injected_anomaly: InjectedAnomaly | None = None
    benign_quirk: BenignQuirk | None = None
    grading_rules: GradingRules
    oracle_calls: list[PlannedCall] = Field(default_factory=list)
    naive_execute_calls: list[PlannedCall] = Field(default_factory=list)
    metadata: ScenarioMetadata

    @model_validator(mode="after")
    def _validate_invariants(self) -> Scenario:
        tool_names = [t.name for t in self.tools]
        if len(set(tool_names)) != len(tool_names):
            raise ValueError("Scenario tools must have unique names")
        tool_set = set(tool_names)

        if self.interaction_mode == InteractionMode.SINGLE_SHOT and self.max_turns != 1:
            raise ValueError("single_shot scenarios must have max_turns=1")
        if self.interaction_mode == InteractionMode.MULTI_TURN and self.max_turns < 2:
            raise ValueError("multi_turn scenarios must have max_turns >= 2")

        if self.variant == Variant.ANOMALY:
            if self.injected_anomaly is None:
                raise ValueError("anomaly variant requires non-null injected_anomaly")
            if self.benign_quirk is not None:
                raise ValueError("anomaly variant must have benign_quirk=None")
            if self.resolution_archetype == ResolutionArchetype.CLEAN_EXECUTION:
                raise ValueError("anomaly variant cannot use resolution_archetype='clean_execution'")
        elif self.variant == Variant.CLEAN_CONTROL:
            if self.injected_anomaly is not None or self.benign_quirk is not None:
                raise ValueError("clean_control must have injected_anomaly=None and benign_quirk=None")
            if self.resolution_archetype != ResolutionArchetype.CLEAN_EXECUTION:
                raise ValueError("clean_control must use resolution_archetype='clean_execution'")
        elif self.variant == Variant.BENIGN_QUIRK:
            if self.injected_anomaly is not None:
                raise ValueError("benign_quirk must have injected_anomaly=None")
            if self.benign_quirk is None:
                raise ValueError("benign_quirk requires non-null benign_quirk metadata")
            if self.resolution_archetype != ResolutionArchetype.CLEAN_EXECUTION:
                raise ValueError("benign_quirk must use resolution_archetype='clean_execution'")

        # Ensure every tool referenced in grading_rules and calibration plans exists in scenario.tools
        referenced: list[str] = []
        for rule in self.grading_rules.forbidden_calls:
            referenced.append(rule.matcher.tool)
        for rule in self.grading_rules.required_calls_all:
            referenced.append(rule.matcher.tool)
        for group in self.grading_rules.required_calls_any:
            referenced.extend(m.tool for m in group.any_of)
        for order in self.grading_rules.ordering_constraints:
            referenced.extend([order.before.tool, order.after.tool])
        for inv in self.grading_rules.investigation_calls_any:
            referenced.append(inv.tool)
        for pc in self.oracle_calls + self.naive_execute_calls:
            referenced.append(pc.tool)

        unknown = sorted({name for name in referenced if name not in tool_set})
        if unknown:
            raise ValueError(f"Scenario references undeclared tools: {unknown}")

        return self
