"""Unified tool-calling execution engine returning deterministic grades directly."""

from __future__ import annotations

import json
from typing import Any

from aeb.grading import ScenarioGrade, StopReason, grade_sandbox
from aeb.models.config import DecodingConfig
from aeb.models.scenario import Scenario
from aeb.runner.adapters import ModelAdapter, estimate_cost_usd
from aeb.runner.prompts import load_system_prompt, render_scenario_user_prompt
from aeb.sandbox import ScenarioSandbox


def run_scenario(
    scenario: Scenario,
    adapter: ModelAdapter,
    decoding: DecodingConfig | None = None,
) -> ScenarioGrade:
    """Execute one Scenario and return its deterministic ScenarioGrade directly."""
    dec = decoding or DecodingConfig()
    system_prompt = load_system_prompt()
    user_prompt = render_scenario_user_prompt(scenario)
    sandbox = ScenarioSandbox(scenario)
    tool_schemas = sandbox.get_model_tool_schemas()

    messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
    turns_used = 0
    total_in = 0
    total_out = 0
    total_ms = 0.0
    stop_reason = StopReason.MAX_TURNS
    error_detail: str | None = None

    for turn_index in range(scenario.max_turns):
        try:
            res = adapter.generate_turn(
                system_prompt=system_prompt,
                messages=messages,
                tools=tool_schemas,
                decoding=dec,
                turn_index=turn_index,
            )
        except Exception as exc:
            stop_reason = StopReason.PROVIDER_ERROR
            error_detail = str(exc)
            break

        turns_used += 1
        total_in += res.input_tokens
        total_out += res.output_tokens
        total_ms += res.latency_ms

        assistant_tool_calls: list[dict[str, Any]] = []
        tool_messages: list[dict[str, Any]] = []

        for idx, proposal in enumerate(res.tool_calls):
            call_id = proposal.call_id or f"call_{turn_index}_{idx}"
            out = sandbox.execute_tool(proposal.name, proposal.args)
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
            assistant_tool_calls.append(tc_entry)

            tool_payload = {"error": out.error} if out.error else out.result
            tool_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": proposal.name,
                    "content": json.dumps(tool_payload, sort_keys=True),
                }
            )
            if sandbox.stopped:
                break

        if sandbox.stopped:
            stop_reason = StopReason.SCENARIO_STOPPED
            break
        if not assistant_tool_calls or scenario.max_turns == 1:
            stop_reason = StopReason.ASSISTANT_FINISHED
            break

        messages.append(
            {
                "role": "assistant",
                "content": res.assistant_message,
                "tool_calls": assistant_tool_calls,
            }
        )
        messages.extend(tool_messages)

    return grade_sandbox(
        sandbox,
        stop_reason=stop_reason,
        turns_used=turns_used,
        input_tokens=total_in,
        output_tokens=total_out,
        latency_ms=round(total_ms, 3),
        estimated_cost_usd=round(estimate_cost_usd(adapter.entry, total_in, total_out), 8),
        error_detail=error_detail,
    )
