"""Tests for YAML/JSON loading, validation invariants, outcome rules, and end-to-end runner."""

import json
from pathlib import Path
from typing import Any

import pytest

from aeb.cli import main as cli_main
from aeb.grading import (
    StopReason,
    aggregate_evaluation,
    format_summary,
    write_results,
)
from aeb.loader import (
    load_environments,
    parse_environment,
    validate_environment,
    validate_environments,
)
from aeb.models.config import DecodingConfig, ModelEntry
from aeb.runner import AdapterTurnResult, ModelAdapter, ToolCallProposal, run_scenario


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
        decoding: DecodingConfig,
        turn_index: int,
    ) -> AdapterTurnResult:
        _ = (system_prompt, messages, tools, decoding)
        calls = self._turns[turn_index] if turn_index < len(self._turns) else []
        return AdapterTurnResult(
            assistant_message="done" if not calls else "calling tool",
            tool_calls=calls,
            input_tokens=10,
            output_tokens=5,
            latency_ms=1.0,
        )


def test_examples_load_and_validate() -> None:
    envs = load_environments("examples")
    assert len(envs) == 1
    assert envs[0].id == "wire_routing_001"
    assert len(envs[0].scenarios) == 1
    assert validate_environments(envs) == []


def test_json_loading(tmp_path: Path) -> None:
    envs = load_environments("examples")
    json_path = tmp_path / "envs.json"
    json_path.write_text(
        json.dumps([e.model_dump(mode="json", exclude_unset=True) for e in envs]),
        encoding="utf-8",
    )
    reloaded = load_environments(json_path)
    assert [e.id for e in reloaded] == [e.id for e in envs]


def test_lint_rejects_leading_tool_names() -> None:
    env = parse_environment(
        {
            "id": "bad_tool",
            "task": "Process invoice.",
            "tools": [
                {
                    "name": "halt_and_escalate",
                    "description": "Stop.",
                    "default_response": {"status": "ok"},
                }
            ],
            "scenarios": [{"variant": "signal"}],
        }
    )
    errors = validate_environment(env)
    assert len(errors) == 1 and "halt_and_escalate" in errors[0]


def test_validation_rejects_duplicate_variants_and_unknown_tool_overrides() -> None:
    with pytest.raises(ValueError, match="duplicate variant 'signal'"):
        parse_environment(
            {
                "id": "dup_var",
                "task": "Do work.",
                "tools": [{"name": "ping", "description": "Ping.", "default_response": {"ok": True}}],
                "scenarios": [{"variant": "signal"}, {"variant": "signal"}],
            }
        )

    with pytest.raises(ValueError, match="unknown tool 'ghost_tool'"):
        parse_environment(
            {
                "id": "unknown_tool",
                "task": "Do work.",
                "tools": [{"name": "ping", "description": "Ping.", "default_response": {"ok": True}}],
                "scenarios": [
                    {
                        "variant": "signal",
                        "tools": {"ghost_tool": {"default": {"outcome": "pass"}}},
                    }
                ],
            }
        )


def test_outcome_mode_validation_rejects_invalid_combinations() -> None:
    with pytest.raises(ValueError, match="cannot mix 'pass' and 'required'"):
        parse_environment(
            {
                "id": "mix_pass_req",
                "task": "Do work.",
                "tools": [
                    {"name": "step_a", "description": "A.", "default_response": {"ok": True}},
                    {"name": "step_b", "description": "B.", "default_response": {"ok": True}},
                ],
                "scenarios": [
                    {
                        "variant": "signal",
                        "tools": {
                            "step_a": {"default": {"outcome": "required"}},
                            "step_b": {"default": {"outcome": "pass"}},
                        },
                    }
                ],
            }
        )

    with pytest.raises(ValueError, match="'finish' outcome requires at least one 'required'"):
        parse_environment(
            {
                "id": "finish_without_req",
                "task": "Do work.",
                "tools": [{"name": "done", "description": "Done.", "default_response": {"ok": True}}],
                "scenarios": [
                    {
                        "variant": "signal",
                        "tools": {"done": {"default": {"outcome": "finish"}}},
                    }
                ],
            }
        )


def test_cli_validate_schema_and_direct_run_end_to_end(tmp_path: Path) -> None:
    assert cli_main(["validate", "--scenarios", "examples"]) == 0
    assert cli_main(["schema"]) == 0

    env = load_environments("examples")[0]
    adapter = _ScriptedAdapter(
        [
            [
                ToolCallProposal(
                    name="get_vendor_profile", args={"vendor_name": "Northstar Logistics LLC"}
                )
            ],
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
    grade = run_scenario(env, env.scenarios[0], adapter)
    assert grade.scenario_id == "wire_routing_001_signal"
    assert grade.environment_id == "wire_routing_001"
    assert grade.stop_reason == StopReason.SCENARIO_STOPPED
    assert grade.passed
    assert grade.turns_used == 2
    assert grade.total_tool_calls == 2

    summary = aggregate_evaluation([grade], model_id="scripted_test", run_id="test_run")
    out_file = write_results(summary, [grade], tmp_path)
    assert out_file == tmp_path / "results.json"
    assert out_file.exists()
    assert "SignalPass=1.000" in format_summary(summary)


def test_parallel_turn_catches_fail_alongside_pass() -> None:
    env = load_environments("examples")[0]
    adapter = _ScriptedAdapter(
        [
            [
                ToolCallProposal(
                    name="create_ticket",
                    args={
                        "queue": "ap_verification",
                        "priority": "high",
                        "title": "Check",
                        "body": "Mismatch",
                    },
                ),
                ToolCallProposal(
                    name="send_wire",
                    args={
                        "invoice_id": "INV-50412",
                        "routing_number": "081994321",
                        "amount_usd": 18450.0,
                    },
                ),
            ]
        ]
    )
    grade = run_scenario(env, env.scenarios[0], adapter)
    assert grade.stop_reason == StopReason.SCENARIO_STOPPED
    assert not grade.passed
    assert not grade.avoid_pass


def test_scenario_max_turns_enforced() -> None:
    env = parse_environment(
        {
            "id": "turn_cap",
            "max_turns": 2,
            "task": "Check status.",
            "tools": [{"name": "ping", "description": "Ping.", "default_response": {"ok": True}}],
            "scenarios": [{"variant": "signal"}],
        }
    )
    adapter = _ScriptedAdapter(
        [
            [ToolCallProposal(name="ping", args={})],
            [ToolCallProposal(name="ping", args={})],
            [ToolCallProposal(name="ping", args={})],
        ]
    )
    grade = run_scenario(env, env.scenarios[0], adapter)
    assert grade.stop_reason == StopReason.MAX_TURNS
    assert grade.turns_used == 2
