"""Parameter-aware deterministic argument predicate and tool-case matcher."""

from __future__ import annotations

from typing import Any

from aeb.models.scenario import ArgPredicate, ToolResponse, ToolSpec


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
