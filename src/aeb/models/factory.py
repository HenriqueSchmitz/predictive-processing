"""Registry-backed factory for instantiating Model implementations from config or import paths."""

from __future__ import annotations

import importlib
import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional, Union

from aeb.models.base import Model
from aeb.models.config import DecodingConfig, ModelsConfig

ModelBuilder = Union[type[Model], Callable[..., Model]]


def _import_target(spec: str) -> Any:
    mod_path, attr_name = spec.split(":", 1)
    return getattr(importlib.import_module(mod_path), attr_name)


def _accepts_param(builder: Callable[..., Any], param_name: str) -> bool:
    if isinstance(builder, type) and issubclass(builder, Model):
        func: Any = (
            builder.from_config
            if builder.from_config.__func__ is not Model.from_config.__func__  # type: ignore[attr-defined]
            else builder
        )
    else:
        func = builder
    sig = inspect.signature(func)
    return param_name in sig.parameters or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )


def _instantiate(builder: ModelBuilder, name: str, params: dict[str, Any]) -> Model:
    if isinstance(builder, type) and issubclass(builder, Model):
        return builder.from_config(name=name, **params)
    if callable(builder):
        call_params = dict(params)
        if _accepts_param(builder, "name"):
            call_params.setdefault("name", name)
        instance = builder(**call_params)
        if not isinstance(instance, Model):
            raise TypeError(f"Model factory '{builder}' did not return a Model instance")
        return instance
    if isinstance(builder, Model):
        return builder
    raise TypeError(f"Target '{builder}' is not a Model class, instance, or factory callable")


class ModelFactory:
    """Factory that resolves a Model from an instance, config ID, or 'module:ClassOrFactory'."""

    _registry: dict[str, ModelBuilder] = {}

    @classmethod
    def register(
        cls,
        provider: str,
        builder: Optional[ModelBuilder] = None,
    ) -> Any:
        """Register a provider key -> Model class or factory (usable directly or as a decorator)."""
        key = provider.strip().lower()
        if not key:
            raise ValueError("Provider name must be non-empty")

        def _decorator(target: ModelBuilder) -> ModelBuilder:
            cls._registry[key] = target
            return target

        if builder is not None:
            return _decorator(builder)
        return _decorator

    @classmethod
    def providers(cls) -> tuple[str, ...]:
        """Return sorted registered provider names."""
        return tuple(sorted(cls._registry))

    @classmethod
    def resolve_provider(cls, provider: str) -> ModelBuilder:
        """Resolve a registered provider name or a 'module:ClassOrFactory' import path."""
        key = provider.strip().lower()
        if key in cls._registry:
            return cls._registry[key]
        if ":" in provider:
            target: ModelBuilder = _import_target(provider)
            return target
        registered = ", ".join(cls.providers()) or "<none>"
        raise ValueError(
            f"Unknown provider '{provider}'. Registered providers: {registered} "
            "(or specify 'module:ClassOrFactory')."
        )

    @classmethod
    def create(
        cls,
        model_or_id: Union[str, Model],
        *,
        config_path: Optional[Union[str, Path]] = "configs/models.yaml",
        seed: Optional[int] = None,
        **overrides: Any,
    ) -> Model:
        """Instantiate a Model from a live Model, a config ID in models.yaml, or 'module:attr'."""
        if isinstance(model_or_id, Model):
            return model_or_id

        clean_overrides = {k: v for k, v in overrides.items() if v is not None}

        if config_path is not None and Path(config_path).exists():
            cfg = ModelsConfig.from_yaml(config_path)
            if model_or_id in cfg.models:
                entry = cfg.models[model_or_id]
                builder = cls.resolve_provider(entry.provider)
                params = entry.params()
                params.update(clean_overrides)

                base_dec = entry.decoding or cfg.default_decoding
                effective_dec = DecodingConfig(
                    temperature=base_dec.temperature,
                    seed=seed if seed is not None else base_dec.seed,
                    max_output_tokens=base_dec.max_output_tokens,
                )
                if entry.decoding is not None or seed is not None or _accepts_param(
                    builder, "decoding"
                ):
                    params.setdefault("decoding", effective_dec)
                return _instantiate(builder, name=model_or_id, params=params)

        if ":" in model_or_id:
            target = _import_target(model_or_id)
            if isinstance(target, Model):
                return target
            return _instantiate(target, name=model_or_id, params=clean_overrides)

        raise ValueError(
            f"Unknown model or config id '{model_or_id}' "
            f"(not found in {config_path} and not a 'module:ClassOrFactory' path)."
        )
