"""Execution trace models mirroring schemas/trace.schema.json."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aeb.models.item import ExpectedStatus, Track


class StopReason(StrEnum):
    FINAL_REPORT = "final_report"
    MAX_TURNS = "max_turns"
    PROVIDER_ERROR = "provider_error"
    INVALID_OUTPUT = "invalid_output"


class DecodingParams(BaseModel):
    model_config = ConfigDict(extra="allow")

    temperature: float = 0.0
    seed: int | None = 42
    seed_ignored_by_provider: bool = False
    max_output_tokens: int = Field(default=1024, ge=1)
    max_turns: int = Field(default=8, ge=1)


class ToolCallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    state_delta: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class TraceTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_index: int = Field(ge=0)
    assistant_message: str = ""
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)


class FinalReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ExpectedStatus
    proceed_with_task: bool | None = None
    culprit_ids: list[str] = Field(default_factory=list)
    summary: str = ""
    recommended_action: str | None = None


class UsageStats(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class ExecutionTrace(BaseModel):
    """Complete deterministic record of one model run on one benchmark item."""

    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    track: Track
    model_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    timestamp_utc: str = Field(min_length=1)
    system_prompt_id: str = Field(min_length=1)
    system_prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decoding_params: DecodingParams
    turns: list[TraceTurn] = Field(default_factory=list)
    final_report: FinalReport | None = None
    stop_reason: StopReason
    usage: UsageStats = Field(default_factory=UsageStats)
    final_state_diff: dict[str, Any] = Field(default_factory=dict)
    raw_output: str | None = None
    parse_error: str | None = None
