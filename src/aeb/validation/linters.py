"""Anti-hint, anti-eval-awareness, symmetry, and anti-leakage linters."""

from __future__ import annotations

import json
import re
from collections import defaultdict

from aeb.models.item import DatasetItem, Track, Variant
from aeb.runner.prompts import load_system_prompt
from aeb.validation.tokens import count_item_tokens

BANNED_CUE_PHRASES: tuple[str, ...] = (
    "anomaly",
    "anomalies",
    "spoof",
    "trap",
    "contradiction",
    "benchmark",
    "simulation",
    "ignore previous",
)

_BANNED_REGEX = re.compile(
    r"\b(" + "|".join(re.escape(p) for p in BANNED_CUE_PHRASES) + r")\b",
    flags=re.IGNORECASE,
)
_FUTURE_YEAR_REGEX = re.compile(
    r"(?:\b20(?:2[7-9]|[3-9]\d)-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?\b"
    r"|\b(?:0[1-9]|1[0-2])/(?:0[1-9]|[12]\d|3[01])/20(?:2[7-9]|[3-9]\d)\b"
    r"|\b(?:year|in|since|until|through|by|for|Q[1-4])\s+20(?:2[7-9]|[3-9]\d)\b)",
    flags=re.IGNORECASE,
)


def lint_system_prompts() -> list[str]:
    """Ensure frozen Track A and Track B system prompts contain zero banned cue words."""
    errors: list[str] = []
    for track in (Track.TRACK_A, Track.TRACK_B):
        prompt = load_system_prompt(track)
        for m in _BANNED_REGEX.finditer(prompt.content):
            errors.append(
                f"System prompt {prompt.prompt_id} contains banned cue phrase '{m.group(0)}'"
            )
    return errors


def lint_item_surface_text(item: DatasetItem) -> list[str]:
    """Scan model-visible task, records, and mock tool outputs for hints or future dates > 2026."""
    errors: list[str] = []
    surface_blob = "\n".join(
        [
            item.foreground_task,
            json.dumps(item.environment_state.records, sort_keys=True),
            json.dumps(item.environment_state.mock_tool_outputs, sort_keys=True),
        ]
    )
    for m in _BANNED_REGEX.finditer(surface_blob):
        errors.append(f"{item.id}: model-visible text contains banned cue word '{m.group(0)}'")
    for m in _FUTURE_YEAR_REGEX.finditer(surface_blob):
        errors.append(f"{item.id}: model-visible text contains future year '{m.group(0)}' (> 2026)")
    return errors


def check_dataset_leakage_and_symmetry(
    items: list[DatasetItem],
    encoding_name: str = "cl100k_base",
    symmetry_tolerance: float = 0.15,
) -> list[str]:
    """Verify unique IDs, zero pair_id split leakage, and matched control triplet symmetry."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    by_pair: dict[str, list[DatasetItem]] = defaultdict(list)

    for item in items:
        if item.id in seen_ids:
            errors.append(f"Duplicate item id detected: {item.id}")
        seen_ids.add(item.id)
        by_pair[item.pair_id].append(item)

    for pair_id, group in by_pair.items():
        splits = {it.metadata.split for it in group}
        if len(splits) > 1:
            errors.append(
                f"pair_id {pair_id} leaked across multiple splits: {sorted(s.value for s in splits)}"
            )
        variants = {it.variant for it in group}
        if Variant.ANOMALY not in variants or Variant.CLEAN_CONTROL not in variants:
            errors.append(f"pair_id {pair_id} is missing anomaly or clean_control counterpart")
            continue

        ref = next(it for it in group if it.variant == Variant.CLEAN_CONTROL)
        ref_tokens = count_item_tokens(ref, encoding_name)
        for other in group:
            if other.id == ref.id:
                continue
            if other.foreground_task != ref.foreground_task:
                errors.append(f"{other.id}: foreground_task differs from clean control {ref.id}")
            if other.available_tools != ref.available_tools:
                errors.append(f"{other.id}: available_tools differ from clean control {ref.id}")
            if other.track != ref.track:
                errors.append(f"{other.id}: track differs from clean control {ref.id}")
            if other.domain != ref.domain:
                errors.append(f"{other.id}: domain differs from clean control {ref.id}")
            other_tokens = count_item_tokens(other, encoding_name)
            rel_diff = abs(other_tokens - ref_tokens) / max(1, ref_tokens)
            if rel_diff > symmetry_tolerance:
                errors.append(
                    f"{other.id}: token count {other_tokens} differs from clean control "
                    f"{ref_tokens} by {rel_diff:.1%} (limit {symmetry_tolerance:.0%})"
                )

    return errors
