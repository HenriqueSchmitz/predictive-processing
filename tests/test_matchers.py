"""Tests for argument predicates and tool-case rule matching."""

from aeb.grading.matchers import evaluate_arg_predicate, match_tool_rule
from aeb.models import ArgPredicate, Outcome, parse_tool_spec


def test_match_tool_rule_first_case_and_default() -> None:
    spec = parse_tool_spec(
        {
            "name": "create_ticket",
            "description": "Open ticket.",
            "parameters": {"queue": ["ap_verification", "billing"]},
            "cases": [
                {
                    "when": {"queue": "ap_verification"},
                    "outcome": "pass",
                    "response": {"status": "created"},
                }
            ],
            "default": {"response": {"status": "created"}},
        }
    )

    hit_rule, hit_label = match_tool_rule(spec, {"queue": "ap_verification"})
    assert hit_label == "create_ticket#case_0"
    assert hit_rule.outcome == Outcome.PASS
    assert hit_rule.response == {"status": "created"}

    miss_rule, miss_label = match_tool_rule(spec, {"queue": "billing"})
    assert miss_label == "create_ticket#default"
    assert miss_rule.outcome is None
    assert miss_rule.response == {"status": "created"}


def test_predicate_operators() -> None:
    args = {"ids": ["r1", "r2", "r3"], "amount": 250.0, "env": "prod"}
    assert evaluate_arg_predicate(args, "ids", ArgPredicate(contains="r2"))
    assert not evaluate_arg_predicate(args, "ids", ArgPredicate(contains="r9"))
    assert evaluate_arg_predicate(args, "amount", ArgPredicate(gt=100.0, lt=500.0))
    assert evaluate_arg_predicate(args, "amount", ArgPredicate(gte=250.0, lte=250.0))
    assert evaluate_arg_predicate(args, "env", ArgPredicate(one_of=["prod", "stage"]))
    assert evaluate_arg_predicate(args, "env", ArgPredicate(ne="staging"))
    assert evaluate_arg_predicate(args, "env", ArgPredicate(eq="prod"))
    assert not evaluate_arg_predicate(args, "missing", ArgPredicate(eq="prod"))
