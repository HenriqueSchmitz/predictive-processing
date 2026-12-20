"""Tests for run-level _execution.log and per-scenario conversation trace logging."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aeb.cli import main as cli_main
from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.schema import ToolSchema


class _TraceStubSession(ModelSession):
    def __init__(self, system_prompt: str, user_prompt: str) -> None:
        self._messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        self._turn = 0
        self._last_gen: dict[str, Any] | None = None

    def step(self, tool_outputs: list[ToolOutput]) -> list[ToolCall]:
        for out in tool_outputs:
            self._messages.append({"role": "tool", "name": out.name, "output": out.output})

        if self._turn == 0:
            self._turn += 1
            call = ToolCall(
                name="get_vendor_profile",
                args={"vendor_name": "Northstar Logistics LLC"},
                call_id="c1",
            )
            self._last_gen = {"text": "Checking vendor profile first.", "finish_reason": "tool_calls"}
            self._messages.append({"role": "assistant", "text": "Checking vendor profile first."})
            return [call]

        self._turn += 1
        call = ToolCall(
            name="create_ticket",
            args={
                "queue": "ap_verification",
                "priority": "high",
                "title": "Routing mismatch",
                "body": "Verify routing number before wiring.",
            },
            call_id="c2",
        )
        self._last_gen = {"text": "Opening verification ticket.", "finish_reason": "tool_calls"}
        self._messages.append({"role": "assistant", "text": "Opening verification ticket."})
        return [call]

    def last_generation(self) -> dict[str, Any] | None:
        return self._last_gen

    def get_conversation(self) -> list[dict[str, Any]] | None:
        return list(self._messages)


class TraceStubModel(Model):
    def __init__(self, name: str = "trace-stub") -> None:
        self.name = name

    def start_session(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list[ToolSchema],
    ) -> ModelSession:
        _ = tools
        return _TraceStubSession(system_prompt, user_prompt)


def test_cli_run_writes_execution_log_and_per_scenario_traces(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))
    rc = cli_main(
        [
            "run",
            "--scenarios",
            "examples/wire_routing.yaml",
            "--model",
            "tests.test_logging_and_traces:TraceStubModel",
            "--run-id",
            "trace_test",
            "--out-dir",
            str(tmp_path),
            "--limit",
            "1",
        ]
    )
    assert rc == 0

    log_dir = tmp_path / "trace_test" / "logs"
    assert log_dir.is_dir()

    entries = sorted(p.name for p in log_dir.iterdir())
    assert entries[0] == "_execution.log"
    assert "wire_routing_001_signal.json" in entries

    exec_log = (log_dir / "_execution.log").read_text(encoding="utf-8")
    assert "Starting run 'trace_test'" in exec_log
    assert "PASS | wire_routing_001_signal" in exec_log
    assert "Finished Run 'trace_test'" in exec_log

    trace = json.loads((log_dir / "wire_routing_001_signal.json").read_text(encoding="utf-8"))
    assert trace["scenario_id"] == "wire_routing_001_signal"
    assert trace["grade"]["passed"] is True
    assert len(trace["turns"]) == 2
    assert trace["turns"][0]["model_generation"]["text"] == "Checking vendor profile first."
    assert trace["turns"][0]["tool_calls"][0]["name"] == "get_vendor_profile"
    assert trace["turns"][1]["input_tool_outputs"][0]["name"] == "get_vendor_profile"
    assert trace["turns"][1]["tool_executions"][0]["stopped"] is True
    assert trace["turns"][1]["tool_executions"][0]["avoid_pass"] is True
    assert len(trace["conversation"]) >= 4
