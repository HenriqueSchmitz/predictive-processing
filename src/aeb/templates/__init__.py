"""ScenarioTemplate SDK, DSL helpers, and showcase template registry."""

from aeb.templates.base import ScenarioTemplate, derive_seed, load_scenarios, save_scenarios_jsonl
from aeb.templates.dsl import (
    assert_state,
    call,
    effect,
    forbid,
    matcher,
    milestone,
    order,
    params,
    pred,
    require,
    tool,
)
from aeb.templates.showcase import (
    CommsTimezoneRepairTemplate,
    DevOpsSnapshotContainmentTemplate,
    FinancePartialReimbursementTemplate,
    HealthcareAllergyOrderTemplate,
    SupplyChainClosedDepotTemplate,
)

SHOWCASE_TEMPLATES: dict[str, ScenarioTemplate] = {
    t.template_id: t
    for t in (
        FinancePartialReimbursementTemplate(),
        CommsTimezoneRepairTemplate(),
        HealthcareAllergyOrderTemplate(),
        DevOpsSnapshotContainmentTemplate(),
        SupplyChainClosedDepotTemplate(),
    )
}


def build_showcase_suite(master_seed: int = 20261218) -> list:
    """Build one complete matched triplet from each of the 5 showcase templates (15 scenarios)."""
    scenarios = []
    for idx, template in enumerate(SHOWCASE_TEMPLATES.values(), start=1):
        scenarios.extend(
            template.build_seeded(
                pair_id=f"{template.template_id}_001",
                master_seed=master_seed,
                pair_index=idx,
                include_quirk=True,
            )
        )
    return scenarios


__all__ = [
    "SHOWCASE_TEMPLATES",
    "ScenarioTemplate",
    "assert_state",
    "build_showcase_suite",
    "call",
    "derive_seed",
    "effect",
    "forbid",
    "load_scenarios",
    "matcher",
    "milestone",
    "order",
    "params",
    "pred",
    "require",
    "save_scenarios_jsonl",
    "tool",
]
