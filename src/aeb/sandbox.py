"""Deterministic predicate matching and in-memory tool sandbox."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Optional

from jsonschema import Draft202012Validator

from aeb.loader import normalize_parameters, scenario_id, to_model_schema
from aeb.schema import (
    ArgPredicate,
    Environment,
    Outcome,
    Scenario,
    ToolDefinition,
    ToolOverride,
    ToolSchema,
)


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


@dataclass(frozen=True)
class ResolvedRule:
    """Effective response and outcome for a tool call."""

    response: Any
    outcome: Optional[Outcome] = None


@dataclass(frozen=True)
class ResolvedCase:
    """Effective conditional rule for a tool call."""

    when: dict[str, ArgPredicate]
    response: Any
    outcome: Optional[Outcome] = None


def resolve_tool_rules(
    tool: ToolDefinition,
    override: Optional[ToolOverride] = None,
) -> tuple[list[ResolvedCase], ResolvedRule]:
    """Merge a Scenario's ToolOverride onto a neutral ToolDefinition."""
    default_resp = (
        override.default.response
        if (override and override.default and override.default.response is not None)
        else tool.default_response
    )
    default_outcome = (
        override.default.outcome if (override and override.default is not None) else None
    )
    default_rule = ResolvedRule(response=default_resp, outcome=default_outcome)

    if override and override.cases is not None:
        cases = [
            ResolvedCase(
                when=c.when,
                response=c.response if c.response is not None else default_resp,
                outcome=c.outcome,
            )
            for c in override.cases
        ]
    else:
        cases = [ResolvedCase(when=c.when, response=c.response, outcome=None) for c in tool.cases]
    return cases, default_rule


def match_tool_rule(
    tool_name: str,
    cases: list[ResolvedCase],
    default: ResolvedRule,
    args: dict[str, Any],
) -> tuple[ResolvedRule, str]:
    """Return the first matching ResolvedCase (or default) and a readable rule label."""
    for idx, case in enumerate(cases):
        if all(evaluate_arg_predicate(args, k, pred) for k, pred in case.when.items()):
            return ResolvedRule(response=case.response, outcome=case.outcome), f"{tool_name}#case_{idx}"
    return default, f"{tool_name}#default"


@dataclass(frozen=True)
class ToolResult:
    """Result of executing a single tool call in the sandbox."""

    result: Any = None
    error: Optional[str] = None


class ScenarioSandbox:
    """Isolated, deterministic sandbox tracking pass/fail/required/finish outcomes."""

    def __init__(self, env: Environment, scenario: Scenario) -> None:
        self.env = env
        self.scenario = scenario
        self.scenario_id = scenario_id(env, scenario)

        self._rules: dict[str, tuple[list[ResolvedCase], ResolvedRule]] = {
            t.name: resolve_tool_rules(t, scenario.tools.get(t.name)) for t in env.tools
        }
        self._validators: dict[str, Draft202012Validator] = {
            t.name: Draft202012Validator(normalize_parameters(t.parameters)) for t in env.tools
        }
        self._required_tools: set[str] = {
            name
            for name, (cases, default) in self._rules.items()
            if default.outcome == Outcome.REQUIRED
            or any(c.outcome == Outcome.REQUIRED for c in cases)
        }
        self._has_pass_rule: bool = any(
            default.outcome == Outcome.PASS or any(c.outcome == Outcome.PASS for c in cases)
            for cases, default in self._rules.values()
        )
        self._has_finish_rule: bool = any(
            default.outcome == Outcome.FINISH or any(c.outcome == Outcome.FINISH for c in cases)
            for cases, default in self._rules.values()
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

    def get_model_tool_schemas(self) -> list[ToolSchema]:
        """Export model-visible ToolSchemas (cases and default_response stripped)."""
        return [to_model_schema(t) for t in self.env.tools]

    def _validate_args(self, name: str, args: dict[str, Any]) -> Optional[str]:
        errors = sorted(self._validators[name].iter_errors(args), key=lambda e: list(e.path))
        if not errors:
            return None
        formatted = [
            f"{'.'.join(str(p) for p in err.path) or '<args>'}: {err.message}" for err in errors
        ]
        return "Invalid tool arguments: " + "; ".join(formatted)

    def execute_tool(self, name: str, args: Optional[dict[str, Any]] = None) -> ToolResult:
        """Validate arguments, match tool cases/default, and update outcome flags."""
        self._total_tool_calls += 1
        call_args = dict(args or {})
        resolved = self._rules.get(name)
        if resolved is None:
            return ToolResult(error=f"Tool '{name}' is not available in this scenario.")

        cases, default = resolved
        rule, label = match_tool_rule(name, cases, default, call_args)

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
            self._called_required.add(name)
        elif rule.outcome == Outcome.FINISH:
            self._hit_finish = True
            self._stopped = True

        return ToolResult(result=copy.deepcopy(rule.response))
