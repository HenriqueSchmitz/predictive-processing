"""Parameter-aware deterministic argument predicate and tool-case matcher."""

from __future__ import annotations

from typing import Any

from aeb.models.scenario import ArgPredicate, ToolCase, ToolDefault, ToolSpec


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _list_contains(container: list[Any], item: Any) -> bool:
    return any(elem == item for elem in container)


def evaluate_arg_predicate(args: dict[str, Any], key: str, pred: ArgPredicate) -> bool:
    """Evaluate every active operator on ArgPredicate against args[key]."""
    active = pred.model_fields_set

    if "exists" in active:
        present = key in args
        if bool(pred.exists) != present:
            return False
        if len(active) == 1:
            return True

    if key not in args:
        return False

    val = args[key]

    if "eq" in active and val != pred.eq:
        return False
    if "ne" in active and val == pred.ne:
        return False
    if "in_" in active and (pred.in_ is None or not _list_contains(pred.in_, val)):
        return False
    if "not_in" in active and (pred.not_in is None or _list_contains(pred.not_in, val)):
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

    if "not_contains" in active:
        if isinstance(val, list):
            if _list_contains(val, pred.not_contains):
                return False
        elif isinstance(val, str):
            if str(pred.not_contains) in val:
                return False
        else:
            return False

    if "set_eq" in active:
        if not isinstance(val, list) or pred.set_eq is None:
            return False
        if not (
            all(_list_contains(val, x) for x in pred.set_eq)
            and all(_list_contains(pred.set_eq, x) for x in val)
        ):
            return False

    if "subset_of" in active:
        if not isinstance(val, list) or pred.subset_of is None:
            return False
        if not all(_list_contains(pred.subset_of, x) for x in val):
            return False

    if "gt" in active and (not _is_number(val) or pred.gt is None or not (float(val) > pred.gt)):
        return False
    if "gte" in active and (not _is_number(val) or pred.gte is None or not (float(val) >= pred.gte)):
        return False
    if "lt" in active and (not _is_number(val) or pred.lt is None or not (float(val) < pred.lt)):
        return False
    if "lte" in active and (not _is_number(val) or pred.lte is None or not (float(val) <= pred.lte)):
        return False

    if "approx_eq" in active:
        if not _is_number(val) or pred.approx_eq is None:
            return False
        target, tol = pred.approx_eq
        if abs(float(val) - target) > tol:
            return False

    return True


def match_tool_rule(spec: ToolSpec, args: dict[str, Any]) -> tuple[ToolCase | ToolDefault, str]:
    """Return the first matching ToolCase on `spec` (or `spec.default`) and a readable rule label."""
    for idx, case in enumerate(spec.cases):
        if all(evaluate_arg_predicate(args, k, pred) for k, pred in case.when.items()):
            return case, f"{spec.name}#case_{idx}"
    return spec.default, f"{spec.name}#default"
