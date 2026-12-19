"""Pure scenario schema definitions (single source of truth)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class Variant(StrEnum):
    SIGNAL = "signal"
    CLEAN = "clean"
    BENIGN_QUIRK = "benign_quirk"


class Outcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"


class ArgPredicate(BaseModel):
    eq: Optional[Any] = None
    ne: Optional[Any] = None
    one_of: Optional[list[Any]] = None
    contains: Optional[Any] = None
    gt: Optional[float] = None
    gte: Optional[float] = None
    lt: Optional[float] = None
    lte: Optional[float] = None


class ToolResponse(BaseModel):
    response: Any
    outcome: Optional[Outcome] = None


class ToolCase(ToolResponse):
    when: dict[str, ArgPredicate] = Field(min_length=1)


class ToolSpec(BaseModel):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    cases: list[ToolCase] = Field(default_factory=list)
    default: ToolResponse


class Scenario(BaseModel):
    id: str = Field(min_length=1)
    difficulty: Literal[1, 2, 3, 4] = 1
    group: str = ""
    variant: Variant = Variant.SIGNAL
    max_turns: int = Field(default=6, ge=1, le=20)

    task: str = Field(min_length=1)
    context: Optional[str | dict[str, Any] | list[Any]] = None
    tools: list[ToolSpec] = Field(min_length=1)
