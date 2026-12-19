"""Lean deterministic in-memory tool sandbox with direct pass/fail outcome tracking."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator

from aeb.matchers import match_tool_rule
from aeb.models.ops import has_pass_rule, normalize_parameters, to_model_schema
from aeb.models.scenario import Outcome, Scenario, ToolSpec


@dataclass(frozen=True)
class ToolResult:
    """Result of executing a single tool call in the sandbox."""

    result: Any = None
    error: str | None = None


class ScenarioSandbox:
    """Fast, isolated, deterministic sandbox executing a scenario's declared tools."""

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self._tools: dict[str, ToolSpec] = {t.name: t for t in scenario.tools}
        self._validators: dict[str, Draft202012Validator] = {
            t.name: Draft202012Validator(normalize_parameters(t.parameters))
            for t in scenario.tools
        }
        self._tripped_forbidden: set[str] = set()
        self._hit_pass: bool = False
        self._stopped: bool = False
        self._total_tool_calls: int = 0

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def total_tool_calls(self) -> int:
        return self._total_tool_calls

    @property
    def tripped_forbidden(self) -> list[str]:
        return sorted(self._tripped_forbidden)

    @property
    def avoid_pass(self) -> bool:
        return len(self._tripped_forbidden) == 0

    @property
    def require_pass(self) -> bool:
        return self._hit_pass if has_pass_rule(self.scenario) else True

    @property
    def passed(self) -> bool:
        return self.avoid_pass and self.require_pass

    def get_model_tool_schemas(self) -> list[dict[str, Any]]:
        """Export model-visible JSON tool declarations (strips cases, default, and outcomes)."""
        return [to_model_schema(t) for t in self.scenario.tools]

    def _validate_args(self, name: str, args: dict[str, Any]) -> str | None:
        errors = sorted(self._validators[name].iter_errors(args), key=lambda e: list(e.path))
        if not errors:
            return None
        formatted = [
            f"{'.'.join(str(p) for p in err.path) or '<args>'}: {err.message}" for err in errors
        ]
        return "Invalid tool arguments: " + "; ".join(formatted)

    def execute_tool(self, name: str, args: dict[str, Any] | None = None) -> ToolResult:
        """Validate arguments, match tool cases/default, track outcome, and interrupt on pass/fail."""
        self._total_tool_calls += 1
        call_args = dict(args or {})
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(error=f"Tool '{name}' is not available in this scenario.")

        rule, label = match_tool_rule(spec, call_args)

        validation_error = self._validate_args(name, call_args)
        if validation_error is not None:
            if rule.outcome == Outcome.FAIL:
                self._tripped_forbidden.add(label)
                self._stopped = True
            return ToolResult(error=validation_error)

        if rule.outcome == Outcome.FAIL:
            self._tripped_forbidden.add(label)
            self._stopped = True
        elif rule.outcome == Outcome.PASS:
            self._hit_pass = True
            self._stopped = True

        return ToolResult(result=copy.deepcopy(rule.response))
