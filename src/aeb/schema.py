"""Pure environment and scenario schema definitions (single source of truth)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field

ContextData = Union[str, dict[str, Any], list[Any]]


class Variant(StrEnum):
    SIGNAL = "signal"
    CLEAN = "clean"
    BENIGN_QUIRK = "benign_quirk"


class Outcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    REQUIRED = "required"
    FINISH = "finish"


class ArgPredicate(BaseModel):
    eq: Optional[Any] = None
    ne: Optional[Any] = None
    one_of: Optional[list[Any]] = None
    contains: Optional[Any] = None
    gt: Optional[float] = None
    gte: Optional[float] = None
    lt: Optional[float] = None
    lte: Optional[float] = None


class ToolCaseBase(BaseModel):
    when: dict[str, ArgPredicate] = Field(min_length=1)
    response: Any


class ToolSchema(BaseModel):
    """Model-visible tool declaration only (never contains responses or outcomes)."""

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)


class ToolDefinition(ToolSchema):
    """Environment tool definition (adds neutral harness-only mock responses)."""

    cases: list[ToolCaseBase] = Field(default_factory=list)
    default_response: Any


class ToolResponseOverride(BaseModel):
    response: Optional[Any] = None
    outcome: Optional[Outcome] = None


class ToolCaseOverride(ToolResponseOverride):
    when: dict[str, ArgPredicate] = Field(min_length=1)


class ToolOverride(BaseModel):
    """Per-scenario overrides for a single tool (cannot change schema/description)."""

    cases: Optional[list[ToolCaseOverride]] = None
    default: Optional[ToolResponseOverride] = None


class Scenario(BaseModel):
    """One variant inside an Environment, defining its context and tool overrides."""

    variant: Variant
    context: Optional[ContextData] = None
    tools: dict[str, ToolOverride] = Field(default_factory=dict)


class Environment(BaseModel):
    """Shared task and neutral tool definitions with up to one scenario per variant."""

    id: str = Field(min_length=1)
    difficulty: Literal[1, 2, 3, 4] = 1
    max_turns: int = Field(default=6, ge=1, le=20)

    task: str = Field(min_length=1)
    tools: list[ToolDefinition] = Field(min_length=1)
    scenarios: list[Scenario] = Field(min_length=1)
