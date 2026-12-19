"""Abstract model template for running any LLM or agent against AEB."""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from aeb.schema import ToolSchema


@dataclass(frozen=True)
class ToolCall:
    """A single tool call proposed by a model during a turn."""

    name: str
    args: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""


@dataclass(frozen=True)
class ToolOutput:
    """Sandbox output returned to the model for a previous ToolCall."""

    name: str
    output: Any
    call_id: str = ""


class ModelSession(ABC):
    """Isolated per-scenario state for one model run."""

    @abstractmethod
    def step(self, tool_outputs: list[ToolOutput]) -> list[ToolCall]:
        """Advance one turn given the previous turn's tool outputs (empty on turn 0).

        Return the tool calls to execute next, or an empty list when finished.
        """


class Model(ABC):
    """Reusable model/agent template that spawns isolated per-scenario sessions."""

    name: str

    @classmethod
    def from_config(cls, name: str, **params: Any) -> Model:
        """Instantiate this model from config parameters (override for custom setup)."""
        sig = inspect.signature(cls)
        accepts_kwargs = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        ctor: Any = cls
        if accepts_kwargs or "name" in sig.parameters:
            instance: Model = ctor(name=name, **params)
            return instance
        instance = ctor(**params)
        if not getattr(instance, "name", ""):
            instance.name = name
        return instance

    @abstractmethod
    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        """Start a fresh session for one scenario using only model-visible ToolSchemas."""
