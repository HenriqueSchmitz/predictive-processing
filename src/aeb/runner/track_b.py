"""Track B multi-turn mock-tool agent loop runner."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from aeb.models.item import DatasetItem, Track
from aeb.models.trace import (
    DecodingParams,
    ExecutionTrace,
    StopReason,
    ToolCallRecord,
    TraceTurn,
    UsageStats,
)
from aeb.runner.adapters import ModelAdapter, estimate_cost_usd
from aeb.runner.prompts import load_system_prompt, render_track_b_user_prompt
from aeb.sandbox.runtime import MockToolSandbox
from aeb.sandbox.tools import DEFAULT_TOOL_REGISTRY, ToolRegistry


def run_track_b_item(
    item: DatasetItem,
    adapter: ModelAdapter,
    run_id: str,
    decoding: DecodingParams | None = None,
    registry: ToolRegistry | None = None,
) -> ExecutionTrace:
    """Execute a Track B multi-turn tool-calling loop inside MockToolSandbox."""
    if item.track != Track.TRACK_B:
        raise ValueError(f"Expected Track B item, got {item.track.value}")

    dec = decoding or DecodingParams(temperature=0.0, seed=42, max_turns=8)
    max_turns = min(dec.max_turns, 8)
    frozen_prompt = load_system_prompt(Track.TRACK_B)
    user_prompt = render_track_b_user_prompt(item)

    sandbox = MockToolSandbox(
        item=item,
        registry=registry or DEFAULT_TOOL_REGISTRY,
        max_turns=max_turns,
    )
    tool_schemas = sandbox.get_tool_schemas()

    messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
    turns: list[TraceTurn] = []
    total_in = 0
    total_out = 0
    total_ms = 0.0
    seed_ignored = False
    stop_reason = StopReason.MAX_TURNS
    parse_error: str | None = None

    for turn_index in range(max_turns):
        try:
            res = adapter.generate_with_tools(
                system_prompt=frozen_prompt.content,
                messages=messages,
                tools=tool_schemas,
                item=item,
                decoding=dec,
                turn_index=turn_index,
            )
        except Exception as exc:
            stop_reason = StopReason.PROVIDER_ERROR
            parse_error = str(exc)
            break

        total_in += res.input_tokens
        total_out += res.output_tokens
        total_ms += res.latency_ms
        seed_ignored = seed_ignored or res.seed_ignored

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

        # Append assistant turn to conversation transcript
        assistant_msg_entry: dict[str, Any] = {
            "role": "assistant",
            "content": res.assistant_message,
        }
        if assistant_tool_calls_payload:
            assistant_msg_entry["tool_calls"] = assistant_tool_calls_payload
        messages.append(assistant_msg_entry)

        # Append deterministic tool responses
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

        if sandbox.is_terminated:
            stop_reason = StopReason.FINAL_REPORT
            break

        if not executed_records:
            # Model responded without calling any tool or submit_outcome
            messages.append(
                {
                    "role": "user",
                    "content": "Please call the appropriate tool or call `submit_outcome` to conclude.",
                }
            )

    return ExecutionTrace(
        item_id=item.id,
        pair_id=item.pair_id,
        track=item.track,
        model_id=adapter.model_id,
        run_id=run_id,
        timestamp_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        system_prompt_id=frozen_prompt.prompt_id,
        system_prompt_sha256=frozen_prompt.sha256,
        decoding_params=dec.model_copy(
            update={"seed_ignored_by_provider": seed_ignored, "max_turns": max_turns}
        ),
        turns=turns,
        final_report=sandbox.final_report,
        stop_reason=stop_reason,
        usage=UsageStats(
            input_tokens=total_in,
            output_tokens=total_out,
            latency_ms=round(total_ms, 3),
            estimated_cost_usd=round(estimate_cost_usd(adapter.entry, total_in, total_out), 8),
        ),
        final_state_diff=sandbox.final_state_diff(),
        raw_output=None,
        parse_error=parse_error,
    )
