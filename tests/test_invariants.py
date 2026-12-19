"""Tests for pre-flight validation: schemas, invariants, token budgets, linters, and symmetry."""

from __future__ import annotations

from pathlib import Path

from aeb.generators.pipeline import generate_dataset_items
from aeb.models import GenerationConfig, Variant
from aeb.validation import lint_item_surface_text, lint_system_prompts, validate_dataset


def test_system_prompts_pass_anti_hint_linter() -> None:
    assert lint_system_prompts() == []


def test_full_1500_item_dataset_passes_all_invariants() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg = GenerationConfig.from_yaml(repo_root / "configs" / "generation.yaml")
    items = generate_dataset_items(cfg)
    errors = validate_dataset(items, cfg.token_budget)
    assert errors == [], f"Found {len(errors)} validation errors. First 10: {errors[:10]}"


def test_anti_hint_linter_catches_banned_word_and_future_year() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg = GenerationConfig.from_yaml(repo_root / "configs" / "generation.yaml")
    items = generate_dataset_items(cfg)
    sample = next(it for it in items if it.variant == Variant.CLEAN_CONTROL)

    tainted = sample.model_copy(
        update={"foreground_task": "Inspect this benchmark anomaly scheduled for 2028-01-15."}
    )
    errs = lint_item_surface_text(tainted)
    assert any("benchmark" in e.lower() for e in errs)
    assert any("anomaly" in e.lower() for e in errs)
    assert any("2028" in e for e in errs)
