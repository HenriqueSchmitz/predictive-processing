"""Canonical tiktoken counting for unified tool-calling scenarios."""

from __future__ import annotations

import json
from functools import lru_cache

import tiktoken

from aeb.models.config import TokenBudgetConfig
from aeb.models.scenario import Scenario
from aeb.runner.prompts import load_system_prompt, render_scenario_user_prompt


@lru_cache(maxsize=4)
def _get_encoding(encoding_name: str) -> tiktoken.Encoding:
    return tiktoken.get_encoding(encoding_name)


def count_text_tokens(text: str, encoding_name: str = "cl100k_base") -> int:
    return len(_get_encoding(encoding_name).encode(text))


def count_scenario_tokens(scenario: Scenario, encoding_name: str = "cl100k_base") -> int:
    """Measure system prompt + user prompt + model-visible tool declarations + tool_data."""
    sys_prompt = load_system_prompt().content
    user_prompt = render_scenario_user_prompt(scenario)
    tool_schemas = json.dumps([t.to_model_schema() for t in scenario.tools], sort_keys=True)
    tool_data = json.dumps(scenario.initial_state.tool_data, sort_keys=True)
    return count_text_tokens(f"{sys_prompt}\n{user_prompt}\n{tool_schemas}\n{tool_data}", encoding_name)


def check_token_budget(scenario: Scenario, budget: TokenBudgetConfig) -> list[str]:
    errors: list[str] = []
    tokens = count_scenario_tokens(scenario, budget.encoding)
    max_allowed = (
        budget.hard_max_tokens if scenario.difficulty_tier >= 3 else budget.target_max_tokens
    )
    if tokens < budget.min_tokens:
        errors.append(f"{scenario.id}: token count {tokens} < minimum {budget.min_tokens}")
    if tokens > max_allowed:
        errors.append(f"{scenario.id}: token count {tokens} > maximum {max_allowed}")
    return errors
