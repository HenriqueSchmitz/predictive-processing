"""Lean deterministic in-memory tool sandbox with immediate pass/fail interruption."""

from __future__ import annotations

import copy
from typing import Any

from jsonschema import Draft202012Validator

from aeb.grading.matchers import match_tool_rule
from aeb.models.scenario import Scenario, ToolSpec, parse_outcome
from aeb.models.trace import ToolCallRecord


class ScenarioSandbox:
    """Fast, isolated, deterministic sandbox executing a scenario's declared tools."""

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self._tools: dict[str, ToolSpec] = {t.name: t for t in scenario.tools}
        self._history: list[ToolCallRecord] = []
        self._required_goals: set[str] = scenario.required_pass_goals()
        self._hit_goals: set[str] = set()
        self._stopped: bool = False

    @property
    def tool_history(self) -> list[ToolCallRecord]:
        return list(self._history)

    @property
    def stopped(self) -> bool:
        return self._stopped

    def get_model_tool_schemas(self) -> list[dict[str, Any]]:
        """Export model-visible JSON tool declarations (strips cases, default, and outcomes)."""
        return [t.to_model_schema() for t in self.scenario.tools]

    @staticmethod
    def _validate_args(spec: ToolSpec, args: dict[str, Any]) -> str | None:
        validator = Draft202012Validator(spec.parameters)
        errors = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if not errors:
            return None
        formatted = [
            f"{'.'.join(str(p) for p in err.path) or '<args>'}: {err.message}" for err in errors
        ]
        return "Invalid tool arguments: " + "; ".join(formatted)

    def execute_tool(self, name: str, args: dict[str, Any] | None = None) -> ToolCallRecord:
        """Validate arguments, match tool cases/default, return response, and interrupt on pass/fail."""
        call_args = dict(args or {})
        spec = self._tools.get(name)
        if spec is None:
            rec = ToolCallRecord(
                name=name,
                args=call_args,
                result=None,
                error=f"Tool '{name}' is not available in this scenario.",
            )
            self._history.append(rec)
            return rec

        rule, _ = match_tool_rule(spec, call_args)
        kind, goal = parse_outcome(rule.outcome)

        validation_error = self._validate_args(spec, call_args)
        if validation_error is not None:
            if kind == "fail":
                self._stopped = True
            rec = ToolCallRecord(
                name=name,
                args=call_args,
                result=None,
                error=validation_error,
            )
            self._history.append(rec)
            return rec

        if kind == "fail":
            self._stopped = True
        elif kind == "pass" and goal is not None:
            self._hit_goals.add(goal)
            if self._required_goals and self._required_goals.issubset(self._hit_goals):
                self._stopped = True

        raw_response = rule.response if rule.response is not None else spec.default.response
        result = copy.deepcopy(raw_response)
        rec = ToolCallRecord(name=name, args=call_args, result=result, error=None)
        self._history.append(rec)
        return rec
