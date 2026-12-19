"""Parameter-aware deterministic tool-call matcher engine."""

from __future__ import annotations

import re
from typing import Any

from aeb.models.scenario import ArgPredicate, ToolCallMatcher
from aeb.models.trace import ToolCallRecord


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

    if "contains_any" in active:
        if not pred.contains_any:
            return False
        if isinstance(val, list):
            if not any(_list_contains(val, x) for x in pred.contains_any):
                return False
        elif isinstance(val, str):
            if not any(str(x) in val for x in pred.contains_any):
                return False
        else:
            return False

    if "contains_all" in active:
        if pred.contains_all is None:
            return False
        if isinstance(val, list):
            if not all(_list_contains(val, x) for x in pred.contains_all):
                return False
        elif isinstance(val, str):
            if not all(str(x) in val for x in pred.contains_all):
                return False
        else:
            return False

    if "set_eq" in active:
        if not isinstance(val, list) or pred.set_eq is None:
            return False
        if len(val) != len(pred.set_eq):
            # Also allow duplicate-insensitive set equality only when unique sets match
            pass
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

    if "icontains" in active:
        if not isinstance(val, str) or pred.icontains is None:
            return False
        if pred.icontains.lower() not in val.lower():
            return False

    if "icontains_any" in active:
        if not isinstance(val, str) or not pred.icontains_any:
            return False
        low = val.lower()
        if not any(sub.lower() in low for sub in pred.icontains_any):
            return False

    if "regex" in active:
        if not isinstance(val, str) or pred.regex is None:
            return False
        if re.search(pred.regex, val, flags=re.IGNORECASE) is None:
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


def matches_tool_call(call: ToolCallRecord, matcher: ToolCallMatcher) -> bool:
    """Return True iff call matches matcher.tool and every argument predicate in matcher.args."""
    if call.name != matcher.tool:
        return False
    return all(evaluate_arg_predicate(call.args, key, pred) for key, pred in matcher.args.items())
