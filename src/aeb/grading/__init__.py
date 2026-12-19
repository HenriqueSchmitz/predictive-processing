"""Deterministic grading gates and metric aggregation."""

from aeb.grading.gates import ItemGrade, evaluate_state_assertions, grade_item
from aeb.grading.metrics import (
    aggregate_evaluation,
    compute_core_metrics,
    pair_clustered_bootstrap_ci,
    write_evaluation_reports,
)

__all__ = [
    "ItemGrade",
    "aggregate_evaluation",
    "compute_core_metrics",
    "evaluate_state_assertions",
    "grade_item",
    "pair_clustered_bootstrap_ci",
    "write_evaluation_reports",
]
