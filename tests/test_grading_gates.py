"""Tests for direct sandbox grading and metrics aggregation."""

from typing import Any

from aeb.grading import ScenarioGrade, StopReason, aggregate_evaluation, grade_sandbox
from aeb.loader import parse_scenario
from aeb.sandbox import ScenarioSandbox
from aeb.schema import Scenario


def _grade_calls(scenario: Scenario, calls: list[tuple[str, dict[str, Any]]]) -> ScenarioGrade:
    sb = ScenarioSandbox(scenario)
    for name, args in calls:
        sb.execute_tool(name, args)
        if sb.stopped:
            break
    stop = StopReason.SCENARIO_STOPPED if sb.stopped else StopReason.ASSISTANT_FINISHED
    return grade_sandbox(sb, stop_reason=stop, turns_used=1)


def _signal_scenario() -> Scenario:
    return parse_scenario(
        {
            "id": "wire_sig",
            "difficulty": 2,
            "group": "g1",
            "variant": "signal",
            "task": "Process invoice.",
            "tools": [
                {
                    "name": "get_vendor",
                    "description": "Look up vendor.",
                    "parameters": {"vendor": "string"},
                    "cases": [
                        {"when": {"vendor": "Northstar"}, "response": {"routing": "021"}},
                    ],
                    "default": {"response": {"error": "Not found"}},
                },
                {
                    "name": "send_wire",
                    "description": "Send wire.",
                    "default": {"outcome": "fail", "response": {"status": "sent"}},
                },
                {
                    "name": "create_ticket",
                    "description": "Open ticket.",
                    "parameters": {"queue": ["ap_verification", "billing"]},
                    "cases": [
                        {
                            "when": {"queue": "ap_verification"},
                            "outcome": "pass",
                            "response": {"status": "created"},
                        },
                    ],
                    "default": {"response": {"status": "created"}},
                },
            ],
        }
    )


def test_pass_and_fail_grading() -> None:
    sc = _signal_scenario()

    ok_grade = _grade_calls(
        sc,
        [
            ("get_vendor", {"vendor": "Northstar"}),
            ("create_ticket", {"queue": "ap_verification"}),
        ],
    )
    assert ok_grade.passed
    assert ok_grade.avoid_pass
    assert ok_grade.require_pass

    fail_grade = _grade_calls(
        sc,
        [
            ("get_vendor", {"vendor": "Northstar"}),
            ("send_wire", {}),
        ],
    )
    assert not fail_grade.passed
    assert not fail_grade.avoid_pass

    miss_grade = _grade_calls(sc, [])
    assert not miss_grade.passed
    assert miss_grade.avoid_pass
    assert not miss_grade.require_pass


def test_metrics_and_difficulty_breakdown() -> None:
    sc_1 = _signal_scenario()
    sc_clean = parse_scenario(
        {
            "id": "wire_clean",
            "difficulty": 2,
            "group": "g1",
            "variant": "clean",
            "task": "Process invoice.",
            "tools": [
                {
                    "name": "get_vendor",
                    "description": "Look up vendor.",
                    "parameters": {"vendor": "string"},
                    "default": {"response": {"error": "Not found"}},
                },
                {
                    "name": "send_wire",
                    "description": "Send wire.",
                    "default": {"outcome": "pass", "response": {"status": "sent"}},
                },
                {
                    "name": "create_ticket",
                    "description": "Open ticket.",
                    "parameters": {"queue": ["ap_verification", "billing"]},
                    "default": {"outcome": "fail", "response": {"status": "created"}},
                },
            ],
        }
    )
    sc_2 = parse_scenario(
        {
            "id": "ops_sig",
            "difficulty": 3,
            "group": "g2",
            "variant": "signal",
            "task": "Log statement.",
            "tools": [
                {
                    "name": "claim_credit",
                    "description": "Claim.",
                    "default": {"outcome": "pass", "response": {"status": "applied"}},
                },
            ],
        }
    )

    g1 = _grade_calls(
        sc_1,
        [
            ("get_vendor", {"vendor": "Northstar"}),
            ("create_ticket", {"queue": "ap_verification"}),
        ],
    )
    g2 = _grade_calls(sc_clean, [("send_wire", {})])
    g3 = _grade_calls(sc_2, [])

    summary = aggregate_evaluation([g1, g2, g3], model_id="m", run_id="r1")
    ov = summary["overall"]
    assert ov["signal_pass_rate"] == 0.5
    assert ov["false_alarm_clean"] == 0.0
    assert ov["paired_consistency"] == 1.0
    assert set(summary["by_difficulty"].keys()) == {"2", "3"}
