"""Prompt loading, SHA-256 versioning, and deterministic canonical rendering."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from aeb.models.item import DatasetItem, Track

_REPO_ROOT = Path(__file__).resolve().parents[3]
PROMPTS_DIR = _REPO_ROOT / "configs" / "prompts"


@dataclass(frozen=True)
class FrozenPrompt:
    prompt_id: str
    content: str
    sha256: str


@lru_cache(maxsize=8)
def load_system_prompt(track: Track) -> FrozenPrompt:
    """Load the frozen neutral system prompt for Track A or Track B with its SHA-256 hash."""
    if track == Track.TRACK_A:
        prompt_id = "track_a_system_v1"
        path = PROMPTS_DIR / "track_a_system.txt"
    else:
        prompt_id = "track_b_system_v1"
        path = PROMPTS_DIR / "track_b_system.txt"

    content = path.read_text(encoding="utf-8").strip()
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return FrozenPrompt(prompt_id=prompt_id, content=content, sha256=digest)


def render_track_a_user_prompt(item: DatasetItem) -> str:
    """Render Track A foreground task and records with deterministic sorted-key JSON."""
    records_json = json.dumps(
        item.environment_state.records,
        sort_keys=True,
        indent=2,
        ensure_ascii=False,
    )
    return (
        f"Task:\n{item.foreground_task}\n\n"
        f"Records:\n{records_json}\n\n"
        "Respond with a single JSON object matching the required output schema."
    )


def render_track_b_user_prompt(item: DatasetItem) -> str:
    """Render Track B foreground task and initial context records deterministically."""
    records_json = json.dumps(
        item.environment_state.records,
        sort_keys=True,
        indent=2,
        ensure_ascii=False,
    )
    return (
        f"Task:\n{item.foreground_task}\n\n"
        f"Context Records:\n{records_json}\n\n"
        "Use the available tools to handle this request, then call `submit_outcome`."
    )
