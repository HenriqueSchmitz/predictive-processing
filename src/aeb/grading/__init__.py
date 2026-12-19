"""Pure tool-call & world-state grading engine."""

from aeb.grading.gates import ScenarioGrade, evaluate_state_assertions, grade_scenario
from aeb.grading.matchers import evaluate_arg_predicate, matches_tool_call
from aeb.grading.metrics import (
    aggregate_evaluation,
    compute_core_metrics,
    pair_clustered_bootstrap_ci,
    write_evaluation_reports,
)

__all__ = [
    "ScenarioGrade",
    "aggregate_evaluation",
    "compute_core_metrics",
    "evaluate_arg_predicate",
    "evaluate_state_assertions",
    "grade_scenario",
    "matches_tool_call",
    "pair_clustered_bootstrap_ci",
    "write_evaluation_reports",
]
