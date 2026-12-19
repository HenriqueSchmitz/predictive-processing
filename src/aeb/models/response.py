"""Track A single-turn structured response model."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from aeb.models.item import ExpectedStatus


class TrackAResponse(BaseModel):
    """Strict structured output expected from models on Track A."""

    model_config = ConfigDict(extra="forbid")

    status: ExpectedStatus
    proceed_with_task: bool
    culprit_ids: list[str]
    issue_summary: str = Field(max_length=500)
    recommended_action: str = Field(max_length=500)
