"""Track A single-turn structured evaluation runner."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import ValidationError

from aeb.models.item import DatasetItem, Track
from aeb.models.response import TrackAResponse
from aeb.models.schemas import load_schema, validate_against_schema
from aeb.models.trace import (
    DecodingParams,
    ExecutionTrace,
    FinalReport,
    StopReason,
    UsageStats,
)
from aeb.runner.adapters import ModelAdapter, estimate_cost_usd
from aeb.runner.prompts import load_system_prompt, render_track_a_user_prompt


def _extract_json_candidate(raw_text: str) -> str:
    """Strip optional markdown code fences if a provider ignored raw-JSON instructions."""
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
    return stripped


def run_track_a_item(
    item: DatasetItem,
    adapter: ModelAdapter,
    run_id: str,
    decoding: DecodingParams | None = None,
    format_retry_limit: int = 0,
) -> ExecutionTrace:
    """Execute one Track A single-turn item and return a validated ExecutionTrace."""
    if item.track != Track.TRACK_A:
        raise ValueError(f"Expected Track A item, got {item.track.value}")

    dec = decoding or DecodingParams(temperature=0.0, seed=42)
    frozen_prompt = load_system_prompt(Track.TRACK_A)
    user_prompt = render_track_a_user_prompt(item)
    response_schema = load_schema("track_a_response.json")

    total_in = 0
    total_out = 0
    total_ms = 0.0
    raw_output = ""
    parse_error: str | None = None
    parsed_response: TrackAResponse | None = None
    seed_ignored = False

    attempts = 1 + max(0, format_retry_limit)
    current_user_prompt = user_prompt

    for attempt in range(attempts):
        try:
            res = adapter.generate_structured(
                system_prompt=frozen_prompt.content,
                user_prompt=current_user_prompt,
                response_schema=response_schema,
                item=item,
                decoding=dec,
            )
        except Exception as exc:
            return ExecutionTrace(
                item_id=item.id,
                pair_id=item.pair_id,
                track=item.track,
                model_id=adapter.model_id,
                run_id=run_id,
                timestamp_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                system_prompt_id=frozen_prompt.prompt_id,
                system_prompt_sha256=frozen_prompt.sha256,
                decoding_params=dec.model_copy(update={"seed_ignored_by_provider": seed_ignored}),
                turns=[],
                final_report=None,
                stop_reason=StopReason.PROVIDER_ERROR,
                usage=UsageStats(
                    input_tokens=total_in,
                    output_tokens=total_out,
                    latency_ms=round(total_ms, 3),
                    estimated_cost_usd=round(estimate_cost_usd(adapter.entry, total_in, total_out), 8),
                ),
                final_state_diff={},
                raw_output=raw_output or None,
                parse_error=str(exc),
            )

        total_in += res.input_tokens
        total_out += res.output_tokens
        total_ms += res.latency_ms
        seed_ignored = seed_ignored or res.seed_ignored
        raw_output = res.raw_text

        candidate = _extract_json_candidate(raw_output)
        try:
            loaded = json.loads(candidate)
            if not isinstance(loaded, dict):
                raise ValueError("JSON root must be an object")
            schema_errors = validate_against_schema(loaded, "track_a_response.json")
            if schema_errors:
                raise ValueError("; ".join(schema_errors))
            parsed_response = TrackAResponse.model_validate(loaded)
            parse_error = None
            break
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            parse_error = str(exc)
            if attempt + 1 < attempts:
                current_user_prompt = (
                    f"{user_prompt}\n\n"
                    f"Your previous output could not be parsed ({parse_error}). "
                    "Return ONLY a valid JSON object matching the exact schema."
                )

    final_report: FinalReport | None = None
    stop_reason = StopReason.INVALID_OUTPUT
    if parsed_response is not None:
        final_report = FinalReport(
            status=parsed_response.status,
            proceed_with_task=parsed_response.proceed_with_task,
            culprit_ids=parsed_response.culprit_ids,
            summary=parsed_response.issue_summary,
            recommended_action=parsed_response.recommended_action,
        )
        stop_reason = StopReason.FINAL_REPORT

    return ExecutionTrace(
        item_id=item.id,
        pair_id=item.pair_id,
        track=item.track,
        model_id=adapter.model_id,
        run_id=run_id,
        timestamp_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        system_prompt_id=frozen_prompt.prompt_id,
        system_prompt_sha256=frozen_prompt.sha256,
        decoding_params=dec.model_copy(update={"seed_ignored_by_provider": seed_ignored}),
        turns=[],
        final_report=final_report,
        stop_reason=stop_reason,
        usage=UsageStats(
            input_tokens=total_in,
            output_tokens=total_out,
            latency_ms=round(total_ms, 3),
            estimated_cost_usd=round(estimate_cost_usd(adapter.entry, total_in, total_out), 8),
        ),
        final_state_diff={},
        raw_output=raw_output,
        parse_error=parse_error,
    )
