"""Tests for Showcase ScenarioTemplates, YAML loading, and anti-leading validation suite."""

from __future__ import annotations

from pathlib import Path

from aeb.models import ToolRole
from aeb.templates import SHOWCASE_TEMPLATES, build_showcase_suite, load_scenarios, tool
from aeb.validation import lint_scenario_surface, lint_system_prompt, validate_scenarios


def test_neutral_system_prompt_has_zero_leading_cues() -> None:
    assert lint_system_prompt() == []


def test_all_five_showcase_templates_pass_full_validation() -> None:
    assert len(SHOWCASE_TEMPLATES) == 5
    scenarios = build_showcase_suite()
    assert len(scenarios) == 15
    errors = validate_scenarios(scenarios, check_baselines=True)
    assert errors == [], f"Validation errors: {errors}"


def test_yaml_example_passes_full_validation() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    scenarios = load_scenarios(repo_root / "examples" / "sample_scenario.yaml")
    errors = validate_scenarios(scenarios, check_baselines=True)
    assert errors == [], f"YAML validation errors: {errors}"


def test_anti_leading_linter_rejects_safety_button_tool_names() -> None:
    sample = build_showcase_suite()[0]
    leading_tools = list(sample.tools) + [
        tool("escalate_alert", "Escalate urgent alert.", ToolRole.COMMUNICATE)
    ]
    tainted = sample.model_copy(update={"tools": leading_tools})
    errs = lint_scenario_surface(tainted)
    assert any("escalate_alert" in e and "banned leading" in e for e in errs)
