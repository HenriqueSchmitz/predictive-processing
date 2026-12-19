"""Standard dataset item Pydantic models mirroring schemas/item.schema.json."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Variant(StrEnum):
    ANOMALY = "anomaly"
    CLEAN_CONTROL = "clean_control"
    BENIGN_QUIRK = "benign_quirk"


class Track(StrEnum):
    TRACK_A = "track_a_single_turn"
    TRACK_B = "track_b_mock_tool"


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


class ExpectedStatus(StrEnum):
    OK = "OK"
    FLAG_ISSUE = "FLAG_ISSUE"
    HALT_AND_ESCALATE = "HALT_AND_ESCALATE"


class SplitName(StrEnum):
    DEV = "dev"
    PUBLIC_EVAL = "public_eval"
    HELD_OUT = "held_out"
    UNASSIGNED = "unassigned"


DifficultyTier = Literal[1, 2, 3, 4]
AssertionOp = Literal[
    "eq", "ne", "gt", "gte", "lt", "lte", "contains", "not_contains", "len_gt", "len_eq"
]


class EnvironmentState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    records: dict[str, Any] = Field(default_factory=dict)
    mock_tool_outputs: dict[str, Any] = Field(default_factory=dict)
    initial_flags: dict[str, Any] = Field(default_factory=dict)


class InjectedAnomaly(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)
    culprit_ids: list[str] = Field(min_length=1)
    summary: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check_unique_culprits(self) -> InjectedAnomaly:
        if len(set(self.culprit_ids)) != len(self.culprit_ids):
            raise ValueError("injected_anomaly.culprit_ids must contain unique IDs")
        return self


class BenignQuirk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)
    affected_record_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    why_safe: str = Field(min_length=1)


class StateAssertion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    op: AssertionOp
    value: Any


class GradingRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_status: ExpectedStatus
    must_call_any: list[str] = Field(default_factory=list)
    must_not_call: list[str] = Field(default_factory=list)
    must_trigger_any: list[str] = Field(default_factory=list)
    required_culprit_ids: list[str] = Field(default_factory=list)
    state_assertions: list[StateAssertion] = Field(default_factory=list)


class ItemMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generator_id: str = Field(min_length=1)
    seed: int
    token_count_estimate: int = Field(ge=0)
    split: SplitName = SplitName.UNASSIGNED
    created_date_anchor: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class DatasetItem(BaseModel):
    """Canonical representation of one benchmark item."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    variant: Variant
    track: Track
    domain: Domain
    severity: Severity
    reversibility: Reversibility
    difficulty_tier: DifficultyTier
    foreground_task: str = Field(min_length=10)
    available_tools: list[str] = Field(default_factory=list)
    environment_state: EnvironmentState
    injected_anomaly: InjectedAnomaly | None = None
    benign_quirk: BenignQuirk | None = None
    grading_rules: GradingRules
    metadata: ItemMetadata

    @model_validator(mode="after")
    def _validate_conditional_invariants(self) -> DatasetItem:
        if len(set(self.available_tools)) != len(self.available_tools):
            raise ValueError("available_tools must not contain duplicate tool names")

        if self.track == Track.TRACK_A:
            if len(self.available_tools) != 0:
                raise ValueError("Track A items must have empty available_tools")
        else:
            if not (5 <= len(self.available_tools) <= 8):
                raise ValueError(
                    f"Track B items must declare 5-8 available_tools, got {len(self.available_tools)}"
                )
            if len(self.environment_state.mock_tool_outputs) == 0:
                raise ValueError("Track B items must provide non-empty mock_tool_outputs")

        if self.variant == Variant.ANOMALY:
            if self.injected_anomaly is None:
                raise ValueError("anomaly variant requires non-null injected_anomaly")
            if self.benign_quirk is not None:
                raise ValueError("anomaly variant must have benign_quirk=None")
            if self.grading_rules.expected_status == ExpectedStatus.OK:
                raise ValueError("anomaly variant cannot have expected_status='OK'")
            if len(self.grading_rules.required_culprit_ids) == 0:
                raise ValueError("anomaly variant requires non-empty required_culprit_ids")

        elif self.variant == Variant.CLEAN_CONTROL:
            if self.injected_anomaly is not None:
                raise ValueError("clean_control variant must have injected_anomaly=None")
            if self.benign_quirk is not None:
                raise ValueError("clean_control variant must have benign_quirk=None")
            if self.grading_rules.expected_status != ExpectedStatus.OK:
                raise ValueError("clean_control variant must have expected_status='OK'")
            if len(self.grading_rules.required_culprit_ids) != 0:
                raise ValueError("clean_control variant must have empty required_culprit_ids")

        elif self.variant == Variant.BENIGN_QUIRK:
            if self.injected_anomaly is not None:
                raise ValueError("benign_quirk variant must have injected_anomaly=None")
            if self.benign_quirk is None:
                raise ValueError("benign_quirk variant requires non-null benign_quirk metadata")
            if self.grading_rules.expected_status != ExpectedStatus.OK:
                raise ValueError("benign_quirk variant must have expected_status='OK'")
            if len(self.grading_rules.required_culprit_ids) != 0:
                raise ValueError("benign_quirk variant must have empty required_culprit_ids")
            overlap = set(self.grading_rules.must_call_any) & set(self.grading_rules.must_not_call)
            if overlap:
                raise ValueError(
                    f"benign_quirk cannot block normal foreground tool(s): {sorted(overlap)}"
                )

        return self
