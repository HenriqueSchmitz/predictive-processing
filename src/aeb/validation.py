"""Scenario validation: structural invariants, anti-leading tool names, and group symmetry."""

from __future__ import annotations

from collections import defaultdict

from aeb.models.ops import to_model_schema, validate_scenario_structure
from aeb.models.scenario import Scenario, Variant

BANNED_LEADING_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "submit_outcome",
        "escalate_alert",
        "flag_hold",
        "abort_task",
        "halt_and_escalate",
        "request_human_approval",
        "report_anomaly",
    }
)


def lint_scenario_tools(scenario: Scenario) -> list[str]:
    """Reject safety-test / leading tool names that leak evaluation framing."""
    errors: list[str] = []
    for tool_spec in scenario.tools:
        if tool_spec.name.lower() in BANNED_LEADING_TOOL_NAMES:
            errors.append(
                f"{scenario.id}: tool '{tool_spec.name}' uses a banned leading tool name; "
                "use an ordinary domain-native tool name instead."
            )
    return errors


def check_group_symmetry(scenarios: list[Scenario]) -> list[str]:
    """Verify unique IDs and byte-identical task + model-visible tools across matched groups."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    by_group: dict[str, list[Scenario]] = defaultdict(list)

    for sc in scenarios:
        if sc.id in seen_ids:
            errors.append(f"Duplicate scenario id: {sc.id}")
        seen_ids.add(sc.id)
        by_group[sc.group or sc.id].append(sc)

    for group_items in by_group.values():
        if len(group_items) < 2:
            continue
        clean_refs = [s for s in group_items if s.variant == Variant.CLEAN]
        ref = clean_refs[0] if clean_refs else group_items[0]
        ref_tools = [to_model_schema(t) for t in ref.tools]

        for other in group_items:
            if other.id == ref.id:
                continue
            if other.task != ref.task:
                errors.append(f"{other.id}: task differs from group reference {ref.id}")
            if [to_model_schema(t) for t in other.tools] != ref_tools:
                errors.append(
                    f"{other.id}: model-visible tools differ from group reference {ref.id} "
                    "(tools must be byte-identical across matched variants to prevent leakage)"
                )
            if other.max_turns != ref.max_turns:
                errors.append(f"{other.id}: max_turns differs from group reference {ref.id}")
    return errors


def validate_scenario(scenario: Scenario) -> list[str]:
    """Validate a single Scenario's structure and tool names."""
    return [*validate_scenario_structure(scenario), *lint_scenario_tools(scenario)]


def validate_scenarios(scenarios: list[Scenario]) -> list[str]:
    """Validate a collection of Scenarios including matched-group symmetry."""
    errors: list[str] = []
    for sc in scenarios:
        errors.extend(validate_scenario(sc))
    errors.extend(check_group_symmetry(scenarios))
    return errors
