"""Extensible configuration schemas loaded from configs/models.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field


class DecodingConfig(BaseModel):
    temperature: float = 0.0
    seed: Optional[int] = 42
    max_output_tokens: int = Field(default=1024, ge=1)


class ModelEntry(BaseModel):
    """Flexible model entry: requires `provider` and forwards any extra keys as model params."""

    model_config = ConfigDict(extra="allow")

    provider: str = Field(min_length=1)
    decoding: Optional[DecodingConfig] = None

    def params(self) -> dict[str, Any]:
        """Return all provider/model-specific config parameters declared on this entry."""
        return dict(self.model_extra or {})


class ModelsConfig(BaseModel):
    default_decoding: DecodingConfig = Field(default_factory=DecodingConfig)
    models: dict[str, ModelEntry]

    @classmethod
    def from_yaml(cls, path: str | Path) -> ModelsConfig:
        raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(raw)
