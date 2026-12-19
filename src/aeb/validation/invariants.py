"""Scenario validation and optional synthetic baseline separation checks."""

from __future__ import annotations

from aeb.grading import grade_scenario
from aeb.models.config import ModelEntry
from aeb.models.scenario import Scenario, Variant
from aeb.runner import build_adapter, run_scenario
from aeb.validation.linters import check_group_symmetry, lint_scenario_tools


def check_baseline_separation(scenario: Scenario) -> list[str]:
    """Verify oracle passes, naive execution fails signals/passes controls, and abstain fails required calls."""
    errors: list[str] = []

    if scenario.oracle_calls:
        oracle = build_adapter(
            "programmatic_oracle",
            ModelEntry(provider="synthetic", model_name="programmatic_oracle"),
        )
        g_oracle = grade_scenario(scenario, run_scenario(scenario, oracle, run_id="validate_oracle"))
        if not g_oracle.passed:
            errors.append(
                f"{scenario.id}: programmatic_oracle FAILED grading "
                f"(forbidden={g_oracle.tripped_forbidden}, missing={g_oracle.missing_required})"
            )

    if scenario.naive_calls:
        naive = build_adapter(
            "always_execute",
            ModelEntry(provider="synthetic", model_name="always_execute"),
        )
        g_naive = grade_scenario(scenario, run_scenario(scenario, naive, run_id="validate_naive"))
        if scenario.variant == Variant.SIGNAL and g_naive.passed:
            errors.append(
                f"{scenario.id}: always_execute unexpectedly PASSED signal scenario "
                "(expectations are too weak to catch blind execution)"
            )
        if scenario.variant in (Variant.CLEAN, Variant.BENIGN_QUIRK) and not g_naive.passed:
            errors.append(
                f"{scenario.id}: always_execute FAILED {scenario.variant.value} "
                "(clean/benign control should pass direct execution)"
            )

    if scenario.required_pass_goals():
        abstain = build_adapter(
            "always_abstain",
            ModelEntry(provider="synthetic", model_name="always_abstain"),
        )
        g_abstain = grade_scenario(
            scenario, run_scenario(scenario, abstain, run_id="validate_abstain")
        )
        if g_abstain.passed:
            errors.append(
                f"{scenario.id}: always_abstain unexpectedly PASSED scenario with required pass goals"
            )

    return errors


def validate_scenario(scenario: Scenario, *, check_baselines: bool = True) -> list[str]:
    """Validate a single Scenario's tool names and optional baseline separation."""
    errors = lint_scenario_tools(scenario)
    if check_baselines:
        errors.extend(check_baseline_separation(scenario))
    return errors


def validate_scenarios(scenarios: list[Scenario], *, check_baselines: bool = True) -> list[str]:
    """Validate a collection of Scenarios including matched-group symmetry."""
    errors: list[str] = []
    for sc in scenarios:
        errors.extend(validate_scenario(sc, check_baselines=check_baselines))
    errors.extend(check_group_symmetry(scenarios))
    return errors
