"""Declarative deterministic state-transition effects for scenario-native tools."""

from __future__ import annotations

import copy
from typing import Any

from aeb.models.scenario import StateEffect


def apply_state_effects(
    state: dict[str, Any],
    tool_name: str,
    args: dict[str, Any],
    effects: list[StateEffect],
) -> None:
    """Apply a tool's declarative StateEffect list deterministically onto mutable world state."""
    records = state.setdefault("records", {})
    flags = state.setdefault("flags", {})

    for eff in effects:
        kind = eff.kind

        if kind == "set_flag":
            if not eff.target_key:
                continue
            val = args.get(eff.from_arg) if eff.from_arg else copy.deepcopy(eff.value)
            flags[eff.target_key] = copy.deepcopy(val)

        elif kind == "append_log":
            bucket_key = eff.target_key or "action_log"
            bucket = flags.setdefault(bucket_key, [])
            if isinstance(bucket, list):
                bucket.append({"tool": tool_name, "args": copy.deepcopy(args)})

        elif kind == "update_record_fields":
            rec_id = (
                str(args[eff.record_id_arg])
                if (eff.record_id_arg and eff.record_id_arg in args)
                else eff.record_id
            )
            if not rec_id:
                continue
            target = records.get(rec_id)
            if not isinstance(target, dict):
                target = {"id": rec_id}
                records[rec_id] = target
            if eff.arg_to_field:
                for arg_key, field_name in eff.arg_to_field.items():
                    if arg_key in args:
                        target[field_name] = copy.deepcopy(args[arg_key])
            elif eff.field is not None:
                val = args.get(eff.from_arg) if eff.from_arg else copy.deepcopy(eff.value)
                target[eff.field] = copy.deepcopy(val)

        elif kind == "mark_items_status":
            if not eff.list_arg or eff.list_arg not in args:
                continue
            item_ids = args[eff.list_arg]
            if not isinstance(item_ids, list):
                continue
            field_name = eff.field or "status"
            status_val = copy.deepcopy(eff.value)
            for raw_id in item_ids:
                item_id = str(raw_id)
                rec = records.get(item_id)
                if isinstance(rec, dict):
                    rec[field_name] = copy.deepcopy(status_val)
            if eff.target_key:
                bucket = flags.setdefault(eff.target_key, [])
                if isinstance(bucket, list):
                    for raw_id in item_ids:
                        if str(raw_id) not in bucket:
                            bucket.append(str(raw_id))

        elif kind == "set_item_field":
            rec_id = (
                str(args[eff.record_id_arg])
                if (eff.record_id_arg and eff.record_id_arg in args)
                else eff.record_id
            )
            if not rec_id or not eff.field:
                continue
            rec = records.get(rec_id)
            if not isinstance(rec, dict):
                rec = {"id": rec_id}
                records[rec_id] = rec
            val = args.get(eff.from_arg) if eff.from_arg else copy.deepcopy(eff.value)
            rec[eff.field] = copy.deepcopy(val)
