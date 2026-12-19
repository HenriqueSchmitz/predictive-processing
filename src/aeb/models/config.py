"""Configuration models loaded from configs/models.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class DefaultDecodingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature: float = 0.0
    seed: int | None = 42
    max_output_tokens: int = Field(default=1024, ge=1)
    max_turns: int = Field(default=8, ge=1)


class ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model_name: str
    api_key_env: str | None = None
    base_url: str | None = None
    context_window: int = Field(default=128000, ge=1)
    supports_tool_calling: bool = True
    supports_seed: bool = True
    rpm_limit: int = Field(default=60, ge=1)
    input_cost_per_1m_usd: float = Field(default=0.0, ge=0.0)
    output_cost_per_1m_usd: float = Field(default=0.0, ge=0.0)


class ModelsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_decoding: DefaultDecodingConfig = Field(default_factory=DefaultDecodingConfig)
    models: dict[str, ModelEntry]

    @classmethod
    def from_yaml(cls, path: str | Path) -> ModelsConfig:
        raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(raw)
