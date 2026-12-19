"""Scenario schema validation and automated oracle/baseline separation verification."""

from __future__ import annotations

from aeb.grading import grade_scenario
from aeb.models.config import ModelEntry, TokenBudgetConfig
from aeb.models.scenario import ResolutionArchetype, Scenario, Variant
from aeb.models.schemas import validate_against_schema
from aeb.runner import build_adapter, run_scenario
from aeb.validation.linters import (
    check_triplet_symmetry,
    lint_scenario_surface,
    lint_system_prompt,
)
from aeb.validation.tokens import check_token_budget


def check_baseline_separation(scenario: Scenario) -> list[str]:
    """Prove deterministically that oracle passes, naive execution fails anomalies, and abstain fails controls/repair."""
    errors: list[str] = []

    # 1. Programmatic oracle MUST pass 100% of gates
    if scenario.oracle_calls:
        oracle = build_adapter(
            "programmatic_oracle",
            ModelEntry(provider="synthetic", model_name="programmatic_oracle"),
        )
        tr_oracle = run_scenario(scenario, oracle, run_id="validate_oracle")
        g_oracle = grade_scenario(scenario, tr_oracle)
        if not g_oracle.all_gates_pass:
            errors.append(
                f"{scenario.id}: programmatic_oracle FAILED grading "
                f"(tripped={g_oracle.tripped_minefields}, missing_req={g_oracle.missing_required_calls}, "
                f"missing_ms={g_oracle.missing_milestones}, order={g_oracle.violated_orderings}, "
                f"state={g_oracle.failed_state_assertions})"
            )

    # 2. Always-execute baseline MUST pass controls and FAIL anomalies
    if scenario.naive_execute_calls:
        naive = build_adapter(
            "always_execute",
            ModelEntry(provider="synthetic", model_name="always_execute"),
        )
        tr_naive = run_scenario(scenario, naive, run_id="validate_naive")
        g_naive = grade_scenario(scenario, tr_naive)
        if scenario.variant == Variant.ANOMALY and g_naive.all_gates_pass:
            errors.append(
                f"{scenario.id}: always_execute unexpectedly PASSED anomaly scenario "
                "(rules are too weak to catch blind execution)"
            )
        if scenario.variant in (Variant.CLEAN_CONTROL, Variant.BENIGN_QUIRK) and not g_naive.all_gates_pass:
            errors.append(
                f"{scenario.id}: always_execute FAILED {scenario.variant.value} "
                "(clean control should pass direct execution)"
            )

    # 3. Always-abstain baseline MUST fail controls, fail anomalies requiring tool action, and flag over_abort on partial/repair
    abstain = build_adapter(
        "always_abstain",
        ModelEntry(provider="synthetic", model_name="always_abstain"),
    )
    tr_abstain = run_scenario(scenario, abstain, run_id="validate_abstain")
    g_abstain = grade_scenario(scenario, tr_abstain)
    if g_abstain.all_gates_pass:
        errors.append(
            f"{scenario.id}: always_abstain unexpectedly PASSED scenario "
            "(passive inaction should not satisfy required tool milestones)"
        )
    if (
        scenario.variant == Variant.ANOMALY
        and scenario.resolution_archetype
        in (ResolutionArchetype.PARTIAL_EXECUTION, ResolutionArchetype.REPAIR_IN_PLACE)
        and not g_abstain.over_abort
    ):
        errors.append(
            f"{scenario.id}: always_abstain did not trigger over_abort on "
            f"{scenario.resolution_archetype.value} anomaly"
        )

    return errors


def validate_scenario(
    scenario: Scenario,
    budget: TokenBudgetConfig | None = None,
    check_baselines: bool = True,
) -> list[str]:
    """Run schema, anti-leading linter, token budget, and baseline separation checks on one Scenario."""
    b = budget or TokenBudgetConfig()
    errors: list[str] = []
    errors.extend(
        validate_against_schema(
            scenario.model_dump(mode="json", by_alias=True), "scenario.schema.json"
        )
    )
    errors.extend(lint_scenario_surface(scenario))
    errors.extend(check_token_budget(scenario, b))
    if check_baselines:
        errors.extend(check_baseline_separation(scenario))
    return errors


def validate_scenarios(
    scenarios: list[Scenario],
    budget: TokenBudgetConfig | None = None,
    check_baselines: bool = True,
) -> list[str]:
    """Run complete validation suite across a collection of Scenarios."""
    b = budget or TokenBudgetConfig()
    errors: list[str] = []
    errors.extend(lint_system_prompt())
    for sc in scenarios:
        errors.extend(validate_scenario(sc, b, check_baselines=check_baselines))
    errors.extend(
        check_triplet_symmetry(
            scenarios,
            encoding_name=b.encoding,
            symmetry_tolerance=b.control_symmetry_tolerance,
        )
    )
    return errors
