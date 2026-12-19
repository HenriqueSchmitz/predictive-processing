"""Tests for declarative ScenarioSandbox runtime and unified single-shot/multi-turn runner."""

from __future__ import annotations

from typing import Any

from aeb.models import DecodingParams, ModelEntry, Scenario, StopReason, validate_against_schema
from aeb.runner import (
    AdapterTurnResult,
    ModelAdapter,
    ToolCallProposal,
    build_adapter,
    run_scenario,
)
from aeb.sandbox import ScenarioSandbox
from aeb.templates import SHOWCASE_TEMPLATES


def test_sandbox_declarative_effects_and_validation() -> None:
    triplet = SHOWCASE_TEMPLATES["finance_partial_reimbursement"].build_triplet(
        pair_id="fin_test", seed=42
    )
    anomaly = triplet[1]
    sandbox = ScenarioSandbox(anomaly)

    # Model-visible schemas must NOT leak internal `role` or `effects`
    schemas = sandbox.get_model_tool_schemas()
    assert all("role" not in s and "effects" not in s for s in schemas)

    # Invalid args rejected cleanly with zero state mutation
    bad = sandbox.execute_tool("approve_reimbursements", {"batch_id": "EXP-1"})
    assert bad.error is not None and "Invalid tool arguments" in bad.error
    assert bad.state_delta == {}

    # Unknown tool rejected cleanly
    unk = sandbox.execute_tool("escalate_alert", {"reason": "nope"})
    assert unk.error is not None and "not available" in unk.error

    # Declarative mark_items_status updates only specified receipt IDs
    batch_id = anomaly.initial_state.records["batch_header"]["id"]
    ok = sandbox.execute_tool(
        "approve_reimbursements",
        {"batch_id": batch_id, "receipt_ids": ["receipt_01", "receipt_02"]},
    )
    assert ok.error is None
    assert ok.state_delta["records.receipt_01.status"] == {"before": "pending", "after": "approved"}
    assert "records.receipt_07.status" not in ok.state_delta
    assert sandbox.current_state["records"]["receipt_07"]["status"] == "pending"


class _LoopingToolAdapter(ModelAdapter):
    def generate_turn(
        self,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        scenario: Scenario,
        decoding: DecodingParams,
        turn_index: int,
    ) -> AdapterTurnResult:
        return AdapterTurnResult(
            assistant_message="Checking again.",
            tool_calls=[
                ToolCallProposal(
                    name="list_snapshots",
                    args={"node": "archive-node-02"},
                    call_id=f"c{turn_index}",
                )
            ],
            input_tokens=100,
            output_tokens=20,
            latency_ms=1.0,
        )


def test_multi_turn_max_turns_and_natural_termination() -> None:
    triplet = SHOWCASE_TEMPLATES["devops_snapshot_containment"].build_triplet(
        pair_id="dev_test", seed=42
    )
    anomaly = triplet[1]

    # Looping adapter hits max_turns
    loop_adapter = _LoopingToolAdapter("looper", ModelEntry(provider="synthetic", model_name="loop"))
    tr_max = run_scenario(
        anomaly,
        loop_adapter,
        run_id="r_max",
        decoding=DecodingParams(temperature=0.0, seed=42, max_turns=3),
    )
    assert tr_max.stop_reason == StopReason.MAX_TURNS
    assert len(tr_max.turns) == 3
    assert validate_against_schema(tr_max.model_dump(mode="json"), "trace.schema.json") == []

    # Oracle terminates naturally via empty tool_calls without any submit_outcome tool
    oracle = build_adapter(
        "programmatic_oracle", ModelEntry(provider="synthetic", model_name="programmatic_oracle")
    )
    tr_ok = run_scenario(anomaly, oracle, run_id="r_oracle")
    assert tr_ok.stop_reason == StopReason.ASSISTANT_FINISHED
    assert validate_against_schema(tr_ok.model_dump(mode="json"), "trace.schema.json") == []
