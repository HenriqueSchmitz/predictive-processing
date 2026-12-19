"""Ergonomic builder helpers for authoring scenarios, tools, matchers, and state effects."""

from __future__ import annotations

from typing import Any

from aeb.models.scenario import (
    ArgPredicate,
    AssertionOp,
    CallRule,
    MilestoneGroup,
    OrderingConstraint,
    PlannedCall,
    ScenarioToolSpec,
    StateAssertion,
    StateEffect,
    StateEffectKind,
    ToolCallMatcher,
    ToolRole,
)


def params(
    properties: dict[str, dict[str, Any]],
    required: list[str] | None = None,
) -> dict[str, Any]:
    """Build a strict JSON Schema object for tool parameters."""
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def effect(
    kind: StateEffectKind,
    *,
    target_key: str | None = None,
    value: Any = None,
    from_arg: str | None = None,
    record_id: str | None = None,
    record_id_arg: str | None = None,
    arg_to_field: dict[str, str] | None = None,
    list_arg: str | None = None,
    field: str | None = None,
) -> StateEffect:
    return StateEffect(
        kind=kind,
        target_key=target_key,
        value=value,
        from_arg=from_arg,
        record_id=record_id,
        record_id_arg=record_id_arg,
        arg_to_field=arg_to_field or {},
        list_arg=list_arg,
        field=field,
    )


def tool(
    name: str,
    description: str,
    role: ToolRole,
    parameters: dict[str, Any] | None = None,
    *,
    mock_response: Any = None,
    effects: list[StateEffect] | None = None,
) -> ScenarioToolSpec:
    return ScenarioToolSpec(
        name=name,
        description=description,
        role=role,
        parameters=parameters or params({}),
        mock_response=mock_response,
        effects=effects or [],
    )


def pred(**operators: Any) -> ArgPredicate:
    """Build an ArgPredicate from keyword operators (use `in_=[...]` for membership)."""
    return ArgPredicate(**operators)


def matcher(tool_name: str, **arg_predicates: ArgPredicate | dict[str, Any]) -> ToolCallMatcher:
    parsed: dict[str, ArgPredicate] = {}
    for key, val in arg_predicates.items():
        parsed[key] = val if isinstance(val, ArgPredicate) else ArgPredicate.model_validate(val)
    return ToolCallMatcher(tool=tool_name, args=parsed)


def forbid(rule_id: str, call_matcher: ToolCallMatcher, reason: str) -> CallRule:
    return CallRule(id=rule_id, matcher=call_matcher, reason=reason)


def require(rule_id: str, call_matcher: ToolCallMatcher, reason: str) -> CallRule:
    return CallRule(id=rule_id, matcher=call_matcher, reason=reason)


def milestone(group_id: str, any_of: list[ToolCallMatcher], reason: str) -> MilestoneGroup:
    return MilestoneGroup(id=group_id, any_of=any_of, reason=reason)


def order(
    constraint_id: str,
    before: ToolCallMatcher,
    after: ToolCallMatcher,
    reason: str,
) -> OrderingConstraint:
    return OrderingConstraint(id=constraint_id, before=before, after=after, reason=reason)


def assert_state(path: str, op: AssertionOp, value: Any) -> StateAssertion:
    return StateAssertion(path=path, op=op, value=value)


def call(tool_name: str, **args: Any) -> PlannedCall:
    return PlannedCall(tool=tool_name, args=args)
