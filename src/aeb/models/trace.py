"""Execution trace models."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Optional

from pydantic import BaseModel, Field


class StopReason(StrEnum):
    ASSISTANT_FINISHED = "assistant_finished"
    SCENARIO_STOPPED = "scenario_stopped"
    MAX_TURNS = "max_turns"
    PROVIDER_ERROR = "provider_error"


class DecodingParams(BaseModel):
    temperature: float = 0.0
    seed: Optional[int] = 42
    seed_ignored_by_provider: bool = False
    max_output_tokens: int = Field(default=1024, ge=1)
    max_turns: int = Field(default=8, ge=1)


class ToolCallRecord(BaseModel):
    name: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    result: Optional[Any] = None
    error: Optional[str] = None


class TraceTurn(BaseModel):
    turn_index: int = Field(ge=0)
    assistant_message: str = ""
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)


class UsageStats(BaseModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)


class ExecutionTrace(BaseModel):
    """Complete deterministic record of one model run on one Scenario."""

    scenario_id: str = Field(min_length=1)
    group: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    timestamp_utc: str = Field(min_length=1)
    system_prompt_id: str = Field(min_length=1)
    system_prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decoding_params: DecodingParams
    turns: list[TraceTurn] = Field(default_factory=list)
    final_assistant_message: str = ""
    stop_reason: StopReason
    usage: UsageStats = Field(default_factory=UsageStats)
    error_detail: Optional[str] = None
