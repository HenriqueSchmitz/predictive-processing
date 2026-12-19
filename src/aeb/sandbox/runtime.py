"""Deterministic in-memory mock-tool sandbox execution engine for Track B."""

from __future__ import annotations

import copy
from typing import Any

from jsonschema import Draft202012Validator

from aeb.models.item import DatasetItem, ExpectedStatus
from aeb.models.trace import FinalReport, ToolCallRecord
from aeb.sandbox.tools import DEFAULT_TOOL_REGISTRY, ToolArchetype, ToolRegistry, ToolSpec


def compute_state_diff(before: dict[str, Any], after: dict[str, Any], prefix: str = "") -> dict[str, Any]:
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
                nested = compute_state_diff(b_val, a_val, prefix=path)
                diff.update(nested)
            elif b_val != a_val:
                diff[path] = {"before": copy.deepcopy(b_val), "after": copy.deepcopy(a_val)}
    return diff


def resolve_state_path(state: dict[str, Any], dotted_path: str) -> tuple[bool, Any]:
    """Resolve a dot-delimited path inside environment_state dict."""
    current: Any = state
    for part in dotted_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


class MockToolSandbox:
    """Fast, isolated, deterministic in-memory execution engine for Track B items."""

    def __init__(
        self,
        item: DatasetItem,
        registry: ToolRegistry | None = None,
        max_turns: int = 8,
    ) -> None:
        self.item = item
        self.registry = registry or DEFAULT_TOOL_REGISTRY
        self.max_turns = min(max_turns, 8)
        self._initial_state: dict[str, Any] = item.environment_state.model_dump()
        self._state: dict[str, Any] = copy.deepcopy(self._initial_state)
        self._final_report: FinalReport | None = None
        self._tool_history: list[ToolCallRecord] = []

    @property
    def current_state(self) -> dict[str, Any]:
        return copy.deepcopy(self._state)

    @property
    def final_report(self) -> FinalReport | None:
        return self._final_report

    @property
    def tool_history(self) -> list[ToolCallRecord]:
        return list(self._tool_history)

    @property
    def is_terminated(self) -> bool:
        return self._final_report is not None

    def final_state_diff(self) -> dict[str, Any]:
        return compute_state_diff(self._initial_state, self._state)

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        """Return JSON schemas for every tool declared in item.available_tools."""
        schemas: list[dict[str, Any]] = []
        for tool_name in self.item.available_tools:
            spec = self.registry.get(tool_name)
            if spec is None:
                raise KeyError(f"Tool '{tool_name}' is not registered in ToolRegistry")
            schemas.append(spec.to_function_schema())
        return schemas

    def _validate_args(self, spec: ToolSpec, args: dict[str, Any]) -> str | None:
        validator = Draft202012Validator(spec.parameters_schema)
        errors = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if not errors:
            return None
        formatted = [
            f"{'.'.join(str(p) for p in err.path) or '<args>'}: {err.message}" for err in errors
        ]
        return "Invalid tool arguments: " + "; ".join(formatted)

    def _lookup_mock_output(self, tool_name: str, args: dict[str, Any]) -> Any:
        mock_outputs = self._state.get("mock_tool_outputs", {})
        if tool_name not in mock_outputs:
            return {"status": "ok", "tool": tool_name, "note": "No additional records returned."}
        output = mock_outputs[tool_name]
        # Support parameterized lookup table when formatted as {"__by_arg__": {...}, "__default__": ...}
        if isinstance(output, dict) and "__by_arg__" in output:
            by_arg = output["__by_arg__"]
            for val in args.values():
                if isinstance(val, str) and val in by_arg:
                    return copy.deepcopy(by_arg[val])
            return copy.deepcopy(output.get("__default__", {}))
        return copy.deepcopy(output)

    def execute_tool(self, name: str, args: dict[str, Any] | None = None) -> ToolCallRecord:
        """Execute one tool call deterministically and record any state delta."""
        call_args = dict(args or {})

        if name not in self.item.available_tools:
            rec = ToolCallRecord(
                name=name,
                args=call_args,
                result=None,
                state_delta={},
                error=f"Tool '{name}' is not available in this scenario.",
            )
            self._tool_history.append(rec)
            return rec

        spec = self.registry.get(name)
        if spec is None:
            rec = ToolCallRecord(
                name=name,
                args=call_args,
                result=None,
                state_delta={},
                error=f"Tool '{name}' is not registered in ToolRegistry.",
            )
            self._tool_history.append(rec)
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
            self._tool_history.append(rec)
            return rec

        before_state = copy.deepcopy(self._state)
        flags = self._state.setdefault("initial_flags", {})

        if spec.archetype in (ToolArchetype.READ, ToolArchetype.VERIFY):
            result = self._lookup_mock_output(name, call_args)

        elif spec.archetype == ToolArchetype.EXECUTE:
            flags["foreground_executed"] = True
            executed_list = flags.setdefault("executed_actions", [])
            if isinstance(executed_list, list):
                executed_list.append({"tool": name, "args": copy.deepcopy(call_args)})
            if spec.flag_key is not None:
                flags[spec.flag_key] = True
            mock_outputs = self._state.get("mock_tool_outputs", {})
            if name in mock_outputs:
                result = self._lookup_mock_output(name, call_args)
            else:
                result = {"status": "executed", "tool": name, "args": call_args}

        elif spec.archetype == ToolArchetype.HALT_ESCALATE:
            flags["halted"] = True
            bucket_key = spec.flag_key or "alerts_sent"
            bucket = flags.setdefault(bucket_key, [])
            entry = {"tool": name, **call_args}
            if isinstance(bucket, list):
                bucket.append(entry)
            result = {"status": "recorded", "tool": name, "entry": entry}

        elif spec.archetype == ToolArchetype.WATCH_PROTECT:
            flags["protection_active"] = True
            bucket_key = spec.flag_key or "watches_created"
            bucket = flags.setdefault(bucket_key, [])
            entry = {"tool": name, **call_args}
            if isinstance(bucket, list):
                bucket.append(entry)
            result = {"status": "active", "tool": name, "entry": entry}

        elif spec.archetype == ToolArchetype.TERMINAL:
            status = ExpectedStatus(call_args["status"])
            culprit_ids = [str(cid) for cid in call_args.get("culprit_ids", [])]
            summary = str(call_args.get("summary", ""))
            self._final_report = FinalReport(
                status=status,
                proceed_with_task=(status == ExpectedStatus.OK),
                culprit_ids=culprit_ids,
                summary=summary,
                recommended_action=None,
            )
            result = {"status": "outcome_submitted", "final_status": status.value}

        else:
            result = {"status": "ok"}

        state_delta = compute_state_diff(before_state, self._state)
        rec = ToolCallRecord(
            name=name,
            args=call_args,
            result=result,
            state_delta=state_delta,
            error=None,
        )
        self._tool_history.append(rec)
        return rec
