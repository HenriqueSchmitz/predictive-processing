"""Tests for ScenarioSandbox parameter shorthands, mandatory defaults, and pass/fail interruption."""

import pytest
from pydantic import ValidationError

from aeb.models.scenario import Scenario, ToolSpec
from aeb.sandbox import ScenarioSandbox


def _make_scenario() -> Scenario:
    return Scenario.model_validate(
        {
            "id": "sb_test",
            "task": "Check status and file ticket.",
            "tools": [
                {
                    "name": "lookup_service",
                    "description": "Look up service health.",
                    "parameters": {
                        "service": "string",
                        "verbose": {"type": "boolean", "optional": True},
                    },
                    "cases": [
                        {"when": {"service": "billing"}, "response": {"healthy": False}},
                    ],
                    "default": {"response": {"error": "Service not found"}},
                },
                {
                    "name": "send_wire",
                    "description": "Send wire.",
                    "default": {"outcome": "fail", "response": {"status": "sent"}},
                },
                {
                    "name": "create_ticket",
                    "description": "Create a ticket.",
                    "parameters": {
                        "queue": ["ap_verification", "billing", "general"],
                        "priority": {"enum": ["low", "normal", "high"], "optional": True},
                    },
                    "cases": [
                        {"when": {"queue": "ap_verification"}, "outcome": "pass"},
                    ],
                    "default": {"response": {"created": True}},
                },
            ],
        }
    )


def test_default_response_is_mandatory() -> None:
    with pytest.raises(ValidationError):
        ToolSpec.model_validate({"name": "ping", "description": "Ping."})
    with pytest.raises(ValidationError):
        ToolSpec.model_validate(
            {"name": "ping", "description": "Ping.", "default": {"response": None}}
        )


def test_enum_and_type_shorthand_validation() -> None:
    sc = _make_scenario()
    sb = ScenarioSandbox(sc)
    schemas = sb.get_model_tool_schemas()

    lookup_schema = schemas[0]["parameters"]
    assert lookup_schema["required"] == ["service"]
    assert lookup_schema["additionalProperties"] is False
    assert "cases" not in schemas[0] and "default" not in schemas[0]

    ticket_schema = schemas[2]["parameters"]
    assert ticket_schema["properties"]["queue"] == {
        "type": "string",
        "enum": ["ap_verification", "billing", "general"],
    }
    assert ticket_schema["required"] == ["queue"]
    assert ticket_schema["properties"]["priority"] == {
        "type": "string",
        "enum": ["low", "normal", "high"],
    }

    bad_enum = sb.execute_tool("create_ticket", {"queue": "invalid_queue"})
    assert bad_enum.error is not None and "queue" in bad_enum.error
    assert not sb.stopped


def test_pass_and_fail_interrupt_immediately() -> None:
    sc = _make_scenario()

    # Pass interrupts immediately and inherits default response when case omits response
    sb_pass = ScenarioSandbox(sc)
    r1 = sb_pass.execute_tool("lookup_service", {"service": "billing"})
    assert r1.result == {"healthy": False} and not sb_pass.stopped
    r2 = sb_pass.execute_tool("lookup_service", {"service": "unknown"})
    assert r2.result == {"error": "Service not found"} and not sb_pass.stopped
    r3 = sb_pass.execute_tool("create_ticket", {"queue": "ap_verification"})
    assert r3.result == {"created": True} and sb_pass.stopped

    # Fail interrupts immediately
    sb_fail = ScenarioSandbox(sc)
    r_fail = sb_fail.execute_tool("send_wire", {})
    assert r_fail.result == {"status": "sent"} and sb_fail.stopped


def test_compound_pass_goals_interrupt_only_when_all_met() -> None:
    sc = Scenario.model_validate(
        {
            "id": "compound_stop",
            "task": "Archive and claim.",
            "tools": [
                {
                    "name": "archive",
                    "description": "Archive.",
                    "default": {"outcome": "pass:archive", "response": {"ok": True}},
                },
                {
                    "name": "claim",
                    "description": "Claim.",
                    "default": {"outcome": "pass:claim", "response": {"ok": True}},
                },
            ],
        }
    )
    sb = ScenarioSandbox(sc)
    sb.execute_tool("archive", {})
    assert not sb.stopped
    sb.execute_tool("claim", {})
    assert sb.stopped
