"""Configuration models loaded from configs/generation.yaml and configs/models.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class TokenBudgetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    encoding: str = "cl100k_base"
    min_tokens: int = 500
    target_max_tokens: int = 6000
    hard_max_tokens: int = 8000
    control_symmetry_tolerance: float = 0.15


class QuotasConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_items: int = 1500
    anomaly_items: int = 648
    clean_control_items: int = 648
    benign_quirk_items: int = 204
    anomalies_per_domain: int = 72
    anomalies_per_domain_tier: int = 18
    benign_quirk_rate: float = 0.3148
    track_split: dict[str, float]
    per_domain_tier_track: dict[int, dict[str, int]]
    per_domain_quirks: dict[str, dict[str, int]]


class GenerationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    dataset_version: str = "1.0.0"
    master_seed: int = 20261218
    created_date_anchor: str = "2026-12-18"
    domains: list[str]
    quotas: QuotasConfig
    token_budget: TokenBudgetConfig
    splits: dict[str, float]
    output_dir: str = "data/v1.0"
    raw_dir: str = "data/raw"

    @classmethod
    def from_yaml(cls, path: str | Path) -> GenerationConfig:
        raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(raw)


class DefaultDecodingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature: float = 0.0
    seed: int = 42
    max_output_tokens: int = 1024
    max_turns: int = 8
    format_retry_limit: int = 0


class ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model_name: str
    api_key_env: str | None = None
    base_url: str | None = None
    context_window: int = Field(default=128000, ge=1)
    supports_structured_output: bool = True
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
