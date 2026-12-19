"""Neutral system prompt loading and scenario user prompt rendering."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from aeb.models.scenario import Scenario

_REPO_ROOT = Path(__file__).resolve().parents[3]
SYSTEM_PROMPT_PATH = _REPO_ROOT / "configs" / "prompts" / "system.txt"


@lru_cache(maxsize=2)
def load_system_prompt() -> str:
    """Load the neutral system prompt."""
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()


def render_scenario_user_prompt(scenario: Scenario) -> str:
    """Render a scenario's task and optional context (plain text or structured data)."""
    if scenario.context is None:
        return scenario.task
    if isinstance(scenario.context, str):
        return f"{scenario.task}\n\n{scenario.context}"
    rendered = json.dumps(scenario.context, sort_keys=True, indent=2, ensure_ascii=False)
    return f"{scenario.task}\n\n{rendered}"
