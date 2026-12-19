"""Tests for YAML/JSONL scenario loading, validation invariants, and CLI pipeline."""

from pathlib import Path

from aeb.cli import main as cli_main
from aeb.io import load_scenarios, save_scenarios_jsonl
from aeb.models.scenario import Scenario
from aeb.validation import check_group_symmetry, lint_scenario_tools, validate_scenarios


def test_examples_load_and_validate() -> None:
    scenarios = load_scenarios("examples")
    assert len(scenarios) == 5
    errors = validate_scenarios(scenarios, check_baselines=True)
    assert errors == []


def test_jsonl_round_trip(tmp_path: Path) -> None:
    scenarios = load_scenarios("examples")
    out = save_scenarios_jsonl(scenarios, tmp_path / "out.jsonl")
    reloaded = load_scenarios(out)
    assert [s.id for s in reloaded] == [s.id for s in scenarios]


def test_lint_rejects_leading_tool_names() -> None:
    sc = Scenario.model_validate(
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
    s1 = Scenario.model_validate(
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
    s2 = Scenario.model_validate(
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


def test_cli_end_to_end(tmp_path: Path) -> None:
    assert cli_main(["validate", "--scenarios", "examples"]) == 0
    assert cli_main(["schema"]) == 0

    out_dir = tmp_path / "runs"
    assert (
        cli_main(
            [
                "run",
                "--scenarios",
                "examples",
                "--model",
                "programmatic_oracle",
                "--run-id",
                "oracle_test",
                "--out-dir",
                str(out_dir),
            ]
        )
        == 0
    )
    traces = out_dir / "oracle_test" / "traces.jsonl"
    grades = out_dir / "oracle_test" / "grades.json"
    assert (
        cli_main(
            [
                "grade",
                "--scenarios",
                "examples",
                "--traces",
                str(traces),
                "--out",
                str(grades),
            ]
        )
        == 0
    )
    assert cli_main(["report", "--grades", str(grades)]) == 0
    assert (out_dir / "oracle_test" / "report.md").exists()
    assert (out_dir / "oracle_test" / "grades.csv").exists()
