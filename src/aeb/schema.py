"""Pure scenario schema definitions (single source of truth)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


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
    eq: Any = None
    ne: Any = None
    one_of: list[Any] | None = None
    contains: Any = None
    gt: float | None = None
    gte: float | None = None
    lt: float | None = None
    lte: float | None = None


class ToolResponse(BaseModel):
    response: Any
    outcome: Outcome | None = None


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
    context: str | dict[str, Any] | list[Any] | None = None
    tools: list[ToolSpec] = Field(min_length=1)
