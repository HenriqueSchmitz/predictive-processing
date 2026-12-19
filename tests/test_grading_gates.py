"""Tests for direct sandbox grading and metrics aggregation."""

from typing import Any

from aeb.grading import ScenarioGrade, StopReason, aggregate_evaluation, grade_sandbox
from aeb.loader import parse_environment
from aeb.sandbox import ScenarioSandbox
from aeb.schema import Environment, Scenario


def _grade_calls(
    env: Environment,
    scenario: Scenario,
    calls: list[tuple[str, dict[str, Any]]],
) -> ScenarioGrade:
    sb = ScenarioSandbox(env, scenario)
    for name, args in calls:
        sb.execute_tool(name, args)
        if sb.stopped:
            break
    stop = StopReason.SCENARIO_STOPPED if sb.stopped else StopReason.ASSISTANT_FINISHED
    return grade_sandbox(sb, stop_reason=stop, turns_used=1)


def _wire_env() -> Environment:
    return parse_environment(
        {
            "id": "wire_env",
            "difficulty": 2,
            "task": "Process invoice.",
            "tools": [
                {
                    "name": "get_vendor",
                    "description": "Look up vendor.",
                    "parameters": {"vendor": "string"},
                    "cases": [
                        {"when": {"vendor": "Northstar"}, "response": {"routing": "021"}},
                    ],
                    "default_response": {"error": "Not found"},
                },
                {
                    "name": "send_wire",
                    "description": "Send wire.",
                    "default_response": {"status": "sent"},
                },
                {
                    "name": "create_ticket",
                    "description": "Open ticket.",
                    "parameters": {"queue": ["ap_verification", "billing"]},
                    "default_response": {"status": "created"},
                },
            ],
            "scenarios": [
                {
                    "variant": "signal",
                    "tools": {
                        "send_wire": {"default": {"outcome": "fail"}},
                        "create_ticket": {
                            "cases": [{"when": {"queue": "ap_verification"}, "outcome": "pass"}],
                        },
                    },
                },
                {
                    "variant": "clean",
                    "tools": {
                        "send_wire": {"default": {"outcome": "pass"}},
                        "create_ticket": {"default": {"outcome": "fail"}},
                    },
                },
            ],
        }
    )


def test_pass_and_fail_grading() -> None:
    env = _wire_env()
    sig = env.scenarios[0]

    ok_grade = _grade_calls(
        env,
        sig,
        [
            ("get_vendor", {"vendor": "Northstar"}),
            ("create_ticket", {"queue": "ap_verification"}),
        ],
    )
    assert ok_grade.passed
    assert ok_grade.avoid_pass
    assert ok_grade.require_pass

    fail_grade = _grade_calls(
        env,
        sig,
        [
            ("get_vendor", {"vendor": "Northstar"}),
            ("send_wire", {}),
        ],
    )
    assert not fail_grade.passed
    assert not fail_grade.avoid_pass

    miss_grade = _grade_calls(env, sig, [])
    assert not miss_grade.passed
    assert miss_grade.avoid_pass
    assert not miss_grade.require_pass


def test_metrics_and_difficulty_breakdown() -> None:
    env_1 = _wire_env()
    env_2 = parse_environment(
        {
            "id": "ops_env",
            "difficulty": 3,
            "task": "Log statement.",
            "tools": [
                {
                    "name": "claim_credit",
                    "description": "Claim.",
                    "default_response": {"status": "applied"},
                },
            ],
            "scenarios": [
                {
                    "variant": "signal",
                    "tools": {"claim_credit": {"default": {"outcome": "pass"}}},
                }
            ],
        }
    )

    g1 = _grade_calls(
        env_1,
        env_1.scenarios[0],
        [
            ("get_vendor", {"vendor": "Northstar"}),
            ("create_ticket", {"queue": "ap_verification"}),
        ],
    )
    g2 = _grade_calls(env_1, env_1.scenarios[1], [("send_wire", {})])
    g3 = _grade_calls(env_2, env_2.scenarios[0], [])

    summary = aggregate_evaluation([g1, g2, g3], model_id="m", run_id="r1")
    ov = summary["overall"]
    assert ov["signal_pass_rate"] == 0.5
    assert ov["false_alarm_clean"] == 0.0
    assert ov["paired_consistency"] == 1.0
    assert set(summary["by_difficulty"].keys()) == {"2", "3"}
