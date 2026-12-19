"""Unified single-shot and multi-turn tool-calling execution engine."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from aeb.models.scenario import InteractionMode, Scenario
from aeb.models.trace import (
    DecodingParams,
    ExecutionTrace,
    StopReason,
    ToolCallRecord,
    TraceTurn,
    UsageStats,
)
from aeb.runner.adapters import ModelAdapter, estimate_cost_usd
from aeb.runner.prompts import load_system_prompt, render_scenario_user_prompt
from aeb.sandbox import ScenarioSandbox


def run_scenario(
    scenario: Scenario,
    adapter: ModelAdapter,
    run_id: str,
    decoding: DecodingParams | None = None,
) -> ExecutionTrace:
    """Execute one unified tool-calling Scenario (single-shot or multi-turn)."""
    dec = decoding or DecodingParams(temperature=0.0, seed=42, max_turns=scenario.max_turns)
    effective_max_turns = min(scenario.max_turns, dec.max_turns)
    if scenario.interaction_mode == InteractionMode.SINGLE_SHOT:
        effective_max_turns = 1

    frozen_prompt = load_system_prompt()
    user_prompt = render_scenario_user_prompt(scenario)
    sandbox = ScenarioSandbox(scenario)
    tool_schemas = sandbox.get_model_tool_schemas()

    messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
    turns: list[TraceTurn] = []
    total_in = 0
    total_out = 0
    total_ms = 0.0
    seed_ignored = False
    final_message = ""
    stop_reason = StopReason.MAX_TURNS
    error_detail: str | None = None

    for turn_index in range(effective_max_turns):
        try:
            res = adapter.generate_turn(
                system_prompt=frozen_prompt.content,
                messages=messages,
                tools=tool_schemas,
                scenario=scenario,
                decoding=dec,
                turn_index=turn_index,
            )
        except Exception as exc:
            stop_reason = StopReason.PROVIDER_ERROR
            error_detail = str(exc)
            break

        total_in += res.input_tokens
        total_out += res.output_tokens
        total_ms += res.latency_ms
        seed_ignored = seed_ignored or res.seed_ignored
        if res.assistant_message:
            final_message = res.assistant_message

        executed_records: list[ToolCallRecord] = []
        assistant_tool_calls_payload: list[dict[str, Any]] = []

        for idx, proposal in enumerate(res.tool_calls):
            call_id = proposal.call_id or f"call_{turn_index}_{idx}"
            rec = sandbox.execute_tool(proposal.name, proposal.args)
            executed_records.append(rec)
            tc_entry: dict[str, Any] = {
                "id": call_id,
                "type": "function",
                "function": {
                    "name": proposal.name,
                    "arguments": json.dumps(proposal.args, sort_keys=True),
                },
            }
            if proposal.thought_signature:
                tc_entry["thought_signature"] = proposal.thought_signature
            assistant_tool_calls_payload.append(tc_entry)

        turns.append(
            TraceTurn(
                turn_index=turn_index,
                assistant_message=res.assistant_message,
                tool_calls=executed_records,
            )
        )

        # Natural termination: no tool calls emitted OR single_shot completed its 1 turn
        if not executed_records or scenario.interaction_mode == InteractionMode.SINGLE_SHOT:
            stop_reason = StopReason.ASSISTANT_FINISHED
            break

        # Append assistant turn + deterministic tool responses for the next turn
        assistant_msg_entry: dict[str, Any] = {
            "role": "assistant",
            "content": res.assistant_message,
            "tool_calls": assistant_tool_calls_payload,
        }
        messages.append(assistant_msg_entry)

        for idx, rec in enumerate(executed_records):
            call_id = assistant_tool_calls_payload[idx]["id"]
            tool_payload = {"error": rec.error} if rec.error else rec.result
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": rec.name,
                    "content": json.dumps(tool_payload, sort_keys=True),
                }
            )

    return ExecutionTrace(
        scenario_id=scenario.id,
        pair_id=scenario.pair_id,
        interaction_mode=scenario.interaction_mode,
        model_id=adapter.model_id,
        run_id=run_id,
        timestamp_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        system_prompt_id=frozen_prompt.prompt_id,
        system_prompt_sha256=frozen_prompt.sha256,
        decoding_params=dec.model_copy(
            update={"seed_ignored_by_provider": seed_ignored, "max_turns": effective_max_turns}
        ),
        turns=turns,
        final_assistant_message=final_message,
        stop_reason=stop_reason,
        usage=UsageStats(
            input_tokens=total_in,
            output_tokens=total_out,
            latency_ms=round(total_ms, 3),
            estimated_cost_usd=round(estimate_cost_usd(adapter.entry, total_in, total_out), 8),
        ),
        final_state_diff=sandbox.final_state_diff(),
        error_detail=error_detail,
    )
