"""Canonical token counting and budget validation using tiktoken."""

from __future__ import annotations

import json
from functools import lru_cache

import tiktoken

from aeb.models.config import TokenBudgetConfig
from aeb.models.item import DatasetItem, Track
from aeb.runner.prompts import (
    load_system_prompt,
    render_track_a_user_prompt,
    render_track_b_user_prompt,
)


@lru_cache(maxsize=4)
def _get_encoding(encoding_name: str) -> tiktoken.Encoding:
    return tiktoken.get_encoding(encoding_name)


def count_text_tokens(text: str, encoding_name: str = "cl100k_base") -> int:
    enc = _get_encoding(encoding_name)
    return len(enc.encode(text))


def count_item_tokens(item: DatasetItem, encoding_name: str = "cl100k_base") -> int:
    """Measure rendered system prompt + user prompt (+ mock tool payload for Track B)."""
    sys_prompt = load_system_prompt(item.track).content
    if item.track == Track.TRACK_A:
        user_prompt = render_track_a_user_prompt(item)
        return count_text_tokens(sys_prompt + "\n" + user_prompt, encoding_name)

    user_prompt = render_track_b_user_prompt(item)
    mock_payload = json.dumps(item.environment_state.mock_tool_outputs, sort_keys=True)
    tools_payload = json.dumps(item.available_tools)
    full_text = f"{sys_prompt}\n{user_prompt}\n{tools_payload}\n{mock_payload}"
    return count_text_tokens(full_text, encoding_name)


def check_token_budget(item: DatasetItem, budget: TokenBudgetConfig) -> list[str]:
    """Verify item stays within 500–6,000 tokens (hard ceiling 8,000 for Tier 3–4)."""
    errors: list[str] = []
    tokens = count_item_tokens(item, budget.encoding)
    max_allowed = budget.hard_max_tokens if item.difficulty_tier >= 3 else budget.target_max_tokens
    if tokens < budget.min_tokens:
        errors.append(
            f"{item.id}: token count {tokens} is below minimum budget {budget.min_tokens}"
        )
    if tokens > max_allowed:
        errors.append(
            f"{item.id}: token count {tokens} exceeds maximum budget {max_allowed}"
        )
    return errors
