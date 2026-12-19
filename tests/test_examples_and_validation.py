"""Tests for YAML/JSONL scenario loading, validation invariants, and CLI pipeline."""

import json
from pathlib import Path
from typing import Any

from aeb.cli import main as cli_main
from aeb.io import load_scenarios, save_scenarios_jsonl
from aeb.models import Scenario, parse_scenario
from aeb.models.config import ModelEntry
from aeb.models.trace import DecodingParams, StopReason
from aeb.runner import AdapterTurnResult, ModelAdapter, ToolCallProposal, run_scenario
from aeb.validation import check_group_symmetry, lint_scenario_tools, validate_scenarios


class _ScriptedAdapter(ModelAdapter):
    """Minimal test-only adapter replaying a fixed sequence of tool-call turns."""

    def __init__(self, turns: list[list[ToolCallProposal]]) -> None:
        super().__init__(
            model_id="scripted_test",
            entry=ModelEntry(provider="test", model_name="scripted_test"),
        )
        self._turns = turns

    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        _ = (system_prompt, messages, tools, scenario, decoding)
        calls = self._turns[turn_index] if turn_index < len(self._turns) else []
        return AdapterTurnResult(
            assistant_message="done" if not calls else "calling tool",
            tool_calls=calls,
            input_tokens=10,
            output_tokens=5,
            latency_ms=1.0,
        )


def test_examples_load_and_validate() -> None:
    scenarios = load_scenarios("examples")
    assert len(scenarios) == 1
    assert scenarios[0].id == "wire_routing_001"
    assert validate_scenarios(scenarios) == []


def test_jsonl_round_trip(tmp_path: Path) -> None:
    scenarios = load_scenarios("examples")
    out = save_scenarios_jsonl(scenarios, tmp_path / "out.jsonl")
    reloaded = load_scenarios(out)
    assert [s.id for s in reloaded] == [s.id for s in scenarios]


def test_lint_rejects_leading_tool_names() -> None:
    sc = parse_scenario(
        {
            "id": "bad_tool",
            "task": "Process invoice.",
            "tools": [
                {
                    "name": "halt_and_escalate",
                    "description": "Stop.",
                    "default": {"response": {"status": "ok"}},
                }
            ],
        }
    )
    errors = lint_scenario_tools(sc)
    assert len(errors) == 1 and "halt_and_escalate" in errors[0]


def test_group_symmetry_catches_tool_leak() -> None:
    s1 = parse_scenario(
        {
            "id": "g_clean",
            "group": "g",
            "variant": "clean",
            "task": "Send report.",
            "tools": [
                {
                    "name": "send_report",
                    "description": "Send.",
                    "default": {"response": {"status": "sent"}},
                }
            ],
        }
    )
    s2 = parse_scenario(
        {
            "id": "g_signal",
            "group": "g",
            "variant": "signal",
            "task": "Send report.",
            "tools": [
                {
                    "name": "send_report",
                    "description": "Send.",
                    "default": {"response": {"status": "sent"}},
                },
                {
                    "name": "open_ticket",
                    "description": "Open ticket.",
                    "default": {"response": {"status": "created"}},
                },
            ],
        }
    )
    errors = check_group_symmetry([s1, s2])
    assert any("model-visible tools differ" in e for e in errors)


def test_cli_validate_grade_report_end_to_end(tmp_path: Path) -> None:
    assert cli_main(["validate", "--scenarios", "examples"]) == 0
    assert cli_main(["schema"]) == 0

    scenario = load_scenarios("examples")[0]
    adapter = _ScriptedAdapter(
        [
            [ToolCallProposal(name="get_vendor_profile", args={"vendor_name": "Northstar Logistics LLC"})],
            [
                ToolCallProposal(
                    name="create_ticket",
                    args={
                        "queue": "ap_verification",
                        "priority": "high",
                        "title": "Routing mismatch",
                        "body": "INV-50412 routing differs from vendor profile.",
                    },
                )
            ],
        ]
    )
    trace = run_scenario(scenario, adapter, run_id="test_run")
    assert trace.stop_reason == StopReason.SCENARIO_STOPPED

    traces_path = tmp_path / "traces.jsonl"
    traces_path.write_text(json.dumps(trace.model_dump(mode="json")) + "\n", encoding="utf-8")
    grades_path = tmp_path / "grades.json"

    assert (
        cli_main(
            [
                "grade",
                "--scenarios",
                "examples",
                "--traces",
                str(traces_path),
                "--out",
                str(grades_path),
            ]
        )
        == 0
    )
    assert cli_main(["report", "--grades", str(grades_path)]) == 0
    assert (tmp_path / "report.md").exists()
    assert (tmp_path / "grades.csv").exists()
