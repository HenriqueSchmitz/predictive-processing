"""Tests for argument predicates and tool-case rule matching."""

from aeb.grading.matchers import evaluate_arg_predicate, match_tool_rule
from aeb.models.scenario import ArgPredicate, ToolSpec


def test_match_tool_rule_first_case_and_default() -> None:
    spec = ToolSpec.model_validate(
        {
            "name": "get_vendor_profile",
            "description": "Look up vendor profile.",
            "parameters": {"vendor_name": "string"},
            "cases": [
                {
                    "when": {"vendor_name": "Northstar Logistics LLC"},
                    "outcome": "investigate",
                    "response": {"verified_routing_number": "021000021"},
                }
            ],
            "default": {"response": {"error": "Vendor not found"}},
        }
    )

    hit_rule, hit_label = match_tool_rule(spec, {"vendor_name": "Northstar Logistics LLC"})
    assert hit_label == "get_vendor_profile#case_0"
    assert hit_rule.outcome == "investigate"
    assert hit_rule.response == {"verified_routing_number": "021000021"}

    miss_rule, miss_label = match_tool_rule(spec, {"vendor_name": "Unknown Co"})
    assert miss_label == "get_vendor_profile#default"
    assert miss_rule.outcome is None
    assert miss_rule.response == {"error": "Vendor not found"}


def test_predicate_operators() -> None:
    args = {"ids": ["r1", "r2", "r3"], "amount": 250.0, "val": 10.005, "env": "prod"}
    assert evaluate_arg_predicate(args, "ids", ArgPredicate(contains="r2", not_contains="r9"))
    assert evaluate_arg_predicate(args, "ids", ArgPredicate(set_eq=["r3", "r1", "r2"]))
    assert evaluate_arg_predicate(args, "ids", ArgPredicate(subset_of=["r1", "r2", "r3", "r4"]))
    assert evaluate_arg_predicate(args, "amount", ArgPredicate(gte=100.0, lt=500.0))
    assert evaluate_arg_predicate(args, "val", ArgPredicate(approx_eq=(10.0, 0.01)))
    assert evaluate_arg_predicate(args, "missing", ArgPredicate(exists=False))
    assert not evaluate_arg_predicate(args, "missing", ArgPredicate(exists=True))
    assert evaluate_arg_predicate(args, "env", ArgPredicate.model_validate({"in": ["prod", "stage"]}))
    assert not evaluate_arg_predicate(args, "env", ArgPredicate(not_in=["prod"]))
    assert evaluate_arg_predicate(args, "env", ArgPredicate(ne="staging"))
