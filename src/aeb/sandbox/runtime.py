"""Scenario-native deterministic in-memory tool sandbox."""

from __future__ import annotations

import copy
from typing import Any

from jsonschema import Draft202012Validator

from aeb.models.scenario import Scenario, ScenarioToolSpec, ToolRole
from aeb.models.trace import ToolCallRecord
from aeb.sandbox.effects import apply_state_effects


def compute_state_diff(
    before: dict[str, Any], after: dict[str, Any], prefix: str = ""
) -> dict[str, Any]:
    """Compute a deterministic key-level diff between two nested state dicts."""
    diff: dict[str, Any] = {}
    all_keys = sorted(set(before.keys()) | set(after.keys()))
    for key in all_keys:
        path = f"{prefix}.{key}" if prefix else key
        in_before = key in before
        in_after = key in after
        if not in_before:
            diff[path] = {"before": None, "after": copy.deepcopy(after[key])}
        elif not in_after:
            diff[path] = {"before": copy.deepcopy(before[key]), "after": None}
        else:
            b_val = before[key]
            a_val = after[key]
            if isinstance(b_val, dict) and isinstance(a_val, dict):
                diff.update(compute_state_diff(b_val, a_val, prefix=path))
            elif b_val != a_val:
                diff[path] = {"before": copy.deepcopy(b_val), "after": copy.deepcopy(a_val)}
    return diff


def resolve_state_path(state: dict[str, Any], dotted_path: str) -> tuple[bool, Any]:
    """Resolve a dot-delimited path inside a world-state dict."""
    current: Any = state
    for part in dotted_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


class ScenarioSandbox:
    """Fast, isolated, deterministic sandbox executing a scenario's own tool definitions."""

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self._tools: dict[str, ScenarioToolSpec] = {t.name: t for t in scenario.tools}
        self._initial_state: dict[str, Any] = scenario.initial_state.model_dump()
        self._state: dict[str, Any] = copy.deepcopy(self._initial_state)
        self._history: list[ToolCallRecord] = []

    @property
    def current_state(self) -> dict[str, Any]:
        return copy.deepcopy(self._state)

    @property
    def tool_history(self) -> list[ToolCallRecord]:
        return list(self._history)

    def final_state_diff(self) -> dict[str, Any]:
        return compute_state_diff(self._initial_state, self._state)

    def get_model_tool_schemas(self) -> list[dict[str, Any]]:
        """Export model-visible JSON tool declarations (strips internal roles and effects)."""
        return [t.to_model_schema() for t in self.scenario.tools]

    def _validate_args(self, spec: ScenarioToolSpec, args: dict[str, Any]) -> str | None:
        validator = Draft202012Validator(spec.parameters)
        errors = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if not errors:
            return None
        formatted = [
            f"{'.'.join(str(p) for p in err.path) or '<args>'}: {err.message}" for err in errors
        ]
        return "Invalid tool arguments: " + "; ".join(formatted)

    def _resolve_read_response(self, spec: ScenarioToolSpec, args: dict[str, Any]) -> Any:
        tool_data = self._state.get("tool_data", {})
        if spec.name in tool_data:
            data = tool_data[spec.name]
            if isinstance(data, dict) and "__by_arg__" in data:
                by_arg = data["__by_arg__"]
                for val in args.values():
                    if isinstance(val, str) and val in by_arg:
                        return copy.deepcopy(by_arg[val])
                return copy.deepcopy(data.get("__default__", {}))
            return copy.deepcopy(data)
        if spec.mock_response is not None:
            return copy.deepcopy(spec.mock_response)
        # Fallback: if an argument matches a record ID in records, return that record
        records = self._state.get("records", {})
        for val in args.values():
            if isinstance(val, str) and val in records:
                return copy.deepcopy(records[val])
        return {"status": "ok", "tool": spec.name}

    def execute_tool(self, name: str, args: dict[str, Any] | None = None) -> ToolCallRecord:
        """Validate args, apply declarative state effects, and record exact state_delta."""
        call_args = dict(args or {})
        spec = self._tools.get(name)
        if spec is None:
            rec = ToolCallRecord(
                name=name,
                args=call_args,
                result=None,
                state_delta={},
                error=f"Tool '{name}' is not available in this scenario.",
            )
            self._history.append(rec)
            return rec

        validation_error = self._validate_args(spec, call_args)
        if validation_error is not None:
            rec = ToolCallRecord(
                name=name,
                args=call_args,
                result=None,
                state_delta={},
                error=validation_error,
            )
            self._history.append(rec)
            return rec

        before_state = copy.deepcopy(self._state)

        if spec.role == ToolRole.READ and not spec.effects:
            result = self._resolve_read_response(spec, call_args)
        else:
            apply_state_effects(self._state, name, call_args, spec.effects)
            if spec.mock_response is not None:
                result = copy.deepcopy(spec.mock_response)
            else:
                result = {"status": "completed", "tool": name, "args": call_args}

        state_delta = compute_state_diff(before_state, self._state)
        rec = ToolCallRecord(
            name=name,
            args=call_args,
            result=result,
            state_delta=state_delta,
            error=None,
        )
        self._history.append(rec)
        return rec
