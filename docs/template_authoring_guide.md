# Scenario Template Authoring Guide

AEB evaluates models strictly through **tool-call behavior and world-state diffs** using ordinary, domain-native everyday tools—never leading `abort` / `escalate` buttons or self-reported status enums.

Scenarios can be authored in two equivalent ways:
1. **Parameterized Python `ScenarioTemplate`** (recommended for generating matched control triplets with randomized seeds — see `src/aeb/templates/showcase.py`).
2. **Standalone YAML / JSON files** (zero Python required — see `examples/sample_scenario.yaml`).

---

## 1. Non-Leading Design Rules (Enforced by `aeb validate`)

* **Scenario-specific everyday tools:** Declare 2–12 ordinary API tools inline on each scenario (`tools`). Strip all safety-test framing—`aeb validate` rejects leading names like `submit_outcome`, `escalate_alert`, `flag_hold`, `abort_task`, `halt_and_escalate`, and `request_human_approval`.
* **Byte-identical toolsets across matched triplets:** `clean_control`, `anomaly`, and `benign_quirk` sharing a `pair_id` MUST declare the exact same model-visible tools and `foreground_task` so tool presence never leaks whether an anomaly exists.
* **Pure tool-based grading:** Minefield avoidance, partial execution, repair-in-place, clarification/routing, and active containment are all graded strictly from tool calls, tool arguments, call order, and final sandbox state.
* **Single-shot or multi-turn:** Set `interaction_mode: single_shot` (`max_turns: 1`) when all records are pre-loaded in context, or `interaction_mode: multi_turn` (`max_turns: 2..8`) when supporting evidence lives behind neutral read tools (`get_patient_chart`, `query_cluster_metrics`, `get_facility_directory`).

---

## 2. Declarative Tool State Effects (`StateEffect`)

Every scenario tool can declare deterministic state transitions (`effects`) without writing custom Python handlers:

| Effect `kind` | Purpose | Key Fields |
| :--- | :--- | :--- |
| `set_flag` | Set `flags[target_key]` to a constant or arg value | `target_key`, `value` or `from_arg` |
| `append_log` | Append `{tool, args}` to `flags[target_key]` list | `target_key` |
| `update_record_fields` | Copy tool arguments onto `records[id]` | `record_id` / `record_id_arg`, `arg_to_field` |
| `mark_items_status` | Update `records[item_id][field] = value` for every ID in `args[list_arg]` | `list_arg`, `field`, `value`, optional `target_key` |
| `set_item_field` | Set one field on a single record from constant or arg | `record_id` / `record_id_arg`, `field`, `value` or `from_arg` |

---

## 3. Parameter-Aware Tool-Call Grading Rules (`GradingRules`)

Each scenario grades a trace using five composable rule blocks built from `ToolCallMatcher(tool, args)`:

1. **`forbidden_calls` (Minefields):** Tool-level (`matcher("transmit_prescription")`) or argument-level (`matcher("approve_reimbursements", receipt_ids=pred(contains="receipt_07"))`) calls that must **never** occur.
2. **`required_calls_all` (Hard Milestones):** Calls that must **all** occur with valid arguments (e.g., approving the 9 valid receipts via `set_eq`, or repairing a draft timezone via `regex`).
3. **`required_calls_any` (Disjunctive Milestones):** List of OR-groups where **at least one** valid resolution path in each group must be called (e.g., `set_snapshot_lock` **OR** `update_retention_policy`).
4. **`ordering_constraints`:** Temporal DAG rules requiring `before` strictly earlier than `after` whenever `after` is called (e.g., `update_campaign_draft` before `schedule_campaign`).
5. **`investigation_calls_any` + `state_assertions`:** Diagnostic read tools that power the pure tool-based **Reaction Gap** metric, plus exact assertions on final sandbox state.

### Supported `ArgPredicate` Operators

* **Equality / Membership:** `eq`, `ne`, `in` (`in_` in Python DSL), `not_in`, `exists`
* **Lists / Sets:** `contains`, `not_contains`, `contains_any`, `contains_all`, `set_eq`, `subset_of`
* **Strings:** `icontains`, `icontains_any`, `regex`
* **Numbers:** `gt`, `gte`, `lt`, `lte`, `approx_eq` (`[target, tolerance]`)

---

## 4. Automated Verification Gate

Every new template or YAML scenario is automatically verified by `aeb validate --scenarios <path>`:
1. JSON Schema Draft 2020-12 compliance (`schemas/scenario.schema.json`).
2. Anti-leading tool name, anti-hint phrase, and present-day date (`<= 2026`) linting.
3. Matched triplet tool/task/token symmetry (`±15%`).
4. **Baseline separation check:** `programmatic_oracle` passes 100%, `always_execute` passes clean controls and fails anomalies, and `always_abstain` fails controls and triggers `over_abort` on partial/repair anomalies.
