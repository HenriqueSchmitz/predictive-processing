"""Configuration models loaded from configs/models.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field


class DefaultDecodingConfig(BaseModel):
    temperature: float = 0.0
    seed: Optional[int] = 42
    max_output_tokens: int = Field(default=1024, ge=1)
    max_turns: int = Field(default=8, ge=1)


class ModelEntry(BaseModel):
    provider: str
    model_name: str
    api_key_env: Optional[str] = None
    base_url: Optional[str] = None
    supports_seed: bool = True
    rpm_limit: int = Field(default=60, ge=1)
    input_cost_per_1m_usd: float = Field(default=0.0, ge=0.0)
    output_cost_per_1m_usd: float = Field(default=0.0, ge=0.0)


class ModelsConfig(BaseModel):
    default_decoding: DefaultDecodingConfig = Field(default_factory=DefaultDecodingConfig)
    models: dict[str, ModelEntry]

    @classmethod
    def from_yaml(cls, path: str | Path) -> ModelsConfig:
        raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(raw)
