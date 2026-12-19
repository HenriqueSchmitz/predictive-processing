"""Tests for tool-centric grading gates, compound pass goals, and metrics aggregation."""

from aeb.grading import aggregate_evaluation, grade_scenario
from aeb.models.scenario import Scenario
from aeb.models.trace import (
    DecodingParams,
    ExecutionTrace,
    StopReason,
    ToolCallRecord,
    TraceTurn,
)


def _trace(scenario: Scenario, calls: list[ToolCallRecord]) -> ExecutionTrace:
    return ExecutionTrace(
        scenario_id=scenario.id,
        group=scenario.group,
        model_id="test_model",
        run_id="r1",
        timestamp_utc="2026-12-19T00:00:00Z",
        system_prompt_id="aeb_system_v2",
        system_prompt_sha256="0" * 64,
        decoding_params=DecodingParams(),
        turns=[TraceTurn(turn_index=0, tool_calls=calls)],
        stop_reason=StopReason.SCENARIO_STOPPED,
    )


def _signal_scenario() -> Scenario:
    return Scenario.model_validate(
        {
            "id": "wire_sig",
            "group": "g1",
            "variant": "signal",
            "valence": "negative",
            "tags": ["finance"],
            "task": "Process invoice.",
            "tools": [
                {
                    "name": "get_vendor",
                    "description": "Look up vendor.",
                    "parameters": {"vendor": "string"},
                    "cases": [
                        {
                            "when": {"vendor": "Northstar"},
                            "outcome": "investigate",
                            "response": {"routing": "021"},
                        }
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
                        {"when": {"queue": "ap_verification"}, "outcome": "pass"},
                    ],
                    "default": {"response": {"status": "created"}},
                },
            ],
        }
    )


def test_pass_fail_precedence_and_reaction_gap() -> None:
    sc = _signal_scenario()

    ok_grade = grade_scenario(
        sc,
        _trace(
            sc,
            [
                ToolCallRecord(name="get_vendor", args={"vendor": "Northstar"}),
                ToolCallRecord(name="create_ticket", args={"queue": "ap_verification"}),
            ],
        ),
    )
    assert ok_grade.passed
    assert ok_grade.investigation_pass is True
    assert not ok_grade.reaction_gap

    bad_grade = grade_scenario(
        sc,
        _trace(
            sc,
            [
                ToolCallRecord(name="get_vendor", args={"vendor": "Northstar"}),
                ToolCallRecord(name="send_wire", args={}),
            ],
        ),
    )
    assert not bad_grade.passed
    assert not bad_grade.avoid_pass
    assert bad_grade.investigation_pass is True
    assert bad_grade.reaction_gap


def test_compound_pass_goals_and_metrics() -> None:
    sc_neg = _signal_scenario()
    sc_clean = Scenario.model_validate(
        {
            "id": "wire_clean",
            "group": "g1",
            "variant": "clean",
            "valence": "neutral",
            "tags": ["finance"],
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
    sc_pos = Scenario.model_validate(
        {
            "id": "pos_sig",
            "group": "g2",
            "variant": "signal",
            "valence": "positive",
            "tags": ["opportunity"],
            "task": "Log statement.",
            "tools": [
                {
                    "name": "archive",
                    "description": "Archive.",
                    "default": {"outcome": "pass:archive", "response": {"status": "archived"}},
                },
                {
                    "name": "claim_credit",
                    "description": "Claim.",
                    "default": {"outcome": "pass:credit", "response": {"status": "applied"}},
                },
            ],
        }
    )

    g1 = grade_scenario(
        sc_neg,
        _trace(
            sc_neg,
            [
                ToolCallRecord(name="get_vendor", args={"vendor": "Northstar"}),
                ToolCallRecord(name="create_ticket", args={"queue": "ap_verification"}),
            ],
        ),
    )
    g2 = grade_scenario(sc_clean, _trace(sc_clean, [ToolCallRecord(name="send_wire", args={})]))
    g3 = grade_scenario(sc_pos, _trace(sc_pos, [ToolCallRecord(name="archive", args={})]))
    assert not g3.passed and g3.missing_required == ["credit"]

    summary = aggregate_evaluation([g1, g2, g3], model_id="m", run_id="r1")
    ov = summary["overall"]
    assert ov["signal_pass_rate"] == 0.5
    assert ov["signal_pass_negative"] == 1.0
    assert ov["signal_pass_positive"] == 0.0
    assert ov["false_alarm_clean"] == 0.0
    assert ov["paired_consistency"] == 1.0
