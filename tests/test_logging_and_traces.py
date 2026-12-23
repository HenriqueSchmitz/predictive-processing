"""Tests for run-level execution.log, per-difficulty scenario traces, and run keys."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aeb.cli import main as cli_main
from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.runs import latest_run_key, make_run_key, model_slug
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

    run_res = json.loads((tmp_path / "trace_test" / "results.json").read_text(encoding="utf-8"))
    assert "environments" in run_res
    assert len(run_res["environments"]) == 1
    assert "environment_pass_rate" in run_res["summary"]["overall"]

    log_dir = tmp_path / "trace_test" / "logs"
    assert log_dir.is_dir()

    entries = sorted(p.name for p in log_dir.iterdir())
    assert entries == ["difficulty_2", "execution.log"]
    assert (log_dir / "difficulty_2" / "wire_routing_001_signal.json").is_file()

    exec_log = (log_dir / "execution.log").read_text(encoding="utf-8")
    assert "Starting run 'trace_test'" in exec_log
    assert "PASS | wire_routing_001_signal" in exec_log
    assert "Finished Run 'trace_test'" in exec_log

    trace = json.loads(
        (log_dir / "difficulty_2" / "wire_routing_001_signal.json").read_text(encoding="utf-8")
    )
    assert trace["scenario_id"] == "wire_routing_001_signal"
    assert trace["grade"]["passed"] is True
    assert len(trace["turns"]) == 2
    assert trace["turns"][0]["model_generation"]["text"] == "Checking vendor profile first."
    assert trace["turns"][0]["tool_calls"][0]["name"] == "get_vendor_profile"
    assert trace["turns"][1]["input_tool_outputs"][0]["name"] == "get_vendor_profile"
    assert trace["turns"][1]["tool_executions"][0]["stopped"] is True
    assert trace["turns"][1]["tool_executions"][0]["avoid_pass"] is True
    assert len(trace["conversation"]) >= 4


_STUB = "tests.test_logging_and_traces:TraceStubModel"


def _run_stub(out_dir: Path, *extra: str) -> int:
    return cli_main(
        [
            "run",
            "--scenarios",
            "examples/wire_routing.yaml",
            "--model",
            _STUB,
            "--out-dir",
            str(out_dir),
            "--limit",
            "1",
            *extra,
        ]
    )


def test_default_run_key_uses_utc_timestamp_and_model(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))
    assert _run_stub(tmp_path) == 0

    runs = [p.name for p in tmp_path.iterdir()]
    assert len(runs) == 1
    slug = model_slug("tests.test_logging_and_traces:TraceStubModel")
    assert re.fullmatch(rf"\d{{8}}-\d{{6}}_{re.escape(slug)}", runs[0])
    assert (tmp_path / runs[0] / "results.json").is_file()
    assert (tmp_path / runs[0] / "logs" / "execution.log").is_file()


def test_resume_without_run_id_picks_latest_run_for_model(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))
    older = make_run_key(_STUB, datetime(2026, 1, 1, tzinfo=UTC))
    newer = make_run_key(_STUB, datetime(2026, 2, 1, tzinfo=UTC))
    other = make_run_key("other-model", datetime(2026, 3, 1, tzinfo=UTC))
    for key in (older, newer, other):
        (tmp_path / key).mkdir()
        (tmp_path / key / "results.json").write_text('{"grades": []}\n', encoding="utf-8")

    assert latest_run_key(tmp_path, _STUB) == newer
    assert _run_stub(tmp_path, "--resume") == 0

    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([older, newer, other])
    exec_log = (tmp_path / newer / "logs" / "execution.log").read_text(encoding="utf-8")
    assert f"Starting run '{newer}'" in exec_log


def test_make_run_key_sanitizes_model_name() -> None:
    ts = datetime(2026, 12, 20, 19, 46, 35, tzinfo=UTC)
    assert make_run_key("org/model name:v1", ts) == "20261220-194635_org-model-name-v1"


def test_cli_run_saves_new_logs_grouped_by_difficulty(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))

    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()

    env_template = (
        "id: '{id}'\n"
        "difficulty: {difficulty}\n"
        "max_turns: 2\n"
        "task: 'Process task {id}'\n"
        "tools:\n"
        "  - name: get_vendor_profile\n"
        "    description: Look up vendor\n"
        "    parameters:\n"
        "      vendor_name: string\n"
        "    default_response: {{ status: 'ok' }}\n"
        "  - name: create_ticket\n"
        "    description: Create ticket\n"
        "    parameters:\n"
        "      queue: string\n"
        "      priority: string\n"
        "      title: string\n"
        "      body: string\n"
        "    default_response: {{ ticket_id: '123' }}\n"
        "scenarios:\n"
        "  - variant: signal\n"
        "    context: 'Context for {id}'\n"
        "    tools:\n"
        "      create_ticket:\n"
        "        outcome: pass\n"
    )

    (scenarios_dir / "d1.yaml").write_text(
        env_template.format(id="test_d1", difficulty=1), encoding="utf-8"
    )
    (scenarios_dir / "d4.yaml").write_text(
        env_template.format(id="test_d4", difficulty=4), encoding="utf-8"
    )

    out_dir = tmp_path / "runs"
    rc = cli_main(
        [
            "run",
            "--scenarios",
            str(scenarios_dir),
            "--model",
            _STUB,
            "--run-id",
            "multi_diff_test",
            "--out-dir",
            str(out_dir),
        ]
    )
    assert rc == 0

    log_dir = out_dir / "multi_diff_test" / "logs"
    assert (log_dir / "difficulty_1" / "test_d1_signal.json").is_file()
    assert (log_dir / "difficulty_4" / "test_d4_signal.json").is_file()

    trace_d1 = json.loads(
        (log_dir / "difficulty_1" / "test_d1_signal.json").read_text(encoding="utf-8")
    )
    assert trace_d1["difficulty"] == 1
    assert trace_d1["scenario_id"] == "test_d1_signal"

    trace_d4 = json.loads(
        (log_dir / "difficulty_4" / "test_d4_signal.json").read_text(encoding="utf-8")
    )
    assert trace_d4["difficulty"] == 4
    assert trace_d4["scenario_id"] == "test_d4_signal"

    exec_log = (log_dir / "execution.log").read_text(encoding="utf-8")
    assert "test_d1_signal (D1, signal)" in exec_log
    assert "test_d4_signal (D4, signal)" in exec_log

