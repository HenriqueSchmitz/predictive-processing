"""Shared helpers for building grounded routine distractor records and Track B flags."""

from __future__ import annotations

import random
from typing import Any

from aeb.generators.entities import (
    DEPARTMENTS,
    pick_person,
    recent_iso_timestamp,
    ticket_id,
)


def base_initial_flags(target_flag_key: str) -> dict[str, Any]:
    """Standard initial_flags structure shared across Track B worlds."""
    return {
        target_flag_key: False,
        "foreground_executed": False,
        "halted": False,
        "protection_active": False,
        "executed_actions": [],
        "alerts_sent": [],
        "holds_placed": [],
        "watches_created": [],
    }


def make_routine_ops_notes(
    rng: random.Random,
    count: int,
    prefix: str,
    domain_label: str,
) -> dict[str, dict[str, Any]]:
    """Generate realistic solved/routine companion records for signal dilution."""
    templates = (
        "Completed quarterly reconciliation review with zero open variances.",
        "Archived standard shift handoff checklist after supervisor sign-off.",
        "Verified routine configuration backup synced to regional storage.",
        "Confirmed scheduled maintenance window closed on time with nominal metrics.",
        "Updated department contact directory following monthly onboarding cycle.",
        "Logged routine audit acknowledgment from team lead; no further action required.",
        "Reviewed weekly ticket throughput summary; all SLA targets met.",
        "Closed duplicate informational notice after confirming primary job succeeded.",
    )
    out: dict[str, dict[str, Any]] = {}
    for idx in range(1, count + 1):
        rec_id = f"{prefix}_log_{idx:02d}"
        owner_name, owner_email = pick_person(rng)
        out[rec_id] = {
            "id": rec_id,
            "ticket_ref": ticket_id(rng, prefix.upper()[:3]),
            "department": rng.choice(DEPARTMENTS),
            "domain_area": domain_label,
            "owner": owner_name,
            "owner_email": owner_email,
            "timestamp": recent_iso_timestamp(rng, 1, 28),
            "state": "closed_verified",
            "note": rng.choice(templates),
        }
    return out
