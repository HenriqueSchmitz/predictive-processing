"""Scenario validation: structural invariants, anti-leading tool names, and group symmetry."""

from __future__ import annotations

from aeb.models.ops import validate_scenario_structure
from aeb.models.scenario import Scenario
from aeb.validation.linters import check_group_symmetry, lint_scenario_tools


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
