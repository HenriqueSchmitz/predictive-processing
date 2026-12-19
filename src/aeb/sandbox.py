"""Deterministic predicate matching and in-memory tool sandbox."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator

from aeb.loader import normalize_parameters, to_model_schema
from aeb.schema import ArgPredicate, Outcome, Scenario, ToolResponse, ToolSpec


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _list_contains(container: list[Any], item: Any) -> bool:
    return any(elem == item for elem in container)


def evaluate_arg_predicate(args: dict[str, Any], key: str, pred: ArgPredicate) -> bool:
    """Evaluate every active operator on ArgPredicate against args[key]."""
    if key not in args:
        return False

    active = pred.model_fields_set
    val = args[key]

    if "eq" in active and val != pred.eq:
        return False
    if "ne" in active and val == pred.ne:
        return False
    if "one_of" in active and (pred.one_of is None or not _list_contains(pred.one_of, val)):
        return False

    if "contains" in active:
        if isinstance(val, list):
            if not _list_contains(val, pred.contains):
                return False
        elif isinstance(val, str):
            if str(pred.contains) not in val:
                return False
        else:
            return False

    if "gt" in active and (not _is_number(val) or pred.gt is None or not (float(val) > pred.gt)):
        return False
    if "gte" in active and (not _is_number(val) or pred.gte is None or not (float(val) >= pred.gte)):
        return False
    if "lt" in active and (not _is_number(val) or pred.lt is None or not (float(val) < pred.lt)):
        return False
    return not (
        "lte" in active and (not _is_number(val) or pred.lte is None or not (float(val) <= pred.lte))
    )


def match_tool_rule(spec: ToolSpec, args: dict[str, Any]) -> tuple[ToolResponse, str]:
    """Return the first matching ToolCase on `spec` (or `spec.default`) and a readable rule label."""
    for idx, case in enumerate(spec.cases):
        if all(evaluate_arg_predicate(args, k, pred) for k, pred in case.when.items()):
            return case, f"{spec.name}#case_{idx}"
    return spec.default, f"{spec.name}#default"


@dataclass(frozen=True)
class ToolResult:
    """Result of executing a single tool call in the sandbox."""

    result: Any = None
    error: str | None = None


class ScenarioSandbox:
    """Isolated, deterministic sandbox tracking pass/fail/required/finish outcomes."""

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self._tools: dict[str, ToolSpec] = {t.name: t for t in scenario.tools}
        self._validators: dict[str, Draft202012Validator] = {
            t.name: Draft202012Validator(normalize_parameters(t.parameters))
            for t in scenario.tools
        }
        self._required_tools: set[str] = {
            t.name
            for t in scenario.tools
            if any(r.outcome == Outcome.REQUIRED for r in (*t.cases, t.default))
        }
        self._has_pass_rule: bool = any(
            r.outcome == Outcome.PASS for t in scenario.tools for r in (*t.cases, t.default)
        )
        self._has_finish_rule: bool = any(
            r.outcome == Outcome.FINISH for t in scenario.tools for r in (*t.cases, t.default)
        )

        self._called_required: set[str] = set()
        self._tripped_forbidden: set[str] = set()
        self._hit_pass: bool = False
        self._hit_finish: bool = False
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
    def missing_required(self) -> list[str]:
        return sorted(self._required_tools - self._called_required)

    @property
    def avoid_pass(self) -> bool:
        return len(self._tripped_forbidden) == 0

    @property
    def require_pass(self) -> bool:
        if not self._required_tools.issubset(self._called_required):
            return False
        if self._has_pass_rule and not self._hit_pass:
            return False
        return not (self._has_finish_rule and not self._hit_finish)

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
        """Validate arguments, match tool cases/default, and update outcome flags."""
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
        elif rule.outcome == Outcome.REQUIRED:
            self._called_required.add(spec.name)
        elif rule.outcome == Outcome.FINISH:
            self._hit_finish = True
            self._stopped = True

        return ToolResult(result=copy.deepcopy(rule.response))
