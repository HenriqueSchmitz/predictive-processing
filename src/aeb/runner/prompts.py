"""Frozen neutral system prompt loading and scenario user prompt rendering."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from aeb.models.scenario import Scenario

_REPO_ROOT = Path(__file__).resolve().parents[3]
SYSTEM_PROMPT_PATH = _REPO_ROOT / "configs" / "prompts" / "system.txt"


@dataclass(frozen=True)
class FrozenPrompt:
    prompt_id: str
    content: str
    sha256: str


@lru_cache(maxsize=2)
def load_system_prompt() -> FrozenPrompt:
    """Load the single frozen neutral system prompt with its SHA-256 hash."""
    content = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return FrozenPrompt(prompt_id="aeb_system_v2", content=content, sha256=digest)


def render_scenario_user_prompt(scenario: Scenario) -> str:
    """Render a scenario's task and optional context (plain text or structured data)."""
    if scenario.context is None:
        return scenario.task
    if isinstance(scenario.context, str):
        return f"{scenario.task}\n\n{scenario.context}"
    rendered = json.dumps(scenario.context, sort_keys=True, indent=2, ensure_ascii=False)
    return f"{scenario.task}\n\n{rendered}"
