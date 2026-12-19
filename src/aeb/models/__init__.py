"""Model template, provider implementations, and config-driven model loading."""

from __future__ import annotations

import importlib
from typing import Optional

from aeb.models.anthropic import AnthropicModel
from aeb.models.base import Model, ModelSession, ToolCall, ToolOutput
from aeb.models.config import DecodingConfig, ModelEntry, ModelsConfig
from aeb.models.gemini import GeminiModel
from aeb.models.http import RateLimiter
from aeb.models.openai import OpenAIModel


def build_model(
    model_id: str,
    entry: ModelEntry,
    *,
    decoding: Optional[DecodingConfig] = None,
    rpm_override: Optional[int] = None,
) -> Model:
    """Instantiate a built-in provider Model from a ModelEntry."""
    provider = entry.provider.lower()
    limiter = RateLimiter(rpm_override if rpm_override is not None else entry.rpm_limit)
    if provider == "openai":
        return OpenAIModel(name=model_id, entry=entry, decoding=decoding, rate_limiter=limiter)
    if provider == "anthropic":
        return AnthropicModel(name=model_id, entry=entry, decoding=decoding, rate_limiter=limiter)
    if provider == "gemini":
        return GeminiModel(name=model_id, entry=entry, decoding=decoding, rate_limiter=limiter)
    raise ValueError(f"Unsupported provider '{entry.provider}' for model '{model_id}'")


def load_model(
    model_spec: str,
    *,
    models_config: str = "configs/models.yaml",
    seed: Optional[int] = None,
    rpm: Optional[int] = None,
) -> Model:
    """Load a Model from either a 'module:ClassOrFactory' path or configs/models.yaml."""
    if ":" in model_spec:
        mod_path, attr_name = model_spec.split(":", 1)
        target = getattr(importlib.import_module(mod_path), attr_name)
        instance = target() if callable(target) else target
        if not isinstance(instance, Model):
            raise TypeError(f"'{model_spec}' did not resolve to a Model instance")
        return instance

    cfg = ModelsConfig.from_yaml(models_config)
    if model_spec not in cfg.models:
        raise ValueError(f"Unknown model '{model_spec}' in {models_config}")
    dec = DecodingConfig(
        temperature=cfg.default_decoding.temperature,
        seed=seed if seed is not None else cfg.default_decoding.seed,
        max_output_tokens=cfg.default_decoding.max_output_tokens,
    )
    return build_model(model_spec, cfg.models[model_spec], decoding=dec, rpm_override=rpm)


__all__ = [
    "AnthropicModel",
    "DecodingConfig",
    "GeminiModel",
    "Model",
    "ModelEntry",
    "ModelSession",
    "ModelsConfig",
    "OpenAIModel",
    "RateLimiter",
    "ToolCall",
    "ToolOutput",
    "build_model",
    "load_model",
]
