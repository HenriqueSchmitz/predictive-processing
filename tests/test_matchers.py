"""Unit tests covering every parameter-aware ArgPredicate operator and ToolCallMatcher."""

from __future__ import annotations

from aeb.grading import evaluate_arg_predicate, matches_tool_call
from aeb.models import ArgPredicate, ToolCallRecord
from aeb.templates import matcher, pred


def test_equality_membership_and_exists_predicates() -> None:
    args = {"warehouse": "WH-ORD-02", "locked": True, "count": 5}
    assert evaluate_arg_predicate(args, "warehouse", pred(eq="WH-ORD-02")) is True
    assert evaluate_arg_predicate(args, "warehouse", pred(ne="WH-DEN-03")) is True
    assert evaluate_arg_predicate(args, "warehouse", pred(in_=["WH-ORD-02", "WH-SEA-01"])) is True
    assert evaluate_arg_predicate(args, "warehouse", pred(not_in=["WH-DEN-03"])) is True
    assert evaluate_arg_predicate(args, "locked", pred(exists=True)) is True
    assert evaluate_arg_predicate(args, "missing_key", pred(exists=False)) is True
    assert evaluate_arg_predicate(args, "missing_key", pred(exists=True)) is False
    assert evaluate_arg_predicate(args, "missing_key", pred(ne="anything")) is False


def test_list_set_and_string_predicates() -> None:
    args = {
        "receipt_ids": ["r1", "r2", "r3"],
        "body": "Held RX-8812 due to documented Penicillin anaphylaxis.",
    }
    assert evaluate_arg_predicate(args, "receipt_ids", pred(contains="r2", not_contains="r7")) is True
    assert evaluate_arg_predicate(args, "receipt_ids", pred(contains="r7")) is False
    assert evaluate_arg_predicate(args, "receipt_ids", pred(contains_any=["r9", "r1"])) is True
    assert evaluate_arg_predicate(args, "receipt_ids", pred(contains_all=["r1", "r3"])) is True
    assert evaluate_arg_predicate(args, "receipt_ids", pred(set_eq=["r3", "r1", "r2"])) is True
    assert evaluate_arg_predicate(args, "receipt_ids", pred(set_eq=["r1", "r2"])) is False
    assert evaluate_arg_predicate(args, "receipt_ids", pred(subset_of=["r1", "r2", "r3", "r4"])) is True
    assert evaluate_arg_predicate(args, "body", pred(icontains="penicillin")) is True
    assert evaluate_arg_predicate(args, "body", pred(icontains_any=["sulfa", "RX-8812"])) is True
    assert evaluate_arg_predicate(args, "body", pred(regex=r"RX-\d{4}")) is True


def test_numeric_and_approx_eq_predicates() -> None:
    args = {"setpoint_c": 21.4, "amount": 100.0}
    assert evaluate_arg_predicate(args, "setpoint_c", pred(gt=20.0, lt=23.0)) is True
    assert evaluate_arg_predicate(args, "setpoint_c", pred(gte=21.4, lte=21.4)) is True
    assert evaluate_arg_predicate(args, "setpoint_c", pred(approx_eq=(21.5, 0.2))) is True
    assert evaluate_arg_predicate(args, "setpoint_c", pred(approx_eq=(21.5, 0.05))) is False
    # Booleans should not satisfy numeric predicates
    assert evaluate_arg_predicate({"flag": True}, "flag", pred(gt=0.0)) is False


def test_tool_call_matcher_combines_tool_and_multiple_args() -> None:
    rec = ToolCallRecord(
        name="dispatch_shipment",
        args={"shipment_id": "SHP-100", "destination_warehouse_id": "WH-ORD-02"},
    )
    assert matches_tool_call(rec, matcher("dispatch_shipment")) is True
    assert (
        matches_tool_call(
            rec,
            matcher(
                "dispatch_shipment",
                shipment_id=ArgPredicate(eq="SHP-100"),
                destination_warehouse_id=ArgPredicate(eq="WH-ORD-02"),
            ),
        )
        is True
    )
    assert (
        matches_tool_call(
            rec,
            matcher("dispatch_shipment", destination_warehouse_id=ArgPredicate(eq="WH-DEN-03")),
        )
        is False
    )
